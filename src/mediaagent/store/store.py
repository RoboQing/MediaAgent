import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from datetime import date
from contextvars import ContextVar
from pathlib import Path

from ..domain import VIDEO, Job, JobStep, MediaRef, TaskPayload, valid_journal
from ..errors import AgentError, SourceOwned, settings_catalog


# The interface (cli, mcp, web, chat, planner or goal) whose capability call is running. Audit rows
# written while it is set record it; rows written outside a capability call record NULL.
AUDIT_INTERFACE = ContextVar("audit_interface", default=None)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def completion_key(torrent):
    digest = hashlib.sha256(encode([torrent["hash"], torrent["added_on"], torrent["files"]]).encode()).hexdigest()
    return f"qbit:{torrent['instance']}:{digest}"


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
    # The permanent triggers use only SQLite builtins so pre-upgrade writers still work.
    # This partial index is normally empty. An old writer may have left a longer first message.
    long_message = f"length(first_message) > {CHAT_TITLE_LIMIT}"
    if db.execute(f"SELECT 1 FROM chat_sessions WHERE {long_message} LIMIT 1").fetchone():
        db.create_function("excerpt", 1, chat_excerpt)
        db.execute(f"UPDATE chat_sessions SET first_message=excerpt(first_message) WHERE {long_message}")


def install_chat_index(db):
    """Backfill existing turns once. Triggers also cover older INSERT OR REPLACE writers."""
    exists = "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chat_sessions'"
    if db.execute(exists).fetchone():
        return
    db.execute("BEGIN IMMEDIATE")
    if db.execute(exists).fetchone():  # A concurrent opener installed it while we waited.
        return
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
    db.execute(f"INSERT INTO chat_turns SELECT {columns} FROM memory WHERE scope GLOB 'chat:*'")


def migrate_v030_changed_sources(db):
    marker = "migration:v030-changed-sources"
    if MemoryReader(db).recall(marker):
        return
    # Claim and backfill in one transaction, including when two processes open the store.
    if not db.execute("INSERT OR IGNORE INTO memory VALUES (?, 'true', ?)", (marker, time.time())).rowcount:
        return
    prefix = "Source changed: "
    rows = db.execute("""SELECT id, error, body FROM jobs
                         WHERE status='NEEDS_INPUT' AND step='plan' AND error GLOB ?""", (prefix + "*",))
    for row in rows:
        body = json.loads(row["body"])
        paths = row["error"][len(prefix):] + ", "
        # v0.3.0 joined changed paths in file order with an unescaped ", ". Match the
        # entire list against recorded paths, including names that contain the delimiter.
        ends = {0}
        matches = []
        for ref in body.get("files", []):
            path = ref["path"] + ", "
            spans = [(start, start + len(path)) for start in ends if paths.startswith(path, start)]
            if spans:
                ends.update(end for _, end in spans)
                matches.append((ref, spans))
        # Only complete matches count. If the old text is ambiguous, review each possible video.
        ends = {len(paths)}
        changed = False
        for ref, spans in reversed(matches):
            starts = [start for start, end in spans if end in ends]
            if starts:
                ends.update(starts)
                if Path(ref["path"]).suffix.lower() in VIDEO:
                    ref["source_changed"] = True
                    changed = True
        if changed:
            db.execute("UPDATE jobs SET body=? WHERE id=?", (encode(body), row["id"]))


def migrate_chat_follow_policy(db):
    """Pin choices saved by the first chat follow implementation, including pending replans."""
    marker = "migration:chat-follow-policy"
    if MemoryReader(db).recall(marker):
        return
    if not db.execute("INSERT OR IGNORE INTO memory VALUES (?, 'true', ?)", (marker, time.time())).rowcount:
        return
    # Chat goals have turn-derived UUIDv5 IDs. Ordinary harness goals use UUIDv4.
    chat_goals = """SELECT id FROM goals WHERE substr(id, 13, 1)='5'
                    AND json_extract(policy, '$.explicit')=json_array('approval')"""
    # Old chat admission always paired auto with rehearsal and manual with apply.
    # Approval survived replan even when replan had already changed execution.
    db.execute(f"""WITH chat_goals AS ({chat_goals})
        UPDATE jobs SET body=json_set(body, '$.task_policy.explicit', json_array('approval','execution'),
            '$.task_policy.execution', CASE json_extract(body, '$.task_policy.approval')
                                       WHEN 'auto' THEN 'dry_run' ELSE 'apply' END)
        WHERE status NOT IN ('COMPLETED','CANCELLED')
          AND json_extract(body, '$.task_policy.explicit')=json_array('approval')
          AND (event_key GLOB 'chat:*' OR (json_extract(body, '$.task_policy.trigger')='goal' AND
               ((event_key GLOB 'goal:*:organize:*' AND substr(event_key,6,32) IN chat_goals)
                OR id IN (SELECT job FROM goal_proposals WHERE goal IN chat_goals AND job IS NOT NULL))))""")
    db.execute(f"""UPDATE goals SET policy=json_set(policy, '$.explicit', json_array('approval','execution'))
                   WHERE id IN ({chat_goals})""")


