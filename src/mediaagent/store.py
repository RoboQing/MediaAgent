import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

from .domain import JobStep, TaskPayload
from .errors import AgentError


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class Store:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.filename = directory / "mediaagent.sqlite3"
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
                        error TEXT, created REAL NOT NULL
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

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.filename, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA synchronous = FULL")
        try:
            with db:
                yield db
        finally:
            db.close()

    @contextmanager
    def lock(self, name="execution"):
        # A separate SQLite writer lock survives across journal commits and releases on process exit.
        lock = sqlite3.connect(self.filename.with_name(f"{name}.sqlite3"), timeout=1)
        try:
            try:
                lock.execute("BEGIN EXCLUSIVE")
            except sqlite3.OperationalError as exc:
                raise AgentError("busy", f"{name} is already in progress") from exc
            yield
        finally:
            lock.close()

    def save_plan(self, kind, body):
        # Identical plans share an id, except that a rolled-back plan is finished: planning the same
        # work again starts a new generation instead of returning the plan that can no longer apply.
        with self.connect() as db:
            for generation in range(1000):
                seed = [1, kind, body] + ([generation] if generation else [])
                plan_id = hashlib.sha256(encode(seed).encode()).hexdigest()[:32]
                row = db.execute("SELECT status FROM plans WHERE id=?", (plan_id,)).fetchone()
                if row is None or row["status"] != "rolled_back":
                    break
            db.execute("INSERT OR IGNORE INTO plans VALUES (?, 1, ?, ?, 'ready', ?)",
                       (plan_id, kind, encode(body), time.time()))
        return self.plan(plan_id)

    def plan(self, plan_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM plans WHERE id=?", (plan_id,)).fetchone()
            if row is None:
                raise AgentError("not_found", "Unknown plan")
            metadata = {key: row[key] for key in ("id", "version", "kind", "status", "created")}
            return {**metadata, **json.loads(row["body"]),
                    "operations": {r[0]: r[1] for r in db.execute(
                        "SELECT ordinal, state FROM operations WHERE plan=?", (plan_id,))}}

    def mark(self, plan_id, state, ordinal=None):
        with self.connect() as db:
            if ordinal is None:
                db.execute("UPDATE plans SET status=? WHERE id=?", (state, plan_id))
            else:
                db.execute("INSERT OR REPLACE INTO operations VALUES (?, ?, ?)", (plan_id, ordinal, state))
            db.execute("INSERT INTO audit(subject, action, at) VALUES (?, ?, ?)",
                       (plan_id, state if ordinal is None else f"{ordinal}:{state}", time.time()))

    def enqueue(self, goal, body: TaskPayload, event_key=None, step=JobStep.PLAN):
        job_id = uuid.uuid4().hex
        now = time.time()
        with self.connect() as db:
            db.execute("""INSERT OR IGNORE INTO jobs
                       (id, event_key, goal, body, status, step, next_run, created)
                       VALUES (?, ?, ?, ?, 'READY', ?, ?, ?)""",
                       (job_id, event_key, goal, encode(body.record()), step, now, now))
            if event_key is not None:
                job_id = db.execute("SELECT id FROM jobs WHERE event_key=?", (event_key,)).fetchone()[0]
        return self.job(job_id)

    def job_for_event(self, event_key):
        with self.connect() as db:
            row = db.execute("SELECT id FROM jobs WHERE event_key=?", (event_key,)).fetchone()
        return self.job(row[0]) if row else None

    def job_files(self, job_id, body: TaskPayload):
        with self.connect() as db:
            db.execute("UPDATE jobs SET body=? WHERE id=?", (encode(body.record()), job_id))

    def job(self, job_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise AgentError("not_found", "Unknown job")
        return {**dict(row), "body": json.loads(row["body"])}

    def jobs(self, pending=False, limit=100, offset=0):
        where = "WHERE status IN ('NEEDS_APPROVAL','NEEDS_INPUT')" if pending else ""
        with self.connect() as db:
            rows = db.execute(f"SELECT id FROM jobs {where} ORDER BY created DESC LIMIT ? OFFSET ?",
                              (limit, offset)).fetchall()
        return [self.job(row[0]) for row in rows]

    def due(self):
        with self.connect() as db:
            return [row[0] for row in db.execute("""
                SELECT id FROM jobs WHERE status IN ('READY','RUNNING','WAITING_EVENT')
                AND next_run<=? ORDER BY created LIMIT 100""", (time.time(),))]

    def job_update(self, job_id, status, step, plan, error=None, delay=0, attempts=0):
        with self.connect() as db:
            db.execute("""UPDATE jobs SET status=?, step=?, plan=?, error=?, next_run=?, attempts=?
                       WHERE id=?""", (status, step, plan, error, time.time() + delay, attempts, job_id))
            db.execute("INSERT INTO audit(subject, action, at) VALUES (?, ?, ?)",
                       (job_id, f"{status}:{step}", time.time()))

    def remember(self, scope, value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO memory VALUES (?, ?, ?)", (scope, encode(value), time.time()))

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

    def recall(self, scope):
        with self.connect() as db:
            result = db.execute("SELECT value FROM memory WHERE scope=?", (scope,)).fetchone()
        return json.loads(result[0]) if result else None
