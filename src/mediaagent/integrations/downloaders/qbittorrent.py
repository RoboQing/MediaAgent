"""qBittorrent Web API client."""

import re
from contextvars import ContextVar
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from ...errors import AgentError
from ...i18n import msg
from ...domain import MEDIA, VIDEO
from ...paths.pathspace import PathSpace
from ...paths.topology import absolute
from ..http import HTTP, endpoint, secret


# Login can issue a second request before the caller gets the adapter back.
LOGIN_STOP = ContextVar("qbit_login_stop", default=None)


def ready(torrent):
    progress = torrent.get("progress")
    return (type(progress) in (int, float) and progress == 1
            and type(torrent.get("amount_left")) is int and torrent["amount_left"] == 0
            and torrent.get("state") not in ("error", "missingFiles", "moving", "checkingUP", "checkingResumeData"))


def selected_media(entry):
    if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or len(entry["name"]) > 4096:
        raise AgentError("invalid_download_data", msg("provider_torrent_name"))
    if Path(entry["name"]).suffix.lower() not in MEDIA:
        return False
    priority, progress = entry.get("priority"), entry.get("progress")
    if type(priority) is not int or priority < 0 or type(progress) not in (int, float) or not 0 <= progress <= 1:
        raise AgentError("invalid_download_data", msg("provider_torrent_selection"))
    if priority == 0 or progress < 1:
        return False
    index = entry.get("index", 0)
    if any(type(n) is not int or not 0 <= n < 2**63 for n in (index, entry.get("size"))):
        raise AgentError("invalid_download_data", msg("provider_torrent_file"))
    return True


def reported_file_path(save, name):
    """The downloader's path for display, using its own path syntax after mapping succeeds."""
    return str(absolute(save).joinpath(name.replace("\\", "/")))


def completion_snapshot(instance, torrent, entries):
    return {"instance": instance, "hash": torrent["hash"],
            "files": sorted(entries, key=lambda entry: entry["index"]),
            "added_on": torrent.get("added_on"), "name": torrent["name"],
            "category": torrent.get("category", ""),
            "tags": sorted(tag.strip() for tag in torrent.get("tags", "").split(",") if tag.strip())}


class QBittorrent:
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

    def map(self, save_path, filename):
        return self.path_space.download_ref(f"qbit.{self.name}", save_path, filename, self.roots, self.mappings)

    def torrent(self, torrent_hash):
        values = self.http.json("/api/v2/torrents/info", headers=self.headers,
                                query={"hashes": torrent_hash})
        if not isinstance(values, list):
            raise AgentError("invalid_download_data", msg("invalid_torrents"))
        return next((value for value in values if isinstance(value, dict) and value.get("hash") == torrent_hash), None)

    def add_magnet(self, magnet, save_path):
        values = {"urls": magnet, "savepath": save_path}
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

    def completed(self, torrent_hash=None):
        query = {"filter": "completed"}
        if torrent_hash:
            query["hashes"] = torrent_hash
        torrents = self.torrents(**query)
        if not isinstance(torrents, list):
            raise AgentError("invalid_download_data", msg("invalid_torrents"))
        for torrent in torrents:
            if (not isinstance(torrent, dict) or (torrent_hash and torrent.get("hash") != torrent_hash)
                    or self.category and torrent.get("category") != self.category):
                continue
            if not ready(torrent):
                continue
            try:
                event = self._completion_event(torrent)
            except (AgentError, OSError, ValueError, KeyError, TypeError) as exc:
                if torrent_hash:
                    raise
                yield {"hash": torrent.get("hash"), "error": getattr(exc, "code", "invalid_download_data")}
                continue
            if event:
                yield event

    def _completion_event(self, torrent):
        if not isinstance(torrent.get("hash"), str) or not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", torrent["hash"]):
            raise AgentError("invalid_download_data", msg("app_torrent_hash"))
        if not isinstance(torrent.get("tags", ""), str) or not isinstance(torrent.get("name"), str):
            raise AgentError("invalid_download_data", msg("provider_torrent_tags"))
        files = self.files(torrent["hash"])
        if not isinstance(files, list):
            raise AgentError("invalid_download_data", msg("app_torrent_files"))
        entries = []
        reported_paths = {}
        for index, file in enumerate(files):
            if not selected_media(file):
                continue
            root, path = self.map(torrent["save_path"], file["name"])
            file_index = file.get("index", index)
            reported_paths[file_index] = reported_file_path(torrent["save_path"], file["name"])
            entries.append({"root": root, "path": path, "size": file["size"],
                            "index": file_index})
        if len({entry["index"] for entry in entries}) != len(entries):
            raise AgentError("invalid_download_data", msg("provider_torrent_duplicate_index"))
        if len({(entry["root"], entry["path"]) for entry in entries}) != len(entries):
            raise AgentError("invalid_download_data", msg("provider_torrent_duplicate_path"))
        if any(Path(entry["path"]).suffix.lower() in VIDEO for entry in entries):
            return {**completion_snapshot(self.name, torrent, entries), "reported_paths": reported_paths}
