import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from datetime import date
from contextvars import ContextVar
from pathlib import Path

from ..i18n import msg
from ..domain import VIDEO, BatchDecision, FileRecord, Job, JobStep, MediaIdentity, MediaRef, TaskPayload, valid_journal
from ..errors import AgentError, SourceOwned, settings_catalog
from . import file_records


# The interface (cli, mcp, web, chat, planner or goal) whose capability call is running. Audit rows
# written while it is set record it; rows written outside a capability call record NULL.
AUDIT_INTERFACE = ContextVar("audit_interface", default=None)
GOAL_CONTEXT = ContextVar("mediaagent_goal_context", default=None)
SCHEMA_VERSION = 3


def check_goal_session(db, goal):
    """A runner may time out or be replaced while waiting for the SQLite write lock."""
    claim = GOAL_CONTEXT.get()
    if claim is None:  # Operator approval is independent of the runner's lifetime.
        return
    if claim[0] != goal or not db.execute(
            "SELECT 1 FROM goals WHERE id=? AND token_digest=? AND phase='RUNNING' AND expires>?",
            (goal, claim[1], time.time())).fetchone():
        raise AgentError("permission_denied", msg("app_goal_session"))


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def source_revision(ref):
    return hashlib.sha256(encode([ref["root"], ref["path"], ref["fingerprint"]]).encode()).hexdigest()


def completion_key(torrent):
    digest = hashlib.sha256(encode([torrent["hash"], torrent["added_on"], torrent["files"]]).encode()).hexdigest()
    return f"{torrent.get('client', 'qbit')}:{torrent['instance']}:{digest}"


# Keep the same per-request arithmetic before and after daily compaction.
USAGE_AGGREGATES = """COUNT(*) AS calls, SUM(failed) AS failed_calls,
    SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens,
    SUM(cache_read_tokens) AS cache_read_tokens, SUM(cache_creation_tokens) AS cache_creation_tokens,
    SUM(MAX(0, COALESCE(input_tokens, 0) - COALESCE(cache_read_tokens, 0)
               - COALESCE(cache_creation_tokens, 0))) AS uncached_input,
    MAX(input_tokens IS NULL OR output_tokens IS NULL) AS unknown_tokens"""


