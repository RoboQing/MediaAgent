"""Download snapshots and selected-file checks shared by downloader integrations."""

import re
from contextvars import ContextVar
from pathlib import Path

from ...errors import AgentError
from ...i18n import msg
from ...domain import MEDIA, VIDEO
from ...paths.topology import absolute
from ..http import contains_secret


# Login can issue a second request before the caller gets the adapter back.
LOGIN_STOP = ContextVar("qbit_login_stop", default=None)


def session_secrets(adapter):
    return tuple(adapter.session_secrets()) if hasattr(adapter, "session_secrets") else ()


def torrent_digest(value, secrets):
    if isinstance(value, str) and re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", value):
        if not contains_secret(value, secrets, reject_unresolved=False):
            return value
    return None


def download_files(adapter, torrent, previous):
    """Reject a reflected credential before using names for display, policy or storage."""
    # Either response can rotate the cookie. Include all sessions used by the two reads.
    before = session_secrets(adapter)
    files = adapter.files(torrent["hash"])
    if not isinstance(files, list):
        raise AgentError("invalid_download_data", msg("app_torrent_files"))
    secrets = (*previous, *before, *session_secrets(adapter))
    for key in ("name", "tags", "category", "save_path"):
        value = torrent.get(key)
        if isinstance(value, str) and contains_secret(value, secrets, reject_unresolved=False):
            raise AgentError("invalid_download_data", msg("invalid_torrents"))
    for entry in files:
        name = entry.get("name") if isinstance(entry, dict) else None
        if isinstance(name, str) and contains_secret(name, secrets, reject_unresolved=False):
            raise AgentError("invalid_download_data", msg("provider_torrent_name"))
    return files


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


DOWNLOADING = {"downloading", "forcedDL", "queuedDL", "stalledDL", "metaDL", "forcedMetaDL"}
FINISHED = {"uploading", "forcedUP", "queuedUP", "stalledUP", "pausedUP", "stoppedUP"}


def inventory_state(torrent):
    state, progress = torrent.get("state"), torrent.get("progress")
    left = torrent.get("amount_left", 0)
    added = torrent.get("added_on", 0)
    if (not isinstance(state, str) or type(progress) not in (float, int) or not 0 <= progress <= 1
            or type(left) is not int or left < 0 or type(added) is not int or added < 0):
        return "unknown"
    if state in DOWNLOADING and progress < 1:
        return "active"
    if state in FINISHED and ready(torrent):
        return "finished"
    if state in {"pausedDL", "stoppedDL"} and progress < 1:
        return "unused"
    return "unknown"


def download_features(settings):
    enabled = settings.get("type", "qbittorrent") == "qbittorrent"
    return {"submit": enabled, "category": enabled, "tags": enabled, "added": enabled}


def completion_snapshot(instance, torrent, entries, client="qbittorrent"):
    result = {"instance": instance, "hash": torrent["hash"],
              "files": sorted(entries, key=lambda entry: entry["index"]),
              "added_on": torrent.get("added_on"), "name": torrent["name"]}
    if client == "qbittorrent":
        result.update(category=torrent.get("category", ""),
                      tags=sorted(tag.strip() for tag in torrent.get("tags", "").split(",") if tag.strip()))
    else:
        # Unsupported attributes must be absent so rules like category="" cannot match.
        result["client"] = client
    return result


class Downloads:
    client = "qbittorrent"

    def map(self, save_path, filename):
        return self.path_space.download_ref(f"qbit.{self.name}", save_path, filename, self.roots, self.mappings)

    def completed(self, torrent_hash=None):
        query = {"filter": "completed"}
        if torrent_hash:
            query["hashes"] = torrent_hash
        previous = session_secrets(self)
        torrents = self.torrents(**query)
        secrets = (*previous, *session_secrets(self))
        if not isinstance(torrents, list):
            raise AgentError("invalid_download_data", msg("invalid_torrents"))
        for torrent in torrents:
            if (not isinstance(torrent, dict) or (torrent_hash and torrent.get("hash") != torrent_hash)
                    or self.category and torrent.get("category") != self.category):
                continue
            if not ready(torrent):
                continue
            digest = torrent_digest(torrent.get("hash"), secrets)
            try:
                if not digest:
                    raise AgentError("invalid_download_data", msg("app_torrent_hash"))
                event = self._completion_event(torrent, secrets)
            except (AgentError, OSError, ValueError, KeyError, TypeError) as exc:
                if torrent_hash:
                    raise
                yield {"hash": digest, "error": getattr(exc, "code", "invalid_download_data")}
                continue
            if event:
                yield event

    def _completion_event(self, torrent, secrets):
        added = torrent.get("added_on", 0)
        if (not isinstance(torrent.get("name"), str) or not isinstance(torrent.get("tags", ""), str)
                or not isinstance(torrent.get("category", ""), str) or type(added) is not int or added < 0):
            raise AgentError("invalid_download_data", msg("provider_torrent_tags"))
        files = download_files(self, torrent, secrets)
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
            return {**completion_snapshot(self.name, torrent, entries, self.client), "reported_paths": reported_paths}