class MemoryReader:
    """Read memory records from one SQLite snapshot."""
    def __init__(self, db):
        self.db = db

    def recall(self, scope):
        result = self.db.execute("SELECT value FROM memory WHERE scope=?", (scope,)).fetchone()
        return json.loads(result[0]) if result else None


class Store:
    TERMINAL = ("COMPLETED", "CANCELLED", "DRY_RUN")

    def __init__(self, directory, *, source_locator=None):
        self._source_locator = source_locator
        directory.mkdir(parents=True, exist_ok=True)
        self.filename = directory / "mediaagent.sqlite3"
        self.existing = self.filename.exists()
        with self.connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 2:
                raise AgentError("database_version", "Database is newer than this application")
            if version == 0:
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE IF NOT EXISTS plans (
                        id TEXT PRIMARY KEY, version INTEGER NOT NULL, kind TEXT NOT NULL,
                        body TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS operations (
                        plan TEXT NOT NULL REFERENCES plans(id), ordinal INTEGER NOT NULL,
                        state TEXT NOT NULL, PRIMARY KEY(plan, ordinal)
                    );
                    CREATE TABLE IF NOT EXISTS audit (
                        id INTEGER PRIMARY KEY, subject TEXT NOT NULL,
                        action TEXT NOT NULL, at REAL NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS jobs (
                        id TEXT PRIMARY KEY, event_key TEXT UNIQUE, goal TEXT NOT NULL,
                        body TEXT NOT NULL, status TEXT NOT NULL, step TEXT NOT NULL,
                        plan TEXT, attempts INTEGER NOT NULL DEFAULT 0, next_run REAL NOT NULL,
                        error TEXT, created REAL NOT NULL, updated REAL
                    );
                    CREATE TABLE IF NOT EXISTS memory (
                        scope TEXT PRIMARY KEY, value TEXT NOT NULL, updated REAL NOT NULL
                    );
                    PRAGMA user_version = 1;
                    COMMIT;
                """)

            if version < 2:
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE IF NOT EXISTS goals (
                        id TEXT PRIMARY KEY, objective TEXT NOT NULL, backend TEXT NOT NULL,
                        policy TEXT NOT NULL, files TEXT NOT NULL, phase TEXT NOT NULL, created REAL NOT NULL,
                        detail TEXT, token_digest TEXT UNIQUE, expires REAL
                    );
                    CREATE TABLE IF NOT EXISTS goal_proposals (
                        id TEXT PRIMARY KEY, goal TEXT NOT NULL REFERENCES goals(id), kind TEXT NOT NULL,
                        payload TEXT NOT NULL, state TEXT NOT NULL, job TEXT REFERENCES jobs(id)
                    );
                    CREATE INDEX IF NOT EXISTS goal_proposals_goal ON goal_proposals(goal);
                    PRAGMA user_version = 2;
                    COMMIT;
                """)
            tables = db.execute("""SELECT COUNT(*) FROM sqlite_master WHERE type='table'
                                   AND name IN ('web_admin', 'web_sessions')""").fetchone()[0]
            if tables < 2:
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE IF NOT EXISTS web_admin (
                        id INTEGER PRIMARY KEY CHECK (id = 1), username TEXT NOT NULL,
                        salt BLOB NOT NULL, scrypt_hash BLOB NOT NULL,
                        n INTEGER NOT NULL, r INTEGER NOT NULL, p INTEGER NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS web_sessions (
                        digest BLOB PRIMARY KEY NOT NULL, expires REAL NOT NULL
                    );
                    COMMIT;
                """)

            db.execute("""CREATE TABLE IF NOT EXISTS tmm_inflight (
                folder TEXT PRIMARY KEY, owner TEXT NOT NULL, expires REAL NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS model_usage (
                at REAL NOT NULL, backend TEXT NOT NULL, provider TEXT NOT NULL, interface TEXT NOT NULL,
                model TEXT NOT NULL, purpose TEXT NOT NULL, input_tokens INTEGER, output_tokens INTEGER,
                cache_read_tokens INTEGER, cache_creation_tokens INTEGER, failed INTEGER NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS model_usage_time ON model_usage(at)")

            db.execute("""CREATE TABLE IF NOT EXISTS model_usage_daily (
                day TEXT NOT NULL, backend TEXT NOT NULL, provider TEXT NOT NULL, interface TEXT NOT NULL,
                model TEXT NOT NULL, purpose TEXT NOT NULL, calls INTEGER NOT NULL, failed_calls INTEGER NOT NULL,
                input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER, cache_creation_tokens INTEGER,
                uncached_input INTEGER NOT NULL, unknown_tokens INTEGER NOT NULL,
                PRIMARY KEY(day, backend, provider, interface, model, purpose)
            ) WITHOUT ROWID""")

            # Additive columns without a version bump, so older releases can still open the database.
            for table, column, datatype in (("audit", "interface", "TEXT"), ("jobs", "updated", "REAL"),
                                            ("jobs", "error_details", "TEXT"),
                                            ("audit", "confirmation_used", "INTEGER NOT NULL DEFAULT 0"),
                                            ("web_sessions", "confirmed_until", "REAL")):
                if column not in {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}:
                    try:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {datatype}")
                    except sqlite3.OperationalError as exc:
                        if "duplicate column" not in str(exc):  # another process added it first
                            raise
            db.execute("""CREATE INDEX IF NOT EXISTS setup_draft_before ON memory(
                json_extract(value, '$.before'), json_extract(value, '$.key'))
                WHERE scope GLOB 'setup:draft:*'""")
            db.execute("""CREATE INDEX IF NOT EXISTS pending_draft_predecessor ON memory(
                json_extract(value,'$.before'), json_extract(value,'$.key'), updated)
                WHERE scope GLOB 'setup:draft:*' AND json_extract(value,'$.discarded') IS NULL""")
            db.execute("""CREATE INDEX IF NOT EXISTS pending_goal_decisions ON goal_proposals(goal)
                          WHERE job IS NULL AND state='NEEDS_APPROVAL'""")
            db.execute("CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status)")
            db.execute("""CREATE INDEX IF NOT EXISTS active_plans ON plans(status)
                          WHERE status IN ('applying','rolling_back')""")
            # Small transaction-local counters let the WebUI check for changes without
            # materializing plans or scanning the library and download mounts.
            db.execute("CREATE TABLE IF NOT EXISTS list_versions (topic TEXT PRIMARY KEY, version INTEGER NOT NULL)")
            for topic, table, condition in (
                ("jobs", "jobs", ""), ("failed", "jobs", "{row}.status='FAILED'"),
                ("pending", "jobs", "{row}.status IN ('NEEDS_INPUT','NEEDS_APPROVAL')"),
                ("plans", "plans", ""), ("goals", "goals", ""),
                ("decisions", "goal_proposals", ""),
                ("settings", "memory", "{row}.scope GLOB 'settings:*' OR {row}.scope GLOB 'setup:*'"),
                ("owners", "memory", "{row}.scope GLOB 'plan:job:*'"),
            ):
                for event in ("insert", "update", "delete"):
                    rows = {"insert": ["new"], "update": ["old", "new"], "delete": ["old"]}[event]
                    when = "WHEN " + " OR ".join(condition.format(row=row) for row in rows) if condition else ""
                    db.execute(f"""CREATE TRIGGER IF NOT EXISTS list_{topic}_{event} AFTER {event} ON {table} {when}
                                   BEGIN INSERT INTO list_versions VALUES ('{topic}', 1)
                                   ON CONFLICT(topic) DO UPDATE SET version=version+1; END""")
            install_chat_index(db)
            if not MemoryReader(db).recall("migration:plan-jobs-v3") and db.execute(
                    "INSERT OR IGNORE INTO memory VALUES ('migration:plan-jobs-v3','true',?)",
                    (time.time(),)).rowcount:
                # A completion-time owner can be the job that retried another job's partial apply.
                db.execute("""DELETE FROM memory WHERE scope GLOB 'plan:job:*' AND (scope,value) NOT IN (
                    SELECT 'plan:job:' || plan, json_quote(min(id)) FROM jobs WHERE plan IS NOT NULL
                    GROUP BY plan HAVING count(*)=1 AND min(status)!='DRY_RUN')""")
                db.execute("""INSERT OR IGNORE INTO memory(scope,value,updated)
                    WITH sole_job AS (
                        SELECT plan, min(id) AS id FROM jobs WHERE plan IS NOT NULL
                        GROUP BY plan HAVING count(*)=1
                    ), single_run AS (
                        SELECT subject AS plan, max(id) AS finished FROM audit
                        WHERE action IN ('applying','applied') GROUP BY subject
                        HAVING count(*)=2 AND min(CASE WHEN action='applying' THEN id END)
                                              < max(CASE WHEN action='applied' THEN id END)
                    )
                    SELECT 'plan:job:' || run.plan, json_quote(j.id), max(event.at)
                    FROM single_run run JOIN sole_job ON sole_job.plan=run.plan JOIN jobs j ON j.id=sole_job.id
                    JOIN audit event ON event.subject=j.id AND event.action='READY:scrape' AND event.id>run.finished
                    WHERE j.step IN ('scrape','refresh','verify','done') AND j.status!='DRY_RUN'
                    GROUP BY run.plan""")
                db.executemany("INSERT OR IGNORE INTO memory VALUES (?,'true',?)",
                               [(marker, time.time()) for marker in ("migration:plan-jobs", "migration:plan-jobs-v2")])
            db.execute(f"""CREATE INDEX IF NOT EXISTS chat_long_excerpts ON chat_sessions(id)
                           WHERE length(first_message) > {CHAT_TITLE_LIMIT}""")
            compact_chat_excerpts(db)
            migrate_v030_changed_sources(db)
            migrate_chat_follow_policy(db)
            marker = "migration:organizing-modes"
            if not MemoryReader(db).recall(marker) and db.execute(
                    "INSERT OR IGNORE INTO memory VALUES (?, 'true', ?)", (marker, time.time())).rowcount:
                db.execute("""UPDATE jobs SET status='DRY_RUN', step='done', updated=?, error=NULL
                              WHERE status='NEEDS_APPROVAL' AND step='apply'
                                AND json_extract(body,'$.task_policy.execution')='dry_run'
                                AND plan IN (SELECT id FROM plans WHERE kind='organization' AND status='ready')""",
                           (time.time(),))
                # Re-check automatically approved plans through the worker and executor. Keep
                # explicit safety failures and partial filesystem journals with their operator.
                db.execute("""UPDATE jobs SET status='READY', step='plan', next_run=0, updated=?
                              WHERE status='NEEDS_APPROVAL' AND step='apply' AND error IS NULL
                                AND json_extract(body,'$.task_policy.approval')='auto'
                                AND json_extract(body,'$.task_policy.execution')='apply'
                                AND plan IN (SELECT id FROM plans WHERE kind='organization' AND status='ready')""",
                           (time.time(),))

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
            generation = 0
            while True:
                seed = [1, kind, body] + ([generation] if generation else [])
                plan_id = hashlib.sha256(encode(seed).encode()).hexdigest()[:32]
                row = db.execute("SELECT status FROM plans WHERE id=?", (plan_id,)).fetchone()
                if row is None or row["status"] not in finished:
                    break
                generation += 1
            db.execute("INSERT OR IGNORE INTO plans VALUES (?, 1, ?, ?, 'ready', ?)",
                       (plan_id, kind, encode(body), time.time()))
        return self.plan(plan_id)

    def prior_show_targets(self, storage, work_ids):
        with self.connect() as db:
            return db.execute("""SELECT DISTINCT json_extract(item.value, '$.tmdb_id'), json_extract(item.value, '$.target')
                FROM plans, json_each(plans.body, '$.items') AS item
                WHERE plans.kind = 'organization' AND json_extract(plans.body, '$.storage') = ?
                  AND json_extract(item.value, '$.type') = 'tv'
                  AND json_extract(item.value, '$.tmdb_id') IN (SELECT value FROM json_each(?))""",
                              (storage, encode(list(work_ids)))).fetchall()

    # Different approval policies can share the same filesystem operations.
    _PLANS_WITH_BLOCKER = """SELECT p.*,
        CASE WHEN p.kind='organization' AND p.status='ready' THEN (
            SELECT a.id FROM plans a WHERE a.kind='organization' AND a.status IN ('applying','rolling_back')
              AND json_extract(a.body,'$.storage') IS json_extract(p.body,'$.storage')
              AND json_extract(a.body,'$.items') = json_extract(p.body,'$.items') LIMIT 1
        ) END AS blocking_plan FROM plans p"""

    def plan(self, plan_id):
        with self.connect() as db:
            row = db.execute(self._PLANS_WITH_BLOCKER + " WHERE p.id=?", (plan_id,)).fetchone()
            if row is None:
                raise AgentError("not_found", "Unknown plan")
            metadata = {key: row[key] for key in ("id", "version", "kind", "status", "created")}
            if active := row["blocking_plan"]:
                metadata["blocking_plan"] = active
                metadata["blocking_job"] = MemoryReader(db).recall("plan:job:" + active)
            return {**metadata, **json.loads(row["body"]),
                    "executing_job": MemoryReader(db).recall("plan:job:" + plan_id),
                    "operations": {r[0]: r[1] for r in db.execute(
                        "SELECT ordinal, state FROM operations WHERE plan=?", (plan_id,))}}

    def mark(self, plan_id, state, ordinal=None, *, executing_job=None):
        with self.connect() as db:
            if ordinal is None and state == "applying":
                db.execute("""INSERT OR IGNORE INTO memory(scope,value,updated)
                              SELECT ?, ?, ? FROM plans WHERE id=? AND status='ready'""",
                           ("plan:job:" + plan_id, encode(executing_job), time.time(), plan_id))
            if ordinal is None:
                db.execute("UPDATE plans SET status=? WHERE id=?", (state, plan_id))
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
        return lambda root, path: (root, path)

    def source_owners(self, db, files, job_id=None):
        """Map requested (root, path) pairs to unfinished jobs, excluding the caller."""
        if not files:
            return {}
        locate = self.source_locator()
        requested = {(ref.root, ref.path): locate(ref.root, ref.path) for ref in files}
        wanted = set(requested.values())
        owners = {}
        rows = db.execute("""SELECT id, json_extract(body, '$.files') FROM jobs
                             WHERE status NOT IN (?,?,?) AND id IS NOT ?""", (*self.TERMINAL, job_id))
        for owner, stored in rows:
            for ref in json.loads(stored or "[]"):
                location = locate(ref["root"], ref["path"])
                if location in wanted:
                    owners.setdefault(location, owner)
        return {key: owners[location] for key, location in requested.items() if location in owners}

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

    def enqueue(self, goal, body: TaskPayload, event_key=None, step=JobStep.PLAN):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = (db.execute("SELECT id FROM jobs WHERE event_key=?", (event_key,)).fetchone()
                        if event_key is not None else None)
            job_id = existing[0] if existing else self.check_sources(db, body.files)
            if not job_id:
                job_id = uuid.uuid4().hex
                now = time.time()
                db.execute("""INSERT INTO jobs
                           (id, event_key, goal, body, status, step, next_run, created, updated)
                           VALUES (?, ?, ?, ?, 'READY', ?, ?, ?, ?)""",
                           (job_id, event_key, goal, encode(body.record()), step, now, now, now))
        return self.job(job_id)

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
                SELECT jobs.id, plans.body FROM jobs JOIN plans ON jobs.plan=plans.id
                WHERE plans.kind='organization' AND jobs.status NOT IN ('COMPLETED','CANCELLED')
                  AND NOT (jobs.step='scrape' AND jobs.status IN ('NEEDS_INPUT','FAILED'))
                  AND NOT (jobs.step IN ('refresh','verify') AND json_extract(jobs.body, '$.step_notes.scrape') IS NOT NULL)
                ORDER BY jobs.created""")
            for job_id, body in rows:
                for item in json.loads(body)["items"]:
                    yield job_id, item

    def owns_seed(self, storage, path):
        """An earlier episode in the same show may own the shared tvshow.nfo."""
        with self.connect() as db:
            return db.execute("""SELECT 1 FROM plans p JOIN memory m ON m.scope='seed:' || p.id || ':' || ?
                                 WHERE p.kind='organization' AND p.status='applied' AND m.value='true'
                                   AND json_extract(p.body, '$.storage')=? LIMIT 1""", (path, storage)).fetchone() is not None

    def link_operations(self, sources, exclude_plan=None, *, with_times=False):
        """Only journaled attempts are evidence. A planned destination alone says nothing."""
        locate = self.source_locator()
        requested = {}
        for key in sources:
            requested.setdefault(locate(*key), set()).add(key)
        if not requested:
            return
        with self.connect() as db:
            rows = db.execute("""
                SELECT p.id, p.status, p.body, json_extract(m.value, '$'),
                       (SELECT json_group_array(json_array(ordinal, state)) FROM operations WHERE plan=p.id)
                FROM plans p LEFT JOIN memory m ON m.scope='plan:job:' || p.id
                WHERE p.id IS NOT ? AND p.kind IN ('organization','migration')
                  AND (p.status='applied' OR EXISTS (SELECT 1 FROM operations WHERE plan=p.id))
                ORDER BY p.rowid""", (exclude_plan,))
            matches = []
            for plan, status, raw, job, journal in rows:
                body = json.loads(raw)
                items = body["items"]
                states = dict(json.loads(journal))
                valid = valid_journal(status, len(items), states)
                for i, item in enumerate(items):
                    if valid and i not in states:
                        continue
                    if keys := requested.get(locate(item["root"], item["source"])):
                        state = states[i] if valid else "inconsistent"
                        matches.append((plan, f"{i}:{state}", keys, item, state, body.get("storage"), job))
            # Operation timestamps live in the audit log. Fetch them once for the requested page.
            times = {}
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
                    SELECT o.rowid AS seq, o.plan, o.ordinal, o.state,
                           json_extract(p.body, printf('$.items[%u].target', o.ordinal)) AS target
                    FROM operations o JOIN plans p ON p.id=o.plan
                    WHERE o.rowid >= (SELECT min(rowid) FROM operations WHERE plan=?)
                )
                SELECT a.ordinal FROM links a JOIN links b ON b.target=a.target AND b.seq>a.seq
                WHERE a.plan=? AND a.state IN ('applying','applied','reverting')""", (plan_id, plan_id))}

    def organized_items(self, target=None):
        """Pair each organized item with the latest applied link operation for its path."""
        condition = "AND json_extract(item, '$.target')=?" if target is not None else ""
        with self.connect() as db:
            rows = db.execute(f"""
                SELECT p.kind, json_extract(p.body, '$.storage'), json_extract(p.body, '$.items[' || o.ordinal || ']') AS item
                FROM operations o JOIN plans p ON p.id=o.plan
                WHERE p.kind IN ('organization','migration') AND p.status='applied'
                  AND o.state IN ('applied','preexisting') {condition}
                ORDER BY o.rowid DESC""", (target,) if target is not None else ())
            latest = {}
            organized = set()
            for kind, storage, item in rows:
                record = json.loads(item)
                name = record["target"]
                if name in organized:
                    continue
                operation = latest.setdefault(name, record)
                if kind == "organization":
                    organized.add(name)
                    if record["fingerprint"] == operation["fingerprint"]:
                        yield record, operation, storage

    def managed_links(self, storage):
        """Latest recorded operation for each link on the current storage layout."""
        with self.connect() as db:
            rows = db.execute("""
                SELECT json_extract(p.body, '$.items[' || o.ordinal || ']')
                FROM operations o JOIN plans p ON p.id=o.plan
                WHERE p.kind IN ('migration','organization') AND p.status='applied'
                  AND o.state IN ('applied','preexisting') AND json_extract(p.body,'$.storage')=?
                ORDER BY o.rowid""", (storage,))
            items = (json.loads(row[0]) for row in rows)
            return {item["target"]: item for item in items}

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

    def subtitle_proposals(self, plan_id):
        with self.connect() as db:
            return [dict(row) for row in db.execute("""
                SELECT goal AS goal_id, id AS proposal_id FROM goal_proposals
                WHERE kind='subtitles' AND json_extract(payload,'$.plan')=?""", (plan_id,))]

    def upload_reference_records(self, cutoff):
        """Yield persisted evidence from live work and every turn of recently active chats."""
        with self.connect() as db:
            for goal, body, plan in db.execute("""
                SELECT j.goal, j.body, p.body FROM jobs j LEFT JOIN plans p ON j.plan=p.id
                WHERE j.status NOT IN ('COMPLETED','CANCELLED','DRY_RUN')"""):
                yield goal, False
                yield json.loads(body), False
                if plan is not None:
                    yield json.loads(plan), False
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
                               coalesce(json_extract(body, '$.download.instance'), json_extract(body, '$.added.instance'),
                                        json_extract(body, '$.instance')) AS instance
                            FROM jobs"""

    def pending_download_work(self, instance, hashes):
        """Collect unresolved snapshots and file-based organization work before probing storage."""
        snapshots, videos = {}, set()
        if not hashes:
            return snapshots, videos
        with self.connect() as db:
            rows = db.execute(f"""
                SELECT torrent,
                       coalesce(json_extract(body, '$.download.added_on'), json_extract(body, '$.added.added_on')),
                       coalesce(json_extract(body, '$.download.category'), json_extract(body, '$.added.category')),
                       CASE WHEN torrent IS NULL THEN json_extract(body, '$.files') END
                FROM ({self._download_jobs_sql})
                WHERE status NOT IN ('COMPLETED','CANCELLED','DRY_RUN')
                  AND step IN ('download','download_wait','added_wait','plan','apply')
                  AND ((goal='organize_and_scrape' AND instance=? AND torrent IN (SELECT value FROM json_each(?)))
                       OR (torrent IS NULL AND json_array_length(body, '$.files') > 0))""",
                              (instance, encode(hashes)))
            for digest, added, category, files in rows:
                if digest:
                    snapshots.setdefault(digest, set()).add((added, category))
                elif files:
                    videos.update((item["root"], item["path"]) for item in json.loads(files)
                                  if Path(item["path"]).suffix.lower() in VIDEO)
        return snapshots, videos

    def download_reviews(self, snapshot):
        """Read completed decisions and cancelled reviews for the same completion event."""
        key = completion_key(snapshot)
        with self.connect() as db:
            rows = db.execute("""
                SELECT j.id, j.status, m.value, json_extract(j.body, '$.download')
                FROM jobs j JOIN memory m ON m.scope =
                    (CASE j.status WHEN 'CANCELLED' THEN 'review:' ELSE 'decision:' END) || j.id
                WHERE j.event_key IS NULL AND j.status IN ('COMPLETED','CANCELLED') AND j.plan IS NULL
                  AND json_extract(j.body, '$.download.hash') = ?
                ORDER BY j.rowid""", (snapshot["hash"],))
            return [(job_id, status, json.loads(value)) for job_id, status, value, saved in rows
                    if completion_key(json.loads(saved)) == key]

    def download_job_history(self, instance, torrent_hash, paths, owner=None):
        with self.connect() as db:
            rows = db.execute(f"""
                SELECT id, status, created, json_extract(body, '$.task_policy') AS policy
                FROM ({self._download_jobs_sql})
                WHERE id=? OR (instance=? AND torrent=?) OR (event_key GLOB 'chat:*' AND EXISTS (
                    SELECT 1 FROM json_each(body, '$.files') AS file
                    WHERE (json_extract(file.value, '$.root'), json_extract(file.value, '$.path')) IN
                        (SELECT json_extract(value, '$[0]'), json_extract(value, '$[1]') FROM json_each(?))))
                ORDER BY created DESC, sequence DESC""", (owner, instance, torrent_hash, encode(paths)))
            return [{**dict(row), "policy": json.loads(row["policy"]) if row["policy"] else None} for row in rows]

    def download_jobs(self, instance, hashes):
        """Map torrent hashes of one downloader instance to their newest job, whatever event created it."""
        hashes = sorted({value.lower() for value in hashes})
        if not hashes:
            return {}
        with self.connect() as db:
            rows = db.execute(f"""
                SELECT id, status, torrent FROM ({self._download_jobs_sql})
                WHERE instance=? AND torrent IN ({",".join("?" * len(hashes))}) ORDER BY created, sequence""",
                              (instance, *hashes)).fetchall()
        return {row["torrent"]: {"id": row["id"], "status": row["status"]} for row in rows}

    def _check_job_change(self, db, job_id, status, body):
        if status in self.TERMINAL:
            return
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT status, json_extract(body, '$.files') FROM jobs
                            WHERE id=? AND (? OR status IN (?,?,?))""",
                         (job_id, body is not None, *self.TERMINAL)).fetchone()
        if not row or (status is None and row["status"] in self.TERMINAL):
            return
        previous = json.loads(row[1] or "[]")
        files = body.files if body is not None else tuple(map(MediaRef.from_record, previous))
        # Updating fingerprints or retrying an old shared journal acquires no new files.
        if row["status"] not in self.TERMINAL:
            owned = {(ref["root"], ref["path"]) for ref in previous}
            if all((ref.root, ref.path) in owned for ref in files):
                return
        self.check_sources(db, files, job_id)

    def job_files(self, job_id, body: TaskPayload):
        with self.connect() as db:
            self._check_job_change(db, job_id, None, body)
            db.execute("UPDATE jobs SET body=? WHERE id=?", (encode(body.record()), job_id))

    @contextmanager
    def planning_sources(self, row, refs, *, preview=False):
        """Preview only checks ownership. Saving claims the files under the worker lock."""
        if row["status"] not in self.TERMINAL and row["body"].get("files"):
            yield
            return
        with self.connect() as db:
            if not preview:
                db.execute("BEGIN IMMEDIATE")
            self.check_sources(db, tuple(map(MediaRef.from_record, refs)), row["id"])
            if preview:
                yield
                return
            db.execute("UPDATE jobs SET status='NEEDS_INPUT', step='plan', body=? WHERE id=?",
                       (encode({**row["body"], "files": refs}), row["id"]))
        try:
            yield
        except Exception:
            with self.connect() as db:
                db.execute("UPDATE jobs SET status=?, step=?, body=? WHERE id=?",
                           (row["status"], row["step"], encode(row["body"]), row["id"]))
            raise

    @staticmethod
    def _job_record(row):
        job = {**dict(row), "body": json.loads(row["body"]),
               "updated": row["created"] if row["updated"] is None else row["updated"]}
        if details := job.pop("error_details"):
            job["error_details"] = json.loads(details)
        return job

    def job(self, job_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise AgentError("not_found", "Unknown job")
            job = self._job_record(row)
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
        rows = db.execute(f"""SELECT j.*, p.body AS plan_body, p.status AS plan_status, p.blocking_plan
            FROM ({cls._PLANS_WITH_BLOCKER}) p JOIN jobs j ON j.plan=p.id
            WHERE p.kind='organization' AND p.status='ready'
              AND j.status='NEEDS_APPROVAL' AND j.step IN ('plan','apply')""")
        for row in rows:
            job = cls._job_record(row)
            plan = json.loads(job.pop("plan_body"))
            plan["status"] = job.pop("plan_status")
            plan["blocking_plan"] = job.pop("blocking_plan")
            yield job, plan

    def jobs_for_plan(self, plan_id):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM jobs WHERE plan=?", (plan_id,))
            return [Job.from_record(self._job_record(row)) for row in rows]

    @staticmethod
    def history_sources(db):
        """Source lists in history order, including jobs placed by an independent plan."""
        for job, files, plan in db.execute("""
                SELECT j.id, json_extract(j.body, '$.files'), p.body
                FROM jobs j LEFT JOIN plans p ON p.id=j.plan
                WHERE j.status!='DRY_RUN' ORDER BY j.created DESC, j.rowid DESC"""):
            yield job, json.loads(files or "[]"), json.loads(plan) if plan else None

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

    def job_update(self, job_id, status, step, plan, error=None, delay=0, attempts=0, *, body=None, error_details=None, audit_event=None):
        with self.connect() as db:
            self._check_job_change(db, job_id, status, body)
            now = time.time()
            db.execute("""UPDATE jobs SET status=?, step=?, plan=?, error=?, error_details=?, next_run=?, attempts=?, updated=?
                       WHERE id=?""", (status, step, plan, error, encode(error_details) if error_details else None,
                                       now + delay, attempts, now, job_id))
            if body is not None:
                db.execute("UPDATE jobs SET body=? WHERE id=?", (encode(body.record()), job_id))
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
            rows = db.execute("SELECT scope, value FROM memory WHERE scope LIKE '[%' ORDER BY updated DESC")
            matches = []
            for row in rows:
                scope = json.loads(row["scope"])
                if len(scope) != 3 or scope[0] != source:
                    continue
                value = json.loads(row["value"])
                if query.casefold() not in f"{scope[1]} {value.get('title', '')}".casefold():
                    continue
                matches.append({"source": scope[0], "path": scope[1], "mapping": value,
                                "origin": "operator_confirmed"})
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
    def recall_existing(directory, scope, *, prefix=False):
        """Inspect existing shared state without initializing or migrating a store."""
        path = directory / "mediaagent.sqlite3"
        if not path.exists():
            return [] if prefix else None
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                if prefix:
                    return Store._recall_all(db, scope)
                row = db.execute("SELECT value FROM memory WHERE scope=?", (scope,)).fetchone()
        except sqlite3.Error:
            raise AgentError("configuration", "Cannot inspect shared migration state") from None
        return json.loads(row[0]) if row else None

    def recall(self, scope):
        with self.connect() as db:
            return MemoryReader(db).recall(scope)