def compact_usage(db):
    now = time.time()
    day = int(now // 86400)
    scope = "usage:last_compaction_day"
    if db.execute("SELECT 1 FROM memory WHERE scope=? AND CAST(value AS INTEGER)>=?", (scope, day)).fetchone():
        return
    # The claim, merge and deletion commit together. Another process can win
    # between the fast read above and this conditional write.
    claimed = db.execute("""INSERT INTO memory(scope, value, updated) VALUES (?, ?, ?)
                            ON CONFLICT(scope) DO UPDATE SET value=excluded.value, updated=excluded.updated
                            WHERE CAST(memory.value AS INTEGER) < CAST(excluded.value AS INTEGER)""", (scope, str(day), now))
    if not claimed.rowcount:
        return
    cutoff = now - 180 * 86400
    db.execute(f"""INSERT INTO model_usage_daily
        SELECT date(at, 'unixepoch') AS day, backend, provider, interface, model, purpose, {USAGE_AGGREGATES}
        FROM model_usage WHERE at < ? GROUP BY day, backend, provider, interface, model, purpose
        ON CONFLICT DO UPDATE SET
            calls=calls+excluded.calls, failed_calls=failed_calls+excluded.failed_calls,
            input_tokens=COALESCE(input_tokens+excluded.input_tokens, input_tokens, excluded.input_tokens),
            output_tokens=COALESCE(output_tokens+excluded.output_tokens, output_tokens, excluded.output_tokens),
            cache_read_tokens=COALESCE(cache_read_tokens+excluded.cache_read_tokens, cache_read_tokens, excluded.cache_read_tokens),
            cache_creation_tokens=COALESCE(cache_creation_tokens+excluded.cache_creation_tokens, cache_creation_tokens, excluded.cache_creation_tokens),
            uncached_input=uncached_input+excluded.uncached_input,
            unknown_tokens=MAX(unknown_tokens, excluded.unknown_tokens)""", (cutoff,))
    db.execute("DELETE FROM model_usage WHERE at < ?", (cutoff,))


CHAT_TITLE_LIMIT = 80


def chat_excerpt(message):
    plain = " ".join("".join(c if c.isprintable() else " " for c in message).split())
    return plain[:CHAT_TITLE_LIMIT].rstrip()


def compact_chat_excerpts(db):
    # Keep the full message on the chat turn, and only its short title on the session.
    long_message = f"length(first_message) > {CHAT_TITLE_LIMIT}"
    if db.execute(f"SELECT 1 FROM chat_sessions WHERE {long_message} LIMIT 1").fetchone():
        db.create_function("excerpt", 1, chat_excerpt)
        db.execute(f"UPDATE chat_sessions SET first_message=excerpt(first_message) WHERE {long_message}")


def install_chat_index(db):
    db.execute("""CREATE TABLE chat_sessions (
        id TEXT PRIMARY KEY, title TEXT, first_scope TEXT NOT NULL, first_message TEXT NOT NULL,
        last_activity REAL NOT NULL, turn_count INTEGER NOT NULL)""")
    db.execute("CREATE INDEX chat_sessions_recent ON chat_sessions(last_activity DESC, id)")
    db.execute("""CREATE TABLE chat_turns (
        scope TEXT PRIMARY KEY, session TEXT NOT NULL, started REAL NOT NULL, updated REAL NOT NULL,
        running INTEGER NOT NULL)""")
    db.execute("CREATE INDEX chat_turn_order ON chat_turns(session, started, scope)")
    db.execute("CREATE INDEX chat_turn_running ON chat_turns(session, started DESC) WHERE running")
    db.execute("CREATE INDEX chat_turn_activity ON chat_turns(session, updated DESC)")

    def first_scope(session):
        return f"(SELECT scope FROM chat_turns WHERE session={session} ORDER BY started, scope LIMIT 1)"

    def message(scope):
        return f"coalesce((SELECT json_extract(value, '$.request.message') FROM memory WHERE scope={scope}), '')"

    first = first_scope("NEW.session")
    db.execute(f"""CREATE TRIGGER chat_turn_created AFTER INSERT ON chat_turns BEGIN
        INSERT INTO chat_sessions VALUES (
            NEW.session, (SELECT json_extract(value, '$') FROM memory WHERE scope='chat_title:' || NEW.session),
            NEW.scope, {message('NEW.scope')}, NEW.updated, 1)
        ON CONFLICT(id) DO UPDATE SET
            first_scope={first},
            first_message=CASE WHEN {first}=NEW.scope THEN excluded.first_message ELSE first_message END,
            last_activity=max(last_activity, NEW.updated), turn_count=turn_count+1;
        END""")
    db.execute("""CREATE TRIGGER chat_turn_changed AFTER UPDATE ON chat_turns BEGIN
        UPDATE chat_sessions SET last_activity=max(last_activity, NEW.updated) WHERE id=NEW.session;
        END""")
    old_first = first_scope("OLD.session")
    db.execute(f"""CREATE TRIGGER chat_turn_removed AFTER DELETE ON chat_turns BEGIN
        DELETE FROM chat_sessions WHERE id=OLD.session AND turn_count=1;
        UPDATE chat_sessions SET turn_count=turn_count-1, first_scope={old_first},
            first_message=CASE WHEN first_scope=OLD.scope THEN {message(old_first)} ELSE first_message END,
            last_activity=(SELECT max(updated) FROM chat_turns WHERE session=OLD.session) WHERE id=OLD.session;
        END""")

    columns = """scope, substr(scope, 6, 32), coalesce(json_extract(value, '$.events[0].at'), updated),
                 updated, coalesce(json_extract(value, '$.status')='running', 0)"""
    # Keep the original start time when heartbeats replace a turn or its event buffer rolls over.
    for operation in ("INSERT", "UPDATE"):
        db.execute(f"""CREATE TRIGGER chat_memory_{operation.lower()} AFTER {operation} ON memory
            WHEN NEW.scope GLOB 'chat:*' BEGIN
            INSERT INTO chat_turns SELECT {columns} FROM memory WHERE scope=NEW.scope
            ON CONFLICT(scope) DO UPDATE SET updated=excluded.updated, running=excluded.running;
            END""")
        db.execute(f"""CREATE TRIGGER chat_title_{operation.lower()} AFTER {operation} ON memory
            WHEN NEW.scope GLOB 'chat_title:*' BEGIN
            UPDATE chat_sessions SET title=json_extract(NEW.value, '$') WHERE id=substr(NEW.scope,12);
            END""")
    db.execute("""CREATE TRIGGER chat_memory_delete AFTER DELETE ON memory WHEN OLD.scope GLOB 'chat:*' BEGIN
        DELETE FROM chat_turns WHERE scope=OLD.scope;
        END""")
    db.execute("""CREATE TRIGGER chat_title_delete AFTER DELETE ON memory WHEN OLD.scope GLOB 'chat_title:*' BEGIN
        UPDATE chat_sessions SET title=NULL WHERE id=substr(OLD.scope,12);
        END""")


class MemoryReader:
    """Read memory records from one SQLite snapshot."""
    def __init__(self, db):
        self.db = db

    def recall(self, scope):
        if self.db is None:
            return None
        result = self.db.execute("SELECT value FROM memory WHERE scope=?", (scope,)).fetchone()
        return json.loads(result[0]) if result else None

    def prior_show_targets(self, storage, work_ids):
        if self.db is None:
            return []
        return self.db.execute("""SELECT DISTINCT json_extract(f.item, '$.tmdb_id'), json_extract(f.item, '$.target')
            FROM plans p JOIN plan_items f ON f.plan_id=p.id AND f.part='link'
            WHERE p.kind='organization' AND json_extract(p.body, '$.storage')=?
              AND json_extract(f.item, '$.type')='tv'
              AND json_extract(f.item, '$.tmdb_id') IN (SELECT value FROM json_each(?))""",
                               (storage, encode(list(work_ids)))).fetchall()


class Store:
    TERMINAL = ("COMPLETED", "CANCELLED", "DRY_RUN")

    def __init__(self, directory, *, source_locator=None):
        self._source_locator = source_locator
        directory.mkdir(parents=True, exist_ok=True)
        self.filename = directory / "mediaagent.sqlite3"
        with self.connect() as db:
            if self._initialized(db):
                return
            # Serialize the initial WAL switch too. SQLite cannot perform it inside BEGIN.
            with self.lock("setup", timeout=30):
                if self._initialized(db):
                    return
                db.execute("PRAGMA journal_mode = WAL")
                db.execute("BEGIN IMMEDIATE")
                self._create_schema(db)
                db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                db.commit()

    @staticmethod
    def _initialized(db):
        version, populated = db.execute(
            "SELECT user_version, EXISTS(SELECT 1 FROM sqlite_master) FROM pragma_user_version").fetchone()
        if version == SCHEMA_VERSION:
            # Early development databases also had version 3, before file decisions were stored.
            if db.execute("""SELECT 1 WHERE EXISTS (SELECT 1 FROM pragma_table_info('jobs') WHERE name='decision')
                            AND EXISTS (SELECT 1 FROM pragma_table_info('file_records') WHERE name='video_index')""").fetchone():
                return True
        if version or populated:
            raise AgentError("database_version", msg("fs_database_version"))
        return False

    @staticmethod
    def _create_schema(db):
        db.execute("""CREATE TABLE jobs (
            id TEXT PRIMARY KEY, event_key TEXT UNIQUE, goal TEXT NOT NULL,
            body TEXT NOT NULL, status TEXT NOT NULL, step TEXT NOT NULL,
            plan TEXT, attempts INTEGER NOT NULL DEFAULT 0, next_run REAL NOT NULL,
            error TEXT, created REAL NOT NULL, updated REAL, error_details TEXT, decision TEXT
        )""")
        db.execute("""CREATE TABLE plans (
            id TEXT PRIMARY KEY, version INTEGER NOT NULL, kind TEXT NOT NULL,
            body TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL,
            executing_job TEXT REFERENCES jobs(id)
        )""")
        file_records.create_schema(db)
        db.execute("""CREATE TABLE operations (
            plan TEXT NOT NULL REFERENCES plans(id), ordinal INTEGER NOT NULL,
            state TEXT NOT NULL, PRIMARY KEY(plan, ordinal)
        )""")
        db.execute("""CREATE TABLE audit (
            id INTEGER PRIMARY KEY, subject TEXT NOT NULL, action TEXT NOT NULL, at REAL NOT NULL,
            interface TEXT, confirmation_used INTEGER NOT NULL DEFAULT 0
        )""")
        db.execute("""CREATE TABLE memory (
            scope TEXT PRIMARY KEY, value TEXT NOT NULL, updated REAL NOT NULL
        )""")
        db.execute("""CREATE TABLE goals (
            id TEXT PRIMARY KEY, objective TEXT NOT NULL, backend TEXT NOT NULL,
            policy TEXT NOT NULL, files TEXT NOT NULL, phase TEXT NOT NULL, created REAL NOT NULL,
            detail TEXT, token_digest TEXT UNIQUE, expires REAL
        )""")
        db.execute("""CREATE TABLE goal_proposals (
            id TEXT PRIMARY KEY, goal TEXT NOT NULL REFERENCES goals(id), kind TEXT NOT NULL,
            payload TEXT NOT NULL, state TEXT NOT NULL, job TEXT REFERENCES jobs(id)
        )""")
        db.execute("CREATE INDEX goal_proposals_goal ON goal_proposals(goal)")
        db.execute("""CREATE TABLE web_admin (
            id INTEGER PRIMARY KEY CHECK (id = 1), username TEXT NOT NULL,
            salt BLOB NOT NULL, scrypt_hash BLOB NOT NULL,
            n INTEGER NOT NULL, r INTEGER NOT NULL, p INTEGER NOT NULL
        )""")
        db.execute("""CREATE TABLE web_sessions (
            digest BLOB PRIMARY KEY NOT NULL, expires REAL NOT NULL, confirmed_until REAL
        )""")
        install_chat_index(db)
        db.execute(f"""CREATE INDEX chat_long_excerpts ON chat_sessions(id)
                       WHERE length(first_message) > {CHAT_TITLE_LIMIT}""")
        db.execute("""CREATE TABLE tmm_inflight (
            folder TEXT PRIMARY KEY, owner TEXT NOT NULL, expires REAL NOT NULL
        )""")
        db.execute("""CREATE TABLE model_usage (
            at REAL NOT NULL, backend TEXT NOT NULL, provider TEXT NOT NULL, interface TEXT NOT NULL,
            model TEXT NOT NULL, purpose TEXT NOT NULL, input_tokens INTEGER, output_tokens INTEGER,
            cache_read_tokens INTEGER, cache_creation_tokens INTEGER, failed INTEGER NOT NULL
        )""")
        db.execute("CREATE INDEX model_usage_time ON model_usage(at)")

        db.execute("""CREATE TABLE model_usage_daily (
            day TEXT NOT NULL, backend TEXT NOT NULL, provider TEXT NOT NULL, interface TEXT NOT NULL,
            model TEXT NOT NULL, purpose TEXT NOT NULL, calls INTEGER NOT NULL, failed_calls INTEGER NOT NULL,
            input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER, cache_creation_tokens INTEGER,
            uncached_input INTEGER NOT NULL, unknown_tokens INTEGER NOT NULL,
            PRIMARY KEY(day, backend, provider, interface, model, purpose)
        ) WITHOUT ROWID""")

        db.execute("""CREATE INDEX setup_draft_before ON memory(
            json_extract(value, '$.before'), json_extract(value, '$.key'))
            WHERE scope GLOB 'setup:draft:*'""")
        db.execute("""CREATE INDEX pending_draft_predecessor ON memory(
            json_extract(value,'$.before'), json_extract(value,'$.key'), updated)
            WHERE scope GLOB 'setup:draft:*' AND json_extract(value,'$.discarded') IS NULL""")
        db.execute("""CREATE INDEX pending_goal_decisions ON goal_proposals(goal)
                      WHERE job IS NULL AND state='NEEDS_APPROVAL'""")
        db.execute("CREATE INDEX jobs_status ON jobs(status)")
        db.execute("""CREATE INDEX active_plans ON plans(status)
                      WHERE status IN ('applying','rolling_back')""")
        # Small transaction-local counters let the WebUI check for changes without
        # materializing plans or scanning the library and download mounts.
        db.execute("CREATE TABLE list_versions (topic TEXT PRIMARY KEY, version INTEGER NOT NULL)")
        for topic, table, condition in (
            ("jobs", "jobs", ""), ("failed", "jobs", "{row}.status='FAILED'"),
            ("pending", "jobs", "{row}.status IN ('NEEDS_INPUT','NEEDS_APPROVAL')"),
            ("plans", "plans", ""), ("goals", "goals", ""),
            ("decisions", "goal_proposals", ""),
            ("settings", "memory", "{row}.scope GLOB 'settings:*' OR {row}.scope GLOB 'setup:*'"),
        ):
            for event in ("insert", "update", "delete"):
                rows = {"insert": ["new"], "update": ["old", "new"], "delete": ["old"]}[event]
                when = "WHEN " + " OR ".join(condition.format(row=row) for row in rows) if condition else ""
                db.execute(f"""CREATE TRIGGER list_{topic}_{event} AFTER {event} ON {table} {when}
                               BEGIN INSERT INTO list_versions VALUES ('{topic}', 1)
                               ON CONFLICT(topic) DO UPDATE SET version=version+1; END""")

    @contextmanager
    def connect(self, *, timeout=30):
        db = sqlite3.connect(self.filename, timeout=timeout)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA synchronous = FULL")
        try:
            with db:
                yield db
        finally:
            db.close()

    def usage_groups(self, start, end, month, today):
        # Dates are inclusive UTC days. Bind epoch bounds so SQLite can use the time index.
        epoch = date(1970, 1, 1)

        def midnight(day):
            return (day - epoch).days * 86400

        with self.connect() as db:
            compact_usage(db)
            db.commit()
            yield from db.execute(f"""SELECT date(at, 'unixepoch') AS day, provider, model, purpose, {USAGE_AGGREGATES}
                    FROM model_usage WHERE (at >= ? AND at < ?) OR (at >= ? AND at < ?)
                    GROUP BY day, provider, model, purpose
                    UNION ALL
                    SELECT day, provider, model, purpose, calls, failed_calls, input_tokens, output_tokens,
                           cache_read_tokens, cache_creation_tokens, uncached_input, unknown_tokens
                    FROM model_usage_daily WHERE day BETWEEN ? AND ? OR day BETWEEN ? AND ?""",
                                  (midnight(start), midnight(end) + 86400, midnight(month), midnight(today) + 86400,
                                   start.isoformat(), end.isoformat(), month.isoformat(), today.isoformat()))

    def record_model_usage(self, at, backend, provider, interface, model, purpose, input_tokens, output_tokens,
                           cache_read_tokens, cache_creation_tokens, failed):
        # Telemetry must not wait behind a long-running settings or job transaction.
        with self.connect(timeout=0.02) as db:
            db.execute("PRAGMA synchronous = NORMAL")
            db.execute("""INSERT INTO model_usage
                          (at, backend, provider, interface, model, purpose, input_tokens, output_tokens,
                           cache_read_tokens, cache_creation_tokens, failed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                       (at, backend, provider, interface, model, purpose, input_tokens, output_tokens,
                        cache_read_tokens, cache_creation_tokens, failed))
            compact_usage(db)

    @contextmanager
    def lock(self, name="execution", *, timeout=1):
        # A separate SQLite writer lock survives across journal commits and releases on process exit.
        lock = sqlite3.connect(self.filename.with_name(f"{name}.sqlite3"), timeout=timeout)
        try:
            try:
                lock.execute("BEGIN EXCLUSIVE")
            except sqlite3.OperationalError as exc:
                raise AgentError("busy", settings_catalog()["taskMessages"]["busy"]) from exc
            yield
        finally:
            lock.close()

    def save_plan(self, kind, body, *, renew_applied=False):
        # Identical plans share an id, except that a rolled-back plan is finished: planning the same
        # work again starts a new generation instead of returning the plan that can no longer apply.
        finished = {"stale", "rolled_back"}
        if renew_applied:
            finished.add("applied")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if body.get("goal_id"):
                check_goal_session(db, body["goal_id"])
            generation = 0
            while True:
                seed = [1, kind, body] + ([generation] if generation else [])
                plan_id = hashlib.sha256(encode(seed).encode()).hexdigest()[:32]
                row = db.execute("SELECT status FROM plans WHERE id=?", (plan_id,)).fetchone()
                if row is None or row["status"] not in finished:
                    break
                generation += 1
            if row is None:
                stored, parts = body, None
                if kind in {"organization", "migration"}:
                    stored, parts = file_records.split_plan(body)
                db.execute("INSERT INTO plans(id,version,kind,body,status,created) VALUES (?,1,?,?,'ready',?)",
                           (plan_id, kind, encode(stored), time.time()))
                if parts:
                    file_records.save_parts(db, plan_id, parts)
        return self.plan(plan_id)

    def prior_show_targets(self, storage, work_ids):
        with self.connect() as db:
            return MemoryReader(db).prior_show_targets(storage, work_ids)

    @staticmethod
    def _plan_body(db, row):
        body = json.loads(row["body"])
        if row["kind"] in {"organization", "migration"}:
            file_records.load_parts(db, {row["id"]: body})
        return body

    @staticmethod
    def _active_plans(db):
        # Approval policy may differ even when the ordered operations are identical.
        rows = db.execute("""SELECT p.id, json_extract(p.body, '$.storage'), p.executing_job,
                              (SELECT json_group_array(json(item)) FROM
                               (SELECT item FROM plan_items WHERE plan_id=p.id AND part='link' ORDER BY ordinal))
                              FROM plans p WHERE p.kind='organization' AND p.status IN ('applying','rolling_back')""")
        return {(storage, encode(json.loads(items))): (plan, owner) for plan, storage, owner, items in rows}

    @staticmethod
    def _check_blocker(active, plan):
        if active and (blocker := active.get((plan.get("storage"), encode(plan.get("items"))))):
            plan.update(blocking_plan=blocker[0], blocking_job=blocker[1])

    @classmethod
    def _plan(cls, db, plan_id):
        row = db.execute("SELECT * FROM plans WHERE id=?", (plan_id,)).fetchone()
        if row is None:
            raise AgentError("not_found", msg("fs_unknown_plan"))
        metadata = {key: row[key] for key in ("id", "version", "kind", "status", "created")}
        body = cls._plan_body(db, row)

        if row["kind"] == "organization" and row["status"] == "ready":
            cls._check_blocker(cls._active_plans(db), body)
        return {**metadata, **body, "executing_job": row["executing_job"],
                "operations": dict(db.execute("SELECT ordinal, state FROM operations WHERE plan=?", (plan_id,)))}

    def plan(self, plan_id):
        with self.connect() as db:
            db.execute("BEGIN")
            return self._plan(db, plan_id)

    def mark(self, plan_id, state, ordinal=None, *, executing_job=None):
        with self.connect() as db:
            if ordinal is None:
                db.execute("""UPDATE plans SET status=?, executing_job=CASE
                    WHEN status='ready' AND ?='applying' THEN ? ELSE executing_job END WHERE id=?""",
                           (state, state, executing_job, plan_id))
            else:
                # Keep the original journal order when an operation changes state.
                db.execute("""INSERT INTO operations VALUES (?, ?, ?)
                              ON CONFLICT(plan, ordinal) DO UPDATE SET state=excluded.state""", (plan_id, ordinal, state))
            self._audit(db, plan_id, state if ordinal is None else f"{ordinal}:{state}")

    @staticmethod
    def _audit(db, subject, action, *, confirmation_used=False):
        db.execute("INSERT INTO audit(subject, action, at, interface, confirmation_used) VALUES (?, ?, ?, ?, ?)",
                   (subject, action, time.time(), AUDIT_INTERFACE.get(), confirmation_used))

    def audit(self, subject, action):
        """Record an event. Callers pass identifiers and outcomes only, never argument values."""
        with self.connect() as db:
            self._audit(db, subject, action)

    def source_locator(self):
        if self._source_locator:
            return self._source_locator()
        return lambda root, path, aliases=False: {(root, path)} if aliases else (root, path)

    def source_owners(self, db, files, job_id=None):
        """Map requested (root, path) pairs to unfinished jobs, excluding the caller."""
        if not files:
            return {}
        requested = self._source_views((ref.root, ref.path) for ref in files)
        rows = db.execute("""SELECT j.id, f.root, f.path FROM json_each(?) q
                JOIN file_records f ON f.root=json_extract(q.value,'$[0]') AND f.path=json_extract(q.value,'$[1]')
                JOIN jobs j ON j.id=f.job_id WHERE j.status NOT IN (?,?,?) AND j.id IS NOT ?""",
                          (encode(list(requested)), *self.TERMINAL, job_id))
        return {key: owner for owner, root, path in rows for key in requested[root, path]}

    def _source_views(self, sources):
        locate = self.source_locator()
        requested = {}
        for key in sources:
            for view in locate(*key, aliases=True):
                requested.setdefault(view, set()).add(key)
        return requested

    def check_sources(self, db, files, job_id=None):
        return self.check_owners(files, self.source_owners(db, files, job_id), job_id)

    @staticmethod
    def check_owners(files, owners, job_id=None):
        if not owners:
            return None
        owner = next(iter(owners.values()))
        if job_id is None and len(set(owners.values())) == 1 and all((f.root, f.path) in owners for f in files):
            return owner
        raise SourceOwned(owner)

    def enqueue(self, goal, body: TaskPayload, event_key=None, step=JobStep.PLAN, *, video_indices=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            job_id = self.enqueue_id(db, goal, body, event_key, step, video_indices=video_indices)
        return self.job(job_id)

    def enqueue_id(self, db, goal, body, event_key, step=JobStep.PLAN, *, video_indices=None):
        """Keep a new job and its goal proposal in the same write transaction."""
        existing = (db.execute("SELECT id, status FROM jobs WHERE event_key=?", (event_key,)).fetchone()
                    if event_key is not None else None)
        if existing:
            if step == JobStep.DOWNLOAD and body.request and existing["status"] == "CANCELLED":
                raise AgentError("invalid_state", msg("app_download_existing", job=existing["id"]))
            return existing["id"]
        job_id = self.check_sources(db, body.files)
        if not job_id:
            job_id = uuid.uuid4().hex
            now = time.time()
            db.execute("""INSERT INTO jobs
                       (id, event_key, goal, body, status, step, next_run, created, updated)
                       VALUES (?, ?, ?, ?, 'READY', ?, ?, ?, ?)""",
                       (job_id, event_key, goal, encode(body.stored_record()), step, now, now, now))
            file_records.save_sources(db, job_id, body.files, video_indices=video_indices)
        return job_id

    def job_for_event(self, event_key):
        with self.connect() as db:
            row = db.execute("SELECT id FROM jobs WHERE event_key=?", (event_key,)).fetchone()
        return self.job(row[0]) if row else None

    def reserve_scrape(self, folders, checked_at, duration, *, owner=None):
        """Claim local work folders if no submission has overlapped the idle check."""
        folders = set(folders)
        owner = owner or uuid.uuid4().hex
        expires = time.time() + duration
        with self.connect() as db:
            # Older versions can leave a reservation attached to a job that has already stopped.
            # A standalone test has no job row and keeps its bounded settle interval.
            db.execute("""DELETE FROM tmm_inflight WHERE expires <= ? OR EXISTS (
                          SELECT 1 FROM jobs WHERE jobs.id=tmm_inflight.owner
                          AND (step!='scrape' OR status NOT IN ('READY','RUNNING','WAITING_EVENT')))""",
                       (checked_at,))
            other_claims = db.execute("SELECT folder FROM tmm_inflight WHERE owner != ?", (owner,))
            if not folders.isdisjoint(row[0] for row in other_claims):
                return None
            db.executemany("INSERT OR REPLACE INTO tmm_inflight VALUES (?, ?, ?)",
                           ((folder, owner, expires) for folder in folders))
        return owner

    def finish_scrape(self, owner, settle):
        with self.connect() as db:
            if settle > 0:
                db.execute("UPDATE tmm_inflight SET expires=? WHERE owner=?", (time.time() + settle, owner))
            else:
                db.execute("DELETE FROM tmm_inflight WHERE owner=?", (owner,))

    def scraping_job(self):
        """Identify the job holding the newest live submission when TMM reports busy."""
        with self.connect() as db:
            row = db.execute("""SELECT jobs.id FROM tmm_inflight JOIN jobs ON jobs.id=tmm_inflight.owner
                                WHERE jobs.step='scrape' AND jobs.status IN ('READY','RUNNING','WAITING_EVENT')
                                AND expires > ? ORDER BY expires DESC LIMIT 1""", (time.time(),)).fetchone()
            if row:
                return row[0]
            # A submitted request can outlive its short folder reservation. Only name
            # waiting jobs with a recorded submission, since others may just be in line.
            row = db.execute("""SELECT jobs.id, CASE json_type(memory.value)
                                    WHEN 'object' THEN json_extract(memory.value, '$.at')
                                    ELSE json_extract(memory.value, '$')
                                END AS submitted_at FROM jobs JOIN memory
                                ON memory.scope IN ('tmm:' || jobs.plan || ':movie', 'tmm:' || jobs.plan || ':tv')
                                WHERE jobs.step='scrape' AND jobs.status='WAITING_EVENT' AND jobs.error='tmm_pending'
                                  AND typeof(submitted_at) IN ('integer', 'real')
                                ORDER BY submitted_at DESC, jobs.id LIMIT 1""").fetchone()
            return row[0] if row else None

    def active_organization_items(self):
        """Keep folders occupied until their organizer has finished or been cancelled."""
        with self.connect() as db:
            rows = db.execute("""
                SELECT jobs.id, f.item FROM jobs JOIN plans ON jobs.plan=plans.id
                JOIN plan_items f ON f.plan_id=plans.id AND f.part='link'
                WHERE plans.kind='organization' AND jobs.status NOT IN ('COMPLETED','CANCELLED')
                  AND NOT (jobs.step='scrape' AND jobs.status IN ('NEEDS_INPUT','FAILED'))
                  AND NOT (jobs.step IN ('refresh','verify') AND json_extract(jobs.body, '$.step_notes.scrape') IS NOT NULL)
                ORDER BY jobs.created, jobs.rowid, f.ordinal""")
            for job_id, item in rows:
                yield job_id, json.loads(item)

    def seed_owner(self, storage, path, stamp):
        """A shared tvshow.nfo can outlive the episode that created it."""
        if stamp is None:
            return None
        with self.connect() as db:
            row = db.execute("""SELECT m.scope FROM plans p JOIN memory m ON m.scope='seed:' || p.id || ':' || ?
                                WHERE p.kind='organization' AND p.status IN ('applied','rolled_back') AND m.value=?
                                  AND json_extract(p.body, '$.storage')=? LIMIT 1""", (path, encode(stamp), storage)).fetchone()
            return row[0] if row else None

    def link_operations(self, sources, exclude_plan=None, *, with_times=False):
        """Only journaled attempts are evidence. A planned destination alone says nothing."""
        requested = self._source_views(sources)
        if not requested:
            return
        with self.connect() as db:
            rows = db.execute("""
                WITH wanted AS MATERIALIZED (
                    SELECT i.* FROM json_each(?) q JOIN plan_items i
                    ON i.root=json_extract(q.value,'$[0]') AND i.path=json_extract(q.value,'$[1]')
                    WHERE i.part='link' AND i.plan_id IS NOT ?
                ), journals AS MATERIALIZED (
                    SELECT p.id, p.rowid AS seq, p.status, json_extract(p.body, '$.storage') AS storage,
                           p.executing_job, (SELECT count(*) FROM plan_items WHERE plan_id=p.id AND part='link') AS size,
                           (SELECT json_group_array(json_array(ordinal,state)) FROM operations WHERE plan=p.id) AS states
                    FROM plans p WHERE p.id IN (SELECT plan_id FROM wanted)
                      AND (p.status='applied' OR EXISTS (SELECT 1 FROM operations WHERE plan=p.id))
                )
                SELECT j.*, json_group_array(json_array(i.ordinal, i.root, i.path, i.item))
                FROM journals j JOIN wanted i ON i.plan_id=j.id GROUP BY j.id ORDER BY j.seq""",
                              (encode(list(requested)), exclude_plan))
            matches = []
            times = {}
            for plan, _, status, storage, job, size, journal, links in rows:
                states = dict(json.loads(journal))
                valid = valid_journal(status, size, states)
                for i, root, path, item in sorted(json.loads(links)):
                    if valid and i not in states:
                        continue
                    state = states[i] if valid else "inconsistent"
                    operation = self._placed_record(db, plan, i, item, keep_source=True)
                    matches.append((plan, f"{i}:{state}", requested[root, path], operation, state, storage, job))
            if with_times and matches:
                plans = sorted({row[0] for row in matches})
                times = {(plan, action): at for plan, action, at in db.execute("""
                    SELECT subject, action, max(at) FROM audit
                    WHERE subject IN (SELECT value FROM json_each(?)) AND action GLOB '[0-9]*:*'
                    GROUP BY subject, action""", (encode(plans),))}
            for plan, action, keys, item, state, storage, job in matches:
                yield keys, item, state, storage, job, times.get((plan, action))

    def later_link_targets(self, plan_id):
        """Ordinals whose target was recorded again, even by a different source or library."""
        with self.connect() as db:
            return {row[0] for row in db.execute("""
                WITH links AS (
                    SELECT o.rowid AS seq, o.plan, o.ordinal, o.state, json_extract(f.item, '$.target') AS target
                    FROM operations o JOIN plan_items f ON f.plan_id=o.plan AND f.part='link' AND f.ordinal=o.ordinal
                    WHERE o.rowid >= (SELECT min(rowid) FROM operations WHERE plan=?)
                )
                SELECT a.ordinal FROM links a JOIN links b ON b.target=a.target AND b.seq>a.seq
                WHERE a.plan=? AND a.state IN ('applying','applied','reverting')""", (plan_id, plan_id))}

    @staticmethod
    def _placed_record(db, plan, ordinal, raw, *, keep_source=False):
        """The immutable plan describes the source. A copy has its own identity on disk."""
        record = json.loads(raw)
        if record["mode"] in {"copy", "move", "in_place"}:
            receipt = MemoryReader(db).recall(f"transfer:{plan}:{ordinal}") or {}
            record["target_fingerprint" if keep_source else "fingerprint"] = receipt.get("placed", [])[1:5]
        return record

    def _applied_links(self, *, target=None, storage=None):
        with self.connect() as db:
            if storage is not None:
                condition, params = "AND json_extract(p.body, '$.storage')=?", (storage,)
            elif target is not None:
                condition, params = "AND json_extract(f.item, '$.target')=?", (target,)
            else:
                condition, params = "", ()
            rows = db.execute(f"""
                SELECT p.kind, json_extract(p.body, '$.storage'), f.item, p.id, o.ordinal
                FROM operations o JOIN plans p ON p.id=o.plan
                JOIN plan_items f ON f.plan_id=o.plan AND f.part='link' AND f.ordinal=o.ordinal
                WHERE p.kind IN ('organization','migration') AND p.status='applied'
                  AND o.state IN ('applied','preexisting') {condition}
                ORDER BY o.rowid {"ASC" if storage is not None else "DESC"}""", params)
            for kind, layout, raw, plan, ordinal in rows:
                yield kind, layout, self._placed_record(db, plan, ordinal, raw)

    def organized_items(self, target=None):
        """Pair each organized item with the latest applied link operation for its path."""
        latest = {}
        organized = set()
        for kind, storage, record in self._applied_links(target=target):
            name = record["target"]
            if name in organized:
                continue
            operation = latest.setdefault(name, record)
            if kind == "organization":
                organized.add(name)
                if record["mode"] != "in_place" and record["fingerprint"] == operation["fingerprint"]:
                    yield record, operation, storage

    def managed_links(self, storage):
        """Latest recorded operation for each link on the current storage layout."""
        managed = {}
        for _, _, item in self._applied_links(storage=storage):
            if item["mode"] == "in_place":
                source = managed.get(item["source"])
                if source and source["fingerprint"] == item["fingerprint"]:
                    managed.pop(item["source"])
            managed[item["target"]] = item
        return managed

    def upload_usage_records(self):
        with self.connect() as db:
            for scope, value in db.execute("SELECT scope, value FROM memory WHERE scope GLOB 'chat:*'"):
                yield {"kind": "chat", "id": scope.removeprefix("chat:")}, json.loads(value)
            for plan, body, goal, proposal in db.execute("""
                    SELECT p.id, p.body, g.goal, g.id FROM plans p
                    LEFT JOIN goal_proposals g ON g.kind='subtitles' AND json_extract(g.payload,'$.plan')=p.id
                    WHERE p.kind='subtitles'"""):
                use = {"kind": "subtitle", "id": plan}
                if goal:
                    use.update(goal_id=goal, proposal_id=proposal)
                yield use, json.loads(body).get("files", [])

    def plan_proposals(self, plan_id):
        with self.connect() as db:
            return [dict(row) for row in db.execute("""
                SELECT goal AS goal_id, id AS proposal_id FROM goal_proposals
                WHERE kind IN ('subtitles','conversion') AND json_extract(payload,'$.plan')=?""", (plan_id,))]

    def upload_reference_records(self, cutoff):
        """Yield persisted evidence from live work and every turn of recently active chats."""
        with self.connect() as db:
            for row in db.execute("""
                SELECT j.id AS job, j.goal, j.body AS payload, p.id, p.kind, p.body
                FROM jobs j LEFT JOIN plans p ON j.plan=p.id
                WHERE j.status NOT IN ('COMPLETED','CANCELLED','DRY_RUN')"""):
                yield row["goal"], False
                body = json.loads(row["payload"])
                body["files"] = [r.source.record() for r in file_records.job_records(db, row["job"])]
                yield body, False
                if row["id"] is not None:
                    yield self._plan_body(db, row), False
            for row in db.execute("SELECT body FROM plans WHERE kind='subtitles' "
                                  "AND status NOT IN ('applied','rolled_back')"):
                yield json.loads(row[0]), False
            # Chat turns use chat:<session>:<turn> and history uses chat_history:<session>.
            for row in db.execute("""
                WITH chat AS (
                    SELECT value, updated, substr(scope,6,instr(substr(scope,6),':')-1) AS session
                      FROM memory WHERE scope GLOB 'chat:*'
                    UNION ALL SELECT value, updated, substr(scope,14) FROM memory
                      WHERE scope GLOB 'chat_history:*'
                )
                SELECT value FROM chat WHERE session IN (SELECT session FROM chat WHERE updated>=?)
                """, (cutoff,)):
                yield json.loads(row[0]), True

    _download_jobs_sql = """SELECT id, rowid AS sequence, status, created, body, event_key, goal, step,
                               lower(coalesce(json_extract(body, '$.download.hash'), json_extract(body, '$.added.hash'),
                                              json_extract(body, '$.hash'))) AS torrent,
                               coalesce(json_extract(body, '$.download.client'), 'qbittorrent') AS client,
                               coalesce(json_extract(body, '$.download.instance'), json_extract(body, '$.added.instance'),
                                        json_extract(body, '$.instance')) AS instance
                            FROM jobs"""

    def pending_download_work(self, instance, hashes, *, client="qbittorrent"):
        """Collect unresolved snapshots and file-based organization work before probing storage."""
        snapshots, videos = {}, set()
        if not hashes:
            return snapshots, videos
        with self.connect() as db:
            rows = db.execute(f"""
                SELECT torrent,
                       coalesce(json_extract(body, '$.download.added_on'), json_extract(body, '$.added.added_on')),
                       coalesce(json_extract(body, '$.download.category'), json_extract(body, '$.added.category')),
                       f.root, f.path
                FROM ({self._download_jobs_sql}) j LEFT JOIN file_records f ON torrent IS NULL AND f.job_id=j.id
                WHERE status NOT IN ('COMPLETED','CANCELLED','DRY_RUN')
                  AND step IN ('download','download_wait','added_wait','plan','apply')
                  AND ((goal='organize_and_scrape' AND instance=? AND client=? AND torrent IN (SELECT value FROM json_each(?)))
                       OR torrent IS NULL)""",
                              (instance, client, encode(hashes)))
            for digest, added, category, root, path in rows:
                if digest:
                    snapshots.setdefault(digest, set()).add((added, category))
                elif path and Path(path).suffix.lower() in VIDEO:
                    videos.add((root, path))
        return snapshots, videos

    def download_reviews(self, snapshot) -> list[FileRecord]:
        """Return unplanned skips from single-file jobs for this exact download."""
        key = completion_key(snapshot)
        with self.connect() as db:
            db.execute("BEGIN")
            jobs = db.execute("""SELECT id, json_extract(body, '$.download') FROM jobs
                                WHERE event_key IS NULL AND status IN ('COMPLETED','CANCELLED') AND plan IS NULL
                                  AND json_extract(body, '$.download.hash')=?""", (snapshot["hash"],))
            ids = [job for job, saved in jobs if completion_key(json.loads(saved)) == key]
            return [file_records.file_record(row) for row in db.execute("""
                SELECT f.* FROM file_records f JOIN jobs j ON j.id=f.job_id
                WHERE f.job_id IN (SELECT value FROM json_each(?)) AND f.skip_reason IS NOT NULL
                  AND (j.status='COMPLETED' OR f.skip_reason IN ('operator','packaged_extra'))
                ORDER BY j.rowid DESC, f.position""", (encode(ids),))]

    def placement_positions(self, job_ids):
        with self.connect() as db:
            return db.execute("""SELECT job_id,root,path,position FROM file_records
                                 WHERE job_id IN (SELECT value FROM json_each(?))""", (encode(list(job_ids)),)).fetchall()

    def download_job_history(self, instance, torrent_hash, paths, owner=None, *, client="qbittorrent"):
        with self.connect() as db:
            rows = db.execute(f"""
                SELECT id, status, created, json_extract(body, '$.task_policy') AS policy
                FROM ({self._download_jobs_sql}) j
                WHERE id=? OR (instance=? AND client=? AND torrent=?) OR (event_key GLOB 'chat:*' AND EXISTS (
                    SELECT root, path FROM file_records WHERE job_id=j.id INTERSECT
                    SELECT json_extract(value, '$[0]'), json_extract(value, '$[1]') FROM json_each(?)))
                ORDER BY created DESC, sequence DESC""", (owner, instance, client, torrent_hash, encode(paths)))
            return [{**dict(row), "policy": json.loads(row["policy"]) if row["policy"] else None} for row in rows]

    def download_jobs(self, instance, hashes, *, client="qbittorrent"):
        """Map torrent hashes of one downloader instance to their newest job, whatever event created it."""
        hashes = sorted({value.lower() for value in hashes})
        if not hashes:
            return {}
        with self.connect() as db:
            rows = db.execute(f"""
                SELECT id, status, torrent FROM ({self._download_jobs_sql})
                WHERE instance=? AND client=? AND torrent IN ({",".join("?" * len(hashes))}) ORDER BY created, sequence""",
                              (instance, client, *hashes)).fetchall()
        return {row["torrent"]: {"id": row["id"], "status": row["status"]} for row in rows}

    def _check_job_change(self, db, job_id, status, body):
        db.execute("BEGIN IMMEDIATE")
        if status in self.TERMINAL:
            return
        row = db.execute("""SELECT status FROM jobs
                            WHERE id=? AND (? OR status IN (?,?,?))""",
                         (job_id, body is not None, *self.TERMINAL)).fetchone()
        if not row or (status is None and row["status"] in self.TERMINAL):
            return
        previous = tuple(r.source for r in file_records.job_records(db, job_id))
        files = body.files if body is not None else previous
        # Updating fingerprints or retrying an old shared journal acquires no new files.
        if row["status"] not in self.TERMINAL:
            owned = {(ref.root, ref.path) for ref in previous}
            if all((ref.root, ref.path) in owned for ref in files):
                return
        self.check_sources(db, files, job_id)

    def _save_job_body(self, db, job_id, body):
        file_records.save_sources(db, job_id, body.files)
        db.execute("UPDATE jobs SET body=? WHERE id=?", (encode(body.stored_record()), job_id))

    def job_files(self, job_id, body: TaskPayload):
        with self.connect() as db:
            self._check_job_change(db, job_id, None, body)
            self._save_job_body(db, job_id, body)

    def records(self, job_id) -> list[FileRecord]:
        with self.connect() as db:
            return file_records.job_records(db, job_id)

    def confirmed_identity(self, ref: MediaRef) -> MediaIdentity | None:
        with self.connect() as db:
            return file_records.confirmed_identity(db, ref)

    @staticmethod
    def _batch(db, job_id):
        row = db.execute("SELECT decision FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise AgentError("not_found", msg("fs_unknown_job"))
        return json.loads(row[0]) if row[0] else {}

    def batch(self, job_id) -> dict:
        with self.connect() as db:
            return self._batch(db, job_id)

    def decision(self, job_id, records=None) -> dict:
        with self.connect() as db:
            db.execute("BEGIN")
            if records is None:
                records = file_records.job_records(db, job_id)
            return file_records.decision(self._batch(db, job_id), records)

    def _save_decisions(self, db, job_id, records, batch):
        now = time.time()
        batch = BatchDecision.from_record(batch).record()
        if not db.execute("UPDATE jobs SET decision=?, updated=? WHERE id=?",
                          (encode(batch) if batch else None, now, job_id)).rowcount:
            raise AgentError("not_found", msg("fs_unknown_job"))
        previous = {r.position: r for r in file_records.job_records(db, job_id)}
        additions = []
        for record in records:
            old = previous.get(record.position)
            if old is None:
                additions.append(record.source)
            elif (old.source.root, old.source.path) != (record.source.root, record.source.path):
                raise AgentError("plan_changed", msg("files_updated"))
            file_records.write_decision(db, job_id, record, old, now)
        if additions:
            self.check_sources(db, additions, job_id)

    def save_decisions(self, job_id, records: list[FileRecord], batch: dict):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._save_decisions(db, job_id, records, batch)

    @contextmanager
    def planning_sources(self, row, refs, *, preview=False):
        """Preview only checks ownership. Saving claims the files under the worker lock."""
        if row["status"] not in self.TERMINAL and row["body"].get("files"):
            yield
            return

        def claim(db, status, step, body):
            file_records.save_sources(db, row["id"], map(MediaRef.from_record, body.get("files", ())))
            body = {k: v for k, v in body.items() if k != "files"}
            db.execute("UPDATE jobs SET status=?, step=?, body=? WHERE id=?", (status, step, encode(body), row["id"]))

        with self.connect() as db:
            if not preview:
                db.execute("BEGIN IMMEDIATE")
            self.check_sources(db, tuple(map(MediaRef.from_record, refs)), row["id"])
            if preview:
                yield
                return
            claim(db, "NEEDS_INPUT", "plan", {**row["body"], "files": refs})
        try:
            yield
        except Exception:
            with self.connect() as db:
                claim(db, row["status"], row["step"], row["body"])
            raise

    @staticmethod
    def _job_record(row, db=None):
        job = {**dict(row), "body": json.loads(row["body"]),
               "updated": row["created"] if row["updated"] is None else row["updated"]}
        job.pop("decision")
        if db is not None:
            job["body"]["files"] = [r.source.record() for r in file_records.job_records(db, row["id"])]
        if details := job.pop("error_details"):
            job["error_details"] = json.loads(details)
        return job

    def job(self, job_id):
        with self.connect() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise AgentError("not_found", msg("fs_unknown_job"))
            job = self._job_record(row, db)
            if (job["step"] == "scrape" and job["status"] == "WAITING_EVENT"
                    and "scrape_wait_since" not in job.get("error_details", {})):
                # Older workers only recorded individual polls. Recover the first wait
                # since this scrape was queued, so upgrading cannot restart the timer.
                first = db.execute("""
                    SELECT MIN(at) FROM audit WHERE subject=? AND action='WAITING_EVENT:scrape'
                      AND id > (SELECT COALESCE(MAX(id), 0) FROM audit WHERE subject=? AND action='READY:scrape')
                    """, (job_id, job_id)).fetchone()[0]
                if first is not None:
                    job.setdefault("error_details", {})["scrape_wait_since"] = first
        return job

    @classmethod
    def pending_organization_plans(cls, db):
        rows = db.execute("""SELECT j.*, p.body AS plan_body FROM plans p JOIN jobs j ON j.plan=p.id
            WHERE p.kind='organization' AND p.status='ready'
              AND j.status='NEEDS_APPROVAL' AND j.step IN ('plan','apply')""")
        jobs, plans = {}, {}
        for row in rows:
            job = cls._job_record(row)
            job["body"]["files"] = []
            jobs[job["id"]] = job
            raw = job.pop("plan_body")
            if job["plan"] not in plans:
                plans[job["plan"]] = json.loads(raw)
        if not jobs:
            return
        file_records.load_parts(db, plans)
        for row in db.execute("""SELECT * FROM file_records WHERE job_id IN (SELECT value FROM json_each(?))
                                 ORDER BY job_id, position""", (encode(list(jobs)),)):
            jobs[row["job_id"]]["body"]["files"].append(file_records.file_record(row).source.record())
        active = cls._active_plans(db)
        for plan in plans.values():
            plan["status"] = "ready"
            cls._check_blocker(active, plan)
        for job in jobs.values():
            yield job, plans[job["plan"]]

    def jobs_for_plan(self, plan_id):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM jobs WHERE plan=?", (plan_id,))
            return [Job.from_record(self._job_record(row, db)) for row in rows]

    def recent_sources(self, db):
        """Use journaled sources for history. Include open work for the shared placement check."""
        attempts = db.execute("""SELECT DISTINCT i.root, i.path FROM operations o JOIN plan_items i
                                 ON i.plan_id=o.plan AND i.ordinal=o.ordinal AND i.part='link'
                                 WHERE o.state IN ('applied','preexisting')""")
        keys = self._source_views(attempts)
        rows = db.execute("""
            WITH recent(root,path) AS (
                SELECT json_extract(value,'$[0]'), json_extract(value,'$[1]') FROM json_each(?)
            ), files AS (
                SELECT j.id AS job, f.root, f.path, j.created, j.rowid AS seq, f.position, 0 AS part, f.position AS ordinal
                FROM jobs j JOIN file_records f ON f.job_id=j.id
                WHERE j.status IN ('NEEDS_INPUT','NEEDS_APPROVAL','FAILED')
                   OR (j.status!='DRY_RUN' AND (f.root,f.path) IN recent)
                UNION ALL
                SELECT j.id, i.root, i.path, j.created, j.rowid, NULL,
                       CASE i.part WHEN 'link' THEN 1 WHEN 'conflict' THEN 2 WHEN 'review' THEN 3 ELSE 4 END, i.ordinal
                FROM jobs j JOIN plan_items i ON i.plan_id=j.plan
                WHERE j.status IN ('NEEDS_INPUT','NEEDS_APPROVAL','FAILED')
                   OR (j.status!='DRY_RUN' AND (i.root,i.path) IN recent)
            ) SELECT job, root, path, position FROM files ORDER BY created DESC, seq DESC, part, ordinal""",
                          (encode(list(keys)),))
        sources = {}
        for job, root, path, position in rows:
            sources.setdefault((root, path), (job, position))
        return sources

    def jobs(self, pending=False, limit=100, offset=0, status=None):
        where = "WHERE status IN ('NEEDS_APPROVAL','NEEDS_INPUT')" if pending else ""
        filters = ()
        if status is not None:
            where, filters = "WHERE status=?", (status,)
        with self.connect() as db:
            rows = db.execute(f"SELECT id FROM jobs {where} ORDER BY created DESC, rowid DESC LIMIT ? OFFSET ?",
                              (*filters, limit, offset)).fetchall()
        return [self.job(row[0]) for row in rows]

    def job_counts(self, statuses):
        """Number of jobs in each of the given statuses."""
        with self.connect() as db:
            rows = db.execute(f"SELECT status, COUNT(*) FROM jobs WHERE status IN ({','.join('?' * len(statuses))}) "
                              "GROUP BY status", tuple(statuses)).fetchall()
        return {**dict.fromkeys(statuses, 0), **{row[0]: row[1] for row in rows}}

    def due(self):
        with self.connect() as db:
            return [tuple(row) for row in db.execute("""
                SELECT id, coalesce(updated, created) FROM jobs WHERE status IN ('READY','RUNNING','WAITING_EVENT')
                AND next_run<=? ORDER BY created LIMIT 100""", (time.time(),))]

    def job_update(self, job_id, status, step, plan, error=None, delay=0, attempts=0, *, body=None, error_details=None,
                   audit_event=None, decisions=None):
        with self.connect() as db:
            self._check_job_change(db, job_id, status, body)
            if body is not None:
                self._save_job_body(db, job_id, body)
            if decisions is not None:
                self._save_decisions(db, job_id, *decisions)
            file_records.select_plan(db, job_id, plan)
            now = time.time()
            db.execute("""UPDATE jobs SET status=?, step=?, plan=?, error=?, error_details=?, next_run=?, attempts=?, updated=?
                       WHERE id=?""", (status, step, plan, error, encode(error_details) if error_details else None,
                                       now + delay, attempts, now, job_id))
            if step != "scrape" or status not in {"READY", "RUNNING", "WAITING_EVENT"}:
                db.execute("DELETE FROM tmm_inflight WHERE owner=?", (job_id,))
            self._audit(db, job_id, f"{status}:{step}")
            if audit_event:
                self._audit(db, job_id, audit_event)

    def remember(self, scope, value):
        self.remember_many([(scope, value)])

    def merge_memory(self, scope, merge):
        """Apply a pure merge to the latest value, serializing writers across processes."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = MemoryReader(db).recall(scope)
            value = merge(previous)
            if value != previous:
                db.execute("INSERT OR REPLACE INTO memory VALUES (?, ?, ?)", (scope, encode(value), time.time()))
            return value

    def remember_many(self, entries, *, forget=()):
        with self.connect() as db:
            db.executemany("DELETE FROM memory WHERE scope=?", ((scope,) for scope in forget))
            db.executemany("INSERT OR REPLACE INTO memory VALUES (?, ?, ?)",
                           ((scope, encode(value), time.time()) for scope, value in entries))
            compact_chat_excerpts(db)

    def mapping_history(self, source, query, limit):
        with self.connect() as db:
            rows = db.execute("""SELECT path, confirmed_identity FROM (
                    SELECT path, confirmed_identity, confirmed_at, id,
                           row_number() OVER (PARTITION BY path, fingerprint ORDER BY confirmed_at DESC, id DESC) AS rank
                    FROM file_records WHERE root=? AND confirmed_identity IS NOT NULL
                ) WHERE rank=1 ORDER BY confirmed_at DESC, id DESC""", (source,))
            matches = []
            for path, raw in rows:
                value = json.loads(raw)
                if query.casefold() not in f"{path} {value['title']}".casefold():
                    continue
                matches.append({"source": source, "path": path, "mapping": value, "origin": "operator_confirmed"})
                if len(matches) >= limit:
                    break
            return matches

    def recall_all(self, prefix):
        """Remembered values whose scope starts with prefix, newest first, with the time they were stored."""
        with self.connect() as db:
            return self._recall_all(db, prefix)

    @staticmethod
    def _recall_all(db, prefix):
        rows = db.execute("SELECT scope, value, updated FROM memory WHERE substr(scope, 1, ?)=? "
                          "ORDER BY updated DESC, scope", (len(prefix), prefix))
        return [(scope, json.loads(value), updated) for scope, value, updated in rows]

    @staticmethod
    @contextmanager
    def read_existing(directory):
        """Inspect existing shared state without initializing or migrating a store."""
        path = directory / "mediaagent.sqlite3"
        if not path.exists():
            yield MemoryReader(None)
            return
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                yield MemoryReader(db)
        except sqlite3.Error:
            raise AgentError("configuration", msg("fs_migration_state")) from None

    @staticmethod
    def recall_existing(directory, scope, *, prefix=False):
        with Store.read_existing(directory) as reader:
            if prefix:
                return Store._recall_all(reader.db, scope) if reader.db is not None else []
            return reader.recall(scope)

    def recall(self, scope):
        with self.connect() as db:
            return MemoryReader(db).recall(scope)
