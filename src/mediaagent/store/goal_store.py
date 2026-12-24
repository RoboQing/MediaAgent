import json
import time
import uuid

from ..domain import JobStep, TaskPolicy
from ..errors import AgentError
from ..i18n import msg
from .store import check_goal_session, encode


class GoalStore:
    def __init__(self, store):
        self.store = store

    def create(self, objective, backend, policy: TaskPolicy, files, identifier=None):
        identifier = identifier or uuid.uuid4().hex
        with self.store.connect() as db:
            db.execute("INSERT OR IGNORE INTO goals (id, objective, backend, policy, files, phase, created) "
                       "VALUES (?, ?, ?, ?, ?, 'QUEUED', ?)",
                       (identifier, objective, backend, encode(policy.stored_record()), encode(files), time.time()))
        return identifier

    def get(self, identifier):
        with self.store.connect() as db:
            row = db.execute("SELECT id, objective, backend, policy, files, phase, created, detail "
                             "FROM goals WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise AgentError("not_found", msg("fs_unknown_goal"))
        return {**dict(row), "policy": json.loads(row["policy"]), "files": json.loads(row["files"])}

    def page(self, limit, offset):
        """Goal identifiers, newest first."""
        with self.store.connect() as db:
            rows = db.execute("SELECT id FROM goals ORDER BY created DESC, rowid DESC LIMIT ? OFFSET ?",
                              (limit, offset)).fetchall()
        return [row[0] for row in rows]

    def queued(self):
        with self.store.connect() as db:
            row = db.execute("SELECT id FROM goals WHERE phase='QUEUED' "
                             "OR (phase='RUNNING' AND expires<=?) ORDER BY created LIMIT 1",
                             (time.time(),)).fetchone()
        return row[0] if row else None

    def claim(self, identifier, digest, expiry):
        with self.store.connect() as db:
            return db.execute("UPDATE goals SET phase='RUNNING', token_digest=?, expires=?, detail=NULL "
                              "WHERE id=? AND (phase='QUEUED' OR (phase='RUNNING' AND expires<=?))",
                              (digest, expiry, identifier, time.time())).rowcount == 1

    def active(self, digest):
        with self.store.connect() as db:
            row = db.execute("SELECT id FROM goals WHERE phase='RUNNING' AND expires>? AND token_digest=?",
                             (time.time(), digest)).fetchone()
        return row[0] if row else None

    def finish(self, identifier, digest, success, detail):
        with self.store.connect() as db:
            db.execute("UPDATE goals SET phase=?, detail=?, token_digest=NULL, expires=NULL "
                       "WHERE id=? AND token_digest=?",
                       ("DISPATCHED" if success else "FAILED", detail, identifier, digest))

    def proposals(self, goal):
        with self.store.connect() as db:
            rows = db.execute("SELECT * FROM goal_proposals WHERE goal=? ORDER BY rowid", (goal,)).fetchall()
        return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]

    @staticmethod
    def proposal_id(goal, identity):
        return uuid.uuid5(uuid.UUID(goal), identity).hex

    def queue_organization(self, goal, identity, refs, task):
        key = self.proposal_id(goal, identity)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            check_goal_session(db, goal)
            row = db.execute("""SELECT p.id AS proposal, p.job, j.status FROM goal_proposals p
                                JOIN jobs j ON j.id=p.job WHERE p.id=?""", (key,)).fetchone()
            if row:
                return dict(row)
            job = self.store.enqueue_id(db, "organize_and_scrape", task, f"goal:{goal}:organize:{identity}")
            self._add(db, key, goal, "organization", {"files": refs}, job)
            return {"proposal": key, "job": job, "status": db.execute(
                "SELECT status FROM jobs WHERE id=?", (job,)).fetchone()[0]}

    def submit_download(self, proposal, task, event_key):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            check_goal_session(db, proposal["goal"])
            job = self.store.enqueue_id(db, "organize_and_scrape", task, event_key, JobStep.DOWNLOAD)
            db.execute("""UPDATE goal_proposals SET state='SUBMITTED', job=?, payload=json_remove(payload, '$.reason')
                          WHERE id=?""", (job, proposal["id"]))
        return self.store.job(job)

    def add(self, goal, identity, kind, payload, job=None):
        key = self.proposal_id(goal, identity)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._add(db, key, goal, kind, payload, job)
        return key

    @staticmethod
    def _add(db, key, goal, kind, payload, job):
        check_goal_session(db, goal)
        db.execute("INSERT OR IGNORE INTO goal_proposals (id, goal, kind, payload, state, job) "
                   "VALUES (?, ?, ?, ?, ?, ?)",
                   (key, goal, kind, encode(payload), "SUBMITTED" if job else "NEEDS_APPROVAL", job))

    def update_proposal(self, identifier, state, job=None, *, reason=None):
        with self.store.connect() as db:
            db.execute("""UPDATE goal_proposals SET state=?, job=?, payload=json_patch(payload, ?) WHERE id=?""",
                       (state, job, encode({"reason": reason}), identifier))
