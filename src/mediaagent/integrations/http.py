"""HTTP client, service endpoints and credential references shared by the integration clients."""

import http.cookiejar
import json
import os
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener
from ..errors import AgentError



class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class HTTP:
    def __init__(self, url, timeout=30):
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or any(
                (parts.username, parts.password, parts.query, parts.fragment)):
            raise AgentError("configuration", "Invalid service URL")
        self.url, self.timeout = url.rstrip("/"), timeout
        self.opener = build_opener(NoRedirect(), HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, path, query=None, data=None, headers=None, method=None):
        url = self.url + path + ("?" + urlencode(query) if query else "")
        request = Request(url, data=data, headers=headers or {}, method=method)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                payload = response.read(16 * 1024 * 1024 + 1)
        except HTTPError as exc:
            if exc.code == 402:  # an exhausted balance or quota needs an operator, not quick retries
                raise AgentError("remote_quota", "Service returned HTTP 402: balance or quota exhausted") from exc
            raise AgentError("remote_error", f"Service returned HTTP {exc.code}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise AgentError("remote_unavailable", "Service did not respond") from exc
        if len(payload) > 16 * 1024 * 1024:
            raise AgentError("remote_error", "Service response exceeded size limit")
        return payload

    def json(self, path, *, body=None, headers=None, query=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Accept": "application/json", **(headers or {})}
        if data is not None:
            headers["Content-Type"] = "application/json"
        try:
            return json.loads(self.request(path, data=data, headers=headers, query=query))
        except ValueError as exc:
            raise AgentError("remote_error", "Service returned invalid JSON") from exc


def secret(settings, name):
    if filename := settings.get(f"{name}_file"):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", filename):
            raise AgentError("configuration", "Invalid secret reference")
        location = Path(os.environ.get("MEDIAAGENT_SECRET_DIR", "/run/secrets")) / filename
        try:
            with location.open("rb") as handle:
                value = handle.read(8193)
            if not 0 < len(value) <= 8192:
                raise ValueError
            return value.decode("utf-8").rstrip("\r\n")
        except (OSError, ValueError) as exc:
            raise AgentError("configuration", f"Private input required for {name}") from exc
    variable = settings.get(f"{name}_env")
    if not variable or not os.environ.get(variable):
        raise AgentError("configuration", f"Missing environment variable for {name}")
    return os.environ[variable]


def endpoint(settings, default=None):
    url = secret(settings, "url") if "url_env" in settings else settings.get("url", default)
    if not url:
        raise AgentError("configuration", "Set url or url_env for the service")
    return url
