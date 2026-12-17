"""Transactional account, session and audit writes for the single WebUI administrator."""

from contextlib import contextmanager

from ..errors import AgentError
from .store import AUDIT_INTERFACE


GUIDE_STATE = "web:setup_guide"


def defer_fresh_sync(db, automation, now):
    if not automation and not db.execute("SELECT 1 FROM jobs LIMIT 1").fetchone() and not db.execute(
            "SELECT 1 FROM memory WHERE scope=?", (GUIDE_STATE,)).fetchone():
        db.execute("INSERT OR IGNORE INTO memory VALUES ('download-sync:fresh-setup', 'true', ?)", (now,))


class WebStore:
    def __init__(self, store, check_mount):
        self.store = store
        self.check_mount = check_mount

    @contextmanager
    def write(self):
        self.check_mount()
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

    def confirmed_until(self, digest, now, db=None):
        if db is None:
            with self.store.connect() as connection:
                return self.confirmed_until(digest, now, connection)
        row = db.execute("""SELECT confirmed_until FROM web_sessions
                            WHERE digest=? AND expires>? AND confirmed_until>?""", (digest, now, now)).fetchone()
        return row[0] if row else None

    def confirm(self, digest, expected_hash, now, seconds):
        with self.write() as db:
            updated = db.execute("""UPDATE web_sessions SET confirmed_until=MIN(expires, ?)
                                    WHERE digest=? AND expires>? AND EXISTS
                                    (SELECT 1 FROM web_admin WHERE scrypt_hash=?)""",
                                 (now + seconds, digest, now, expected_hash)).rowcount
            if not updated:
                raise AgentError("authentication", "Sign in to continue")
            self.store._audit(db, "web_admin", "password_confirmed")
            return db.execute("SELECT confirmed_until FROM web_sessions WHERE digest=?", (digest,)).fetchone()[0]

    def confirmation_failure(self):
        with self.write() as db:
            self.store._audit(db, "web_admin", "confirmation_failure")

    def login_failure(self):
        with self.write() as db:
            self.store._audit(db, "web_admin", "login_failure")

    def _save_session(self, db, digest, expires, now, confirmed_until=None):
        db.execute("DELETE FROM web_sessions WHERE expires<=?", (now,))
        db.execute("INSERT INTO web_sessions (digest, expires, confirmed_until) VALUES (?, ?, ?)",
                   (digest, expires, confirmed_until))
        self.store._audit(db, "web_admin", "login_success")

    def create_admin(self, username, credentials, digest, expires, now, confirmation_seconds, *, automation):
        with self.write() as db:
            created = db.execute("""INSERT INTO web_admin (id, username, salt, scrypt_hash, n, r, p)
                                    VALUES (1, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
                                 (username, *credentials)).rowcount
            if not created:
                raise AgentError("invalid_state", "An administrator already exists")
            defer_fresh_sync(db, automation, now)
            self.store._audit(db, "web_admin", "admin_created")
            self._save_session(db, digest, expires, now, min(expires, now + confirmation_seconds))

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
