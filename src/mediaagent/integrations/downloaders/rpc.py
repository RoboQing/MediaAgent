"""Read-only clients for Transmission RPC and Deluge Web's connected daemon."""

import base64
import re

from ...errors import AgentError
from ...i18n import msg
from ..http import HTTP, contains_secret, endpoint, secret
from . import Downloads, LOGIN_STOP, ready


def require(condition):
    if not condition:
        raise AgentError("invalid_download_data", msg("provider_rpc_invalid"))


def number(value):
    require(type(value) is int and 0 <= value < 2**63)
    return value


def check_stop():
    stop = LOGIN_STOP.get()
    if stop is not None and stop.is_set():
        raise InterruptedError


class RPCDownloads(Downloads):
    category = None

    def __init__(self, name, settings, roots, path_space):
        self.name, self.roots, self.path_space = name, roots, path_space
        self.http = HTTP(endpoint(settings))
        self.mappings = settings.get("mappings", [])
        self.credentials = []
        self.listed = {}

    def session_secrets(self):
        return [*self.credentials, *(cookie.value for cookie in self.http.cookies)]

    def _text(self, value):
        require(isinstance(value, str) and 0 < len(value) <= 4096 and not contains_secret(value, self.session_secrets()))
        return value

    def torrents(self, **query):
        state = query.get("filter", "all")
        if state not in {"all", "completed", "downloading", "seeding", "paused", "stopped"}:
            raise AgentError("invalid_arguments", msg("provider_rpc_filter"))
        rows = []
        self.listed.clear()
        for row in self._list(query.get("hashes")):
            require(row["hash"] not in self.listed)
            self.listed[row["hash"]] = row
            if (state == "all" or state == "completed" and ready(row)
                    or state == "downloading" and row["state"] == "downloading"
                    or state == "seeding" and row["state"] == "uploading"
                    or state in {"paused", "stopped"} and row["state"] in {"pausedDL", "pausedUP"}):
                rows.append(row)
        if sort := query.get("sort"):
            rows.sort(key=lambda r: r[sort], reverse=query.get("reverse") == "true")
        start = query.get("offset", 0)
        return rows[start:start + query.get("limit", len(rows))]

    def torrent(self, torrent_hash):
        return next((t for t in self.torrents(hashes=torrent_hash) if t["hash"] == torrent_hash), None)

    def add_magnet(self, magnet, save_path):
        raise AgentError("download_denied", msg("provider_rpc_submission"))

    def _summary(self, key, name, path, size, left, progress, added, done, state):
        require(isinstance(key, str) and re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", key))
        require(type(progress) in (int, float) and 0 <= progress <= 1)
        if progress == 1 and state in {"downloading", "queuedDL"}:
            state = "error"
        return {"hash": key.lower(), "name": self._text(name), "save_path": self._text(path),
                "size": number(size), "amount_left": number(left), "progress": progress, "added_on": number(added),
                "completion_on": number(done), "state": state}

    def _checked_files(self, digest, current, files):
        # The task can disappear, move or restart between listing downloads and fetching files.
        previous = self.listed.get(digest)
        changed = previous and (any(previous[k] != current[k] for k in ("added_on", "save_path", "size"))
                                or ready(previous) != ready(current))
        if current["hash"] != digest or changed:
            raise AgentError("download_changed", msg("app_download_changed"))
        if ready(current):
            require(all(row["progress"] == 1 for row in files if row["priority"] and row["size"]))
        return files


class Transmission(RPCDownloads):
    client = "transmission"
    fields = ["hashString", "name", "downloadDir", "sizeWhenDone", "leftUntilDone", "percentDone",
              "addedDate", "doneDate", "status", "error", "metadataPercentComplete"]

    def __init__(self, name, settings, roots, path_space):
        super().__init__(name, settings, roots, path_space)
        self.path = "" if self.http.url.endswith("/rpc") else "/transmission/rpc"
        if self.http.url.endswith("/transmission"):
            self.path = "/rpc"
        self.headers = {}
        if any(settings.get(key) for key in ("username_env", "username_file", "password_env", "password_file")):
            user, password = secret(settings, "username"), secret(settings, "password")
            login = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
            self.headers["Authorization"] = "Basic " + login
            self.credentials = [password, login]

    def _rpc(self, method, **arguments):
        # Transmission 3 and 4 share this protocol. Retry only the session challenge, once.
        body = {"method": method, "arguments": arguments}
        check_stop()
        try:
            reply = self.http.json(self.path, body=body, headers=self.headers)
        except AgentError as exc:
            session = getattr(exc, "session_id", None)
            if not isinstance(session, str) or not re.fullmatch(r"[!-~]{1,1024}", session):
                raise
            self.headers["X-Transmission-Session-Id"] = session
            self.credentials.append(session)
            check_stop()
            reply = self.http.json(self.path, body=body, headers=self.headers)
        require(isinstance(reply, dict) and reply.get("result") == "success" and isinstance(reply.get("arguments"), dict))
        return reply["arguments"]

    def api_version(self):
        version = number(self._rpc("session-get").get("rpc-version"))
        require(version > 0)
        return f"{version}.0"

    def default_save_path(self):
        return self._text(self._rpc("session-get").get("download-dir"))

    def _torrent(self, t):
        require(isinstance(t, dict) and type(t.get("status")) is int)
        state = {0: "pausedUP" if t.get("percentDone") == 1 else "pausedDL", 3: "queuedDL",
                 4: "downloading", 5: "queuedUP", 6: "uploading"}.get(t["status"], "checkingUP")
        metadata = t.get("metadataPercentComplete")
        if number(t.get("error")) or type(metadata) not in (float, int) or metadata != 1:
            state = "error"
        return self._summary(t.get("hashString"), t.get("name"), t.get("downloadDir"), t.get("sizeWhenDone"),
                             t.get("leftUntilDone"), t.get("percentDone"), t.get("addedDate"), t.get("doneDate"), state)

    def _list(self, digest=None):
        rows = self._rpc("torrent-get", fields=self.fields, **({"ids": [digest]} if digest else {})).get("torrents")
        require(isinstance(rows, list))
        return map(self._torrent, rows)

    def files(self, torrent_hash):
        fields = self.fields + ["files", "fileStats", "totalSize"]
        rows = self._rpc("torrent-get", fields=fields, ids=[torrent_hash]).get("torrents")
        require(isinstance(rows, list) and len(rows) == 1)
        t = rows[0]
        current = self._torrent(t)
        files, stats = t.get("files"), t.get("fileStats")
        require(isinstance(files, list) and isinstance(stats, list) and files and len(files) == len(stats))
        result = []
        for index, (entry, stat) in enumerate(zip(files, stats)):
            require(isinstance(entry, dict) and isinstance(stat, dict))
            size, done = number(entry.get("length")), number(entry.get("bytesCompleted"))
            wanted = stat.get("wanted")
            require(type(wanted) in (int, bool) and wanted in (0, 1) and done <= size
                    and number(stat.get("bytesCompleted", done)) == done)
            if wanted and ready(current):
                require(done == size)
            result.append({"index": index, "name": self._text(entry.get("name")), "size": size,
                           "priority": int(wanted), "progress": done / size if size else 1})
        require(sum(r["size"] for r in result) == number(t.get("totalSize")))
        return self._checked_files(torrent_hash, current, result)


class Deluge(RPCDownloads):
    client = "deluge"
    fields = ["name", "save_path", "total_wanted", "total_remaining", "progress", "time_added",
              "completed_time", "state", "is_finished"]

    def __init__(self, name, settings, roots, path_space):
        super().__init__(name, settings, roots, path_space)
        self.path = "" if self.http.url.endswith("/json") else "/json"
        self.credentials = [secret(settings, "password")]
        self.sequence = 0
        self._login()

    def _login(self):
        if self._rpc("auth.login", self.credentials[0]) is not True:
            raise AgentError("authentication", msg("provider_rpc_password"))
        if self._rpc("web.connected") is not True:
            raise AgentError("remote_unavailable", msg("provider_rpc_daemon"))

    def _rpc(self, method, *params, retry=True):
        self.sequence += 1
        check_stop()
        reply = self.http.json(self.path, body={"method": method, "params": params, "id": self.sequence})
        require(isinstance(reply, dict) and type(reply.get("id")) is int and reply["id"] == self.sequence and "result" in reply)
        error = reply.get("error")
        if error is not None:
            if (retry and method not in {"auth.login", "web.connected"}
                    and isinstance(error, dict) and error.get("code") == 1):
                self._login()
                return self._rpc(method, *params, retry=False)
            raise AgentError("remote_error", msg("provider_rpc_read"))
        return reply["result"]

    def api_version(self):
        version = self._rpc("daemon.get_version")
        require(isinstance(version, str) and (match := re.fullmatch(r"(\d+(?:\.\d+)+)(?:[-+.][\w.+-]+)?", version)))
        return match.group(1)

    def default_save_path(self):
        return self._text(self._rpc("core.get_config_value", "download_location"))

    def _torrent(self, key, t):
        require(isinstance(t, dict) and type(t.get("progress")) in (int, float) and 0 <= t["progress"] <= 100
                and isinstance(t.get("state"), str) and type(t.get("is_finished")) is bool)
        finished = t["is_finished"]
        state = {"Paused": "pausedUP" if finished else "pausedDL", "Seeding": "uploading",
                 "Downloading": "downloading", "Queued": "queuedUP" if finished else "queuedDL"}.get(t["state"], "error")
        if not finished and t["progress"] == 100:
            state = "error"
        return self._summary(key, t.get("name"), t.get("save_path"), t.get("total_wanted"), t.get("total_remaining"),
                             t["progress"] / 100, t.get("time_added"), t.get("completed_time"), state)

    def _list(self, digest=None):
        rows = self._rpc("core.get_torrents_status", {"id": [digest]} if digest else {}, self.fields)
        require(isinstance(rows, dict))
        return (self._torrent(key, t) for key, t in rows.items())

    def files(self, torrent_hash):
        fields = self.fields + ["hash", "files", "num_files", "file_priorities", "file_progress"]
        t = self._rpc("core.get_torrent_status", torrent_hash, fields)
        require(isinstance(t, dict))
        current = self._torrent(t.get("hash"), t)
        files, priorities, progress = t.get("files"), t.get("file_priorities"), t.get("file_progress")
        require(all(isinstance(a, list) for a in (files, priorities, progress)) and files
                and len(files) == len(priorities) == len(progress) == number(t.get("num_files")))
        result = []
        for index, entry in enumerate(files):
            require(isinstance(entry, dict) and number(entry.get("index")) == index)
            require(type(progress[index]) in (float, int) and 0 <= progress[index] <= 1)
            require(number(priorities[index]) <= 7)
            result.append({"index": index, "name": self._text(entry.get("path")), "size": number(entry.get("size")),
                           "priority": priorities[index], "progress": progress[index]})
        return self._checked_files(torrent_hash, current, result)
