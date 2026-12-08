"""Transactional account, session and audit writes for the single WebUI administrator."""

from contextlib import contextmanager

from ..errors import AgentError
from .store import AUDIT_INTERFACE


class WebStore:
    def __init__(self, store):
        self.store = store

    @contextmanager
    def write(self):
        context = AUDIT_INTERFACE.set("web")
        try:
            with self.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            AUDIT_INTERFACE.reset(context)

    def admin_exists(self):
        with self.store.connect() as db:
            return db.execute("SELECT 1 FROM web_admin").fetchone() is not None

    def account(self):
        with self.store.connect() as db:
            return db.execute("SELECT * FROM web_admin WHERE id=1").fetchone()

    def username(self, digest, now):
        with self.store.connect() as db:
            row = db.execute("""SELECT username FROM web_admin, web_sessions
                                WHERE digest=? AND expires>?""", (digest, now)).fetchone()
            return row["username"] if row else None

    def login_failure(self):
        with self.write() as db:
            self.store._audit(db, "web_admin", "login_failure")

    def _save_session(self, db, digest, expires, now):
        db.execute("DELETE FROM web_sessions WHERE expires<=?", (now,))
        db.execute("INSERT INTO web_sessions (digest, expires) VALUES (?, ?)", (digest, expires))
        self.store._audit(db, "web_admin", "login_success")

    def create_admin(self, username, credentials, digest, expires, now):
        with self.write() as db:
            created = db.execute("""INSERT INTO web_admin (id, username, salt, scrypt_hash, n, r, p)
                                    VALUES (1, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
                                 (username, *credentials)).rowcount
            if not created:
                raise AgentError("invalid_state", "An administrator already exists")
            self.store._audit(db, "web_admin", "admin_created")
            self._save_session(db, digest, expires, now)

    def login(self, expected_hash, digest, expires, now):
        with self.write() as db:
            # A reset can finish while another thread is still verifying the old password.
            if db.execute("SELECT 1 FROM web_admin WHERE scrypt_hash=?", (expected_hash,)).fetchone():
                self._save_session(db, digest, expires, now)
                return
            self.store._audit(db, "web_admin", "login_failure")
        raise AgentError("authentication", "Invalid username or password")

    def logout(self, digest):
        with self.write() as db:
            db.execute("DELETE FROM web_sessions WHERE digest=?", (digest,))

    def replace_password(self, credentials, expected_hash=None):
        with self.write() as db:
            changed = db.execute("""UPDATE web_admin SET salt=?, scrypt_hash=?, n=?, r=?, p=?
                                    WHERE id=1 AND (? IS NULL OR scrypt_hash=?)""",
                                 (*credentials, expected_hash, expected_hash)).rowcount
            if not changed:
                raise AgentError("invalid_state", "Administrator credentials changed or account is missing")
            db.execute("DELETE FROM web_sessions")
            action = "password_reset" if expected_hash is None else "password_changed"
            self.store._audit(db, "web_admin", action)
