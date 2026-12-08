"""qBittorrent Web API client."""

import re
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from ...errors import AgentError
from ...domain import MEDIA, VIDEO
from ...paths.pathspace import PathSpace
from ..http import HTTP, endpoint, secret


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
        if settings.get("username_env") or settings.get("username_file"):
            payload = urlencode({key: secret(settings, key) for key in ("username", "password")})
            response = self.http.request("/api/v2/auth/login", data=payload.encode(), headers=self.headers)
            if not response.strip():
                # Some API versions return an empty login response. Verify the authenticated session.
                try:
                    response = self.http.request("/api/v2/app/webapiVersion", headers=self.headers)
                except AgentError as exc:
                    raise AgentError("authentication", f"qBittorrent login failed: {name}") from exc
                if re.fullmatch(rb"\d+(?:\.\d+)+", response.strip()):
                    return
            if response.strip() != b"Ok.":
                raise AgentError("authentication", f"qBittorrent login failed: {name}")

    def api_version(self):
        """The Web API version as read with this client's session, which confirms API access."""
        response = self.http.request("/api/v2/app/webapiVersion", headers=self.headers)
        return response.strip().decode("ascii", "replace")

    def map(self, save_path, filename):
        return self.path_space.download_ref(f"qbit.{self.name}", save_path, filename, self.roots, self.mappings)

    def torrent(self, torrent_hash):
        values = self.http.json("/api/v2/torrents/info", headers=self.headers,
                                query={"hashes": torrent_hash})
        return next((value for value in values if value.get("hash") == torrent_hash), None)

    def add_magnet(self, magnet, save_path):
        values = {"urls": magnet, "savepath": save_path}
        if self.category:
            values["category"] = self.category
        payload = self.http.request("/api/v2/torrents/add", data=urlencode(values).encode(),
                                    headers=self.headers)
        if payload.strip() != b"Ok.":
            raise AgentError("download_failed", "qBittorrent did not accept the authorized download")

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
        for torrent in torrents:
            if torrent.get("progress", 0) < 1 or torrent.get("amount_left", 1) != 0:
                continue
            if torrent.get("state") in {"error", "missingFiles", "moving", "checkingUP", "checkingResumeData"}:
                continue
            torrent_hash = torrent["hash"]
            files = self.files(torrent_hash)
            entries = []
            for index, file in enumerate(files):
                if (file["priority"] == 0 or file["progress"] < 1
                        or Path(file["name"]).suffix.lower() not in MEDIA):
                    continue
                root, path = self.map(torrent["save_path"], file["name"])
                entries.append({"root": root, "path": path, "size": file["size"],
                                "index": file.get("index", index)})
            if any(Path(entry["path"]).suffix.lower() in VIDEO for entry in entries):
                entries.sort(key=lambda entry: entry["index"])
                yield {"instance": self.name, "hash": torrent_hash, "files": entries,
                       "added_on": torrent.get("added_on"), "name": torrent["name"],
                       "category": torrent.get("category", ""),
                       "tags": sorted(tag.strip() for tag in torrent.get("tags", "").split(",") if tag.strip())}
