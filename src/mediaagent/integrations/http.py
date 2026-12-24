"""HTTP client, service endpoints and credential references shared by the integration clients."""

import http.client
import http.cookiejar
import json
import os
import re
import stat
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, unquote_plus, urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener
from ..errors import AgentError
from ..i18n import msg
from ..paths.directories import open_directory


# Multiple requests in one detection (including login) share a monotonic deadline.
REQUEST_DEADLINE = ContextVar("request_deadline", default=None)


def remaining_timeout(deadline, timeout):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return min(timeout, max(0.01, remaining))


def read_before_deadline(response, limit, deadline, timeout):
    payload = bytearray()
    while not response.isclosed() and len(payload) <= limit:
        # urllib exposes the connected HTTP(S) socket through the response's buffered reader.
        response.fp.raw._sock.settimeout(remaining_timeout(deadline, timeout))
        chunk = response.read1(min(65536, limit + 1 - len(payload)))
        if not chunk:
            break
        payload.extend(chunk)
    remaining_timeout(deadline, timeout)
    return bytes(payload)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class HTTP:
    def __init__(self, url, timeout=30):
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or any(
                (parts.username, parts.password, parts.query, parts.fragment)):
            raise AgentError("configuration", msg("provider_url"))
        self.url, self.timeout = url.rstrip("/"), timeout
        self.response_limit = 16 * 1024 * 1024
        self.response_size = 0
        self.cookies = http.cookiejar.CookieJar()
        self.opener = build_opener(NoRedirect(), HTTPCookieProcessor(self.cookies))

    def request(self, path, query=None, data=None, headers=None, method=None):
        url = self.url + path + ("?" + urlencode(query) if query else "")
        headers = headers or {}
        # http.client encodes header values as Latin-1. Reject controls other than horizontal tab
        # (including folded lines) before urllib can send or quote a credential in an error.
        if any(not isinstance(value, str) or not re.fullmatch(r"[\t\x20-\x7e\xa0-\xff]*", value)
               for value in headers.values()):
            raise AgentError("configuration", msg("provider_header"), details={"reason": "invalid_header"})
        try:
            request = Request(url, data=data, headers=headers, method=method)
        except Exception:
            raise AgentError("configuration", msg("provider_request")) from None
        deadline = REQUEST_DEADLINE.get()
        try:
            timeout = self.timeout if deadline is None else remaining_timeout(deadline, self.timeout)
            with self.opener.open(request, timeout=timeout) as response:
                if deadline is None:
                    payload = response.read(self.response_limit + 1)
                else:
                    payload = read_before_deadline(response, self.response_limit, deadline, timeout)
        except HTTPError as exc:
            if exc.code == 402:  # an exhausted balance or quota needs an operator, not quick retries
                raise AgentError("remote_quota", msg("provider_quota")) from exc
            error = AgentError("remote_error", msg("provider_status", status=exc.code))
            error.http_status = exc.code
            if exc.code == 409 and exc.headers:
                error.session_id = exc.headers.get("X-Transmission-Session-Id")
            if path in {"/messages", "/chat/completions"} and exc.code in (400, 422):
                # Only a local classification crosses the transport boundary.
                try:
                    detail = exc.read(8192).lower()
                    if b"model_not_found" in detail or b"model" in detail and b"not found" in detail:
                        error.model_error = "model_not_found"
                    elif b"tool" in detail and any(word in detail for word in (
                            b"support", b"unknown", b"allow", b"unrecognized", b"unexpected",
                            b"not permitted", b"extra_forbidden")):
                        error.model_error = "no_tool_support"
                except (OSError, ValueError, http.client.HTTPException):
                    pass
            exc.close()
            raise error from None
        except (URLError, OSError) as exc:
            if deadline is not None and isinstance(getattr(exc, "reason", exc), TimeoutError):
                raise TimeoutError from exc
            error = AgentError("remote_unavailable", msg("provider_unavailable"))
            error.timed_out = isinstance(getattr(exc, "reason", exc), TimeoutError)
            raise error from None
        except (ValueError, TypeError, http.client.InvalidURL):
            raise AgentError("configuration", msg("provider_request")) from None
        except http.client.HTTPException:
            raise AgentError("remote_error", msg("provider_response")) from None
        self.response_size = len(payload)
        if self.response_size > self.response_limit:
            raise AgentError("remote_error", msg("provider_response_too_large"))
        return payload

    def json(self, path, *, body=None, headers=None, query=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Accept": "application/json", **(headers or {})}
        if data is not None:
            headers["Content-Type"] = "application/json"
        try:
            return json.loads(self.request(path, data=data, headers=headers, query=query))
        except ValueError as exc:
            raise AgentError("remote_error", msg("provider_json")) from exc


def contains_secret(value, secrets, *, reject_unresolved=True):
    """Keep echoed credentials, including URL-encoded forms, out of provider results."""
    if not secrets and not reject_unresolved:
        return False
    forms = {value}
    for _ in range(3):
        if any(secret and secret in form for secret in secrets for form in forms):
            return True
        changed = {decoded for form in forms for decoded in (unquote(form), unquote_plus(form)) if decoded != form}
        if not changed:
            return False
        forms = changed
    return reject_unresolved or any(secret and secret in form for secret in secrets for form in forms)


def secret_directory():
    return Path(os.environ.get("MEDIAAGENT_SECRET_DIR", "/run/secrets"))


def secret_path(filename):
    if not isinstance(filename, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", filename):
        raise AgentError("configuration", msg("provider_secret_reference"))
    return secret_directory() / filename


@contextmanager
def open_secret(filename):
    # References are single path components inside the configured private directory.
    path = Path(os.path.abspath(secret_path(filename)))
    with open_directory(path.parent) as directory:
        fd = directory if isinstance(directory, int) else None
        leaf = path.name if fd is not None else path
        before = os.stat(leaf, dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode) or getattr(before, "st_file_attributes", 0) & 0x400:
            raise OSError("Invalid private file")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(leaf, flags, dir_fd=fd), "rb") as handle:
            if not os.path.samestat(before, os.fstat(handle.fileno())):
                raise OSError("Private file changed")
            yield handle


def read_secret_file(filename):
    with open_secret(filename) as handle:
        value = handle.read(8193)
        if not 0 < len(value) <= 8192:
            raise ValueError("Invalid private file length")
        return value.decode("utf-8").rstrip("\r\n"), os.fstat(handle.fileno())


def secret_reference(settings, name):
    filename = settings.get(f"{name}_file")
    return (filename, None) if filename else (None, settings.get(f"{name}_env"))


def secret(settings, name):
    filename, variable = secret_reference(settings, name)
    if filename:
        try:
            return read_secret_file(filename)[0]
        except (OSError, ValueError):
            raise AgentError("configuration", msg("provider_private_input", field=name)) from None
    if not variable or not os.environ.get(variable):
        raise AgentError("configuration", msg("provider_variable", field=name))
    return os.environ[variable]


def endpoint(settings, default=None):
    url = secret(settings, "url") if "url_env" in settings else settings.get("url", default)
    if not url:
        raise AgentError("configuration", msg("provider_endpoint"))
    return url
