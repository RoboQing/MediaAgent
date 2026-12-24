"""qBittorrent Web API client."""

import re
from urllib.parse import urlencode, urlsplit

from ...errors import AgentError
from ...i18n import msg
from ...paths.pathspace import PathSpace
from ..http import HTTP, endpoint, secret
from . import Downloads, LOGIN_STOP


class QBittorrent(Downloads):
    def __init__(self, name, settings, roots, path_space=None):
        self.name, self.roots = name, roots
        self.path_space = path_space or PathSpace()
        self.http = HTTP(endpoint(settings))
        self.mappings = settings.get("mappings", [])
        self.category = settings.get("category")
        origin = urlsplit(self.http.url)
        self.headers = {"Referer": f"{origin.scheme}://{origin.netloc}/",
                        "Origin": f"{origin.scheme}://{origin.netloc}"}
        self._password = None
        if settings.get("username_env") or settings.get("username_file"):
            self._password = secret(settings, "password")
            payload = urlencode({"username": secret(settings, "username"), "password": self._password})
            stop = LOGIN_STOP.get()
            if stop is not None and stop.is_set():
                raise InterruptedError
            response = self.http.request("/api/v2/auth/login", data=payload.encode(), headers=self.headers)
            if not response.strip():
                # Some API versions return an empty login response. Verify the authenticated session.
                if stop is not None and stop.is_set():
                    raise InterruptedError
                try:
                    response = self.http.request("/api/v2/app/webapiVersion", headers=self.headers)
                except AgentError as exc:
                    raise AgentError("authentication", msg("provider_qbit_login", instance=name)) from exc
                if re.fullmatch(rb"\d+(?:\.\d+)+", response.strip()):
                    return
            if response.strip() != b"Ok.":
                raise AgentError("authentication", msg("provider_qbit_login", instance=name))

    def session_secrets(self):
        return [self._password, *(cookie.value for cookie in getattr(self.http, "cookies", ()))]

    def api_version(self):
        """The Web API version as read with this client's session, which confirms API access."""
        response = self.http.request("/api/v2/app/webapiVersion", headers=self.headers)
        return response.strip().decode("ascii", "replace")

    def torrent(self, torrent_hash):
        values = self.http.json("/api/v2/torrents/info", headers=self.headers,
                                query={"hashes": torrent_hash})
        if not isinstance(values, list):
            raise AgentError("invalid_download_data", msg("invalid_torrents"))
        return next((value for value in values if isinstance(value, dict) and value.get("hash") == torrent_hash), None)

    def add_magnet(self, magnet, save_path):
        values = {"urls": magnet, "savepath": save_path, "autoTMM": "false"}
        if self.category:
            values["category"] = self.category
        payload = self.http.request("/api/v2/torrents/add", data=urlencode(values).encode(),
                                    headers=self.headers)
        if payload.strip() != b"Ok.":
            raise AgentError("download_failed", msg("provider_qbit_download"))

    def default_save_path(self):
        preferences = self.http.json("/api/v2/app/preferences", headers=self.headers)
        # Only an absent preference can mean there is no default location to check.
        if not isinstance(preferences, dict) or ("save_path" in preferences and not isinstance(preferences["save_path"], str)):
            raise AgentError("invalid_download_data", msg("provider_qbit_location"))
        return preferences.get("save_path")

    def torrents(self, **query):
        if self.category:
            query["category"] = self.category
        return self.http.json("/api/v2/torrents/info", headers=self.headers, query=query)

    def files(self, torrent_hash):
        return self.http.json("/api/v2/torrents/files", headers=self.headers, query={"hash": torrent_hash})
