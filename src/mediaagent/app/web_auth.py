"""Web administrator authentication, shared by the HTTP interface and local password reset."""

import hashlib
import hmac
import logging
import secrets
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager

from ..config.file_service import CALL_AUDIENCE, CONFIRMATION_CHECK
from ..errors import AgentError
from ..i18n import msg
from ..store.web_store import WebStore


CONFIRM_SECONDS = 5 * 60
SESSION_SECONDS = 12 * 60 * 60
REMEMBER_SECONDS = 30 * 24 * 60 * 60
SCRYPT_N, SCRYPT_R, SCRYPT_P = 32768, 8, 3
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).digest()


def password_hash(password, salt, n, r, p):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024)


def new_credentials(password):
    if len(password) < 10:
        raise AgentError("invalid_arguments", msg("password_short"))
    salt = secrets.token_bytes(16)
    return salt, password_hash(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P), SCRYPT_N, SCRYPT_R, SCRYPT_P


def matches_password(password, account):
    # Use the same work factor even before first setup and for an unknown username.
    if account is None:
        password_hash(password, bytes(16), SCRYPT_N, SCRYPT_R, SCRYPT_P)
        return False
    actual = password_hash(password, account["salt"], account["n"], account["r"], account["p"])
    return hmac.compare_digest(actual, account["scrypt_hash"])


def reset_password(service, password):
    WebStore(service.store, service.settings_file.require_current_mount).replace_password(new_credentials(password))


class Attempts:
    def __init__(self):
        self.peers = OrderedDict()
        self.lock = threading.Lock()

    def begin(self, peer):
        with self.lock:
            now = time.monotonic()
            while self.peers and next(iter(self.peers.values()))[1] + 600 < now:
                self.peers.popitem(last=False)
            delay, last = self.peers.get(peer, (0, now))
            if now < last + delay or (peer not in self.peers and len(self.peers) >= 8192):
                raise AgentError("rate_limited", msg("login_attempts"))
            # Reserve the next attempt before hashing, including for simultaneous requests.
            self.peers[peer] = (min(60, max(1, delay * 2)), now)
            self.peers.move_to_end(peer)

    def clear(self, peer):
        with self.lock:
            self.peers.pop(peer, None)


class WebAuth:
    def __init__(self, service, *, setup_code_callback=None):
        self.service = service
        self.setup_code_callback = setup_code_callback
        self.store = WebStore(service.store, service.settings_file.require_current_mount)
        self.attempts = Attempts()
        self.setup_digest = None

    def startup(self):
        self.setup_digest = None
        if not self.store.admin_exists():
            letters = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
            code = f"{letters[:4]}-{letters[4:]}"
            self.setup_digest = digest(code)
            if self.setup_code_callback is None:
                logging.getLogger(__name__).warning("设置码 / WebUI setup code: %s", code)
            else:
                self.setup_code_callback(code)

    def setup(self, peer, username, password, setup_code):
        if self.store.admin_exists():
            raise AgentError("invalid_state", msg("admin_exists"))
        self.attempts.begin(peer)
        expected = self.setup_digest
        if expected is None or not hmac.compare_digest(digest(setup_code), expected):
            self.store.login_failure()
            raise AgentError("authentication", msg("setup_code_invalid"))
        if not username.strip() or len(username) > 128 or not username.isprintable():
            raise AgentError("invalid_arguments", msg("username_invalid"))
        credentials = new_credentials(password)
        token = secrets.token_urlsafe(32)
        now = time.time()
        self.store.create_admin(username, credentials, digest(token), now + SESSION_SECONDS, now, CONFIRM_SECONDS,
                                automation=self.service.config.data.get("automation"))
        self.setup_digest = None
        if self.setup_code_callback is not None:
            self.setup_code_callback(None)
        self.attempts.clear(peer)
        return token

    def login(self, peer, username, password, remember):
        self.attempts.begin(peer)
        account = self.store.account()
        verified = matches_password(password, account)
        if account is None or not hmac.compare_digest(username.encode(), account["username"].encode()) or not verified:
            self.store.login_failure()
            raise AgentError("authentication", msg("login_invalid"))
        token = secrets.token_urlsafe(32)
        now = time.time()
        seconds = REMEMBER_SECONDS if remember else SESSION_SECONDS
        self.store.login(account["scrypt_hash"], digest(token), now + seconds, now)
        self.attempts.clear(peer)
        return token

    @contextmanager
    def request_session(self, token):
        audience = CALL_AUDIENCE.set("web")
        check = CONFIRMATION_CHECK.set(lambda db: self.confirmed_until(token, db))
        try:
            yield
        finally:
            CONFIRMATION_CHECK.reset(check)
            CALL_AUDIENCE.reset(audience)

    def confirmed_until(self, token, db=None):
        return self.store.confirmed_until(digest(token), time.time(), db) if token else None

    def check_current_password(self, peer, password):
        self.attempts.begin(peer)
        account = self.store.account()
        if not matches_password(password, account) or account is None:
            self.store.confirmation_failure()
            raise AgentError("invalid_password", msg("password_incorrect"))
        return account

    def confirm(self, peer, token, password):
        account = self.check_current_password(peer, password)
        until = self.store.confirm(digest(token), account["scrypt_hash"], time.time(), CONFIRM_SECONDS)
        self.attempts.clear(peer)
        return until

    def identity(self, token):
        return self.store.username(digest(token), time.time()) if token else None

    def logout(self, token):
        self.store.logout(digest(token))

    def change_password(self, peer, current, new):
        account = self.check_current_password(peer, current)
        self.store.replace_password(new_credentials(new), expected_hash=account["scrypt_hash"])
        self.attempts.clear(peer)
