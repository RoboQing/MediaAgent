"""Authorized resource search, download submission, download sync and source scans that queue jobs.

Relies on Service attributes: config, store, files and integrations, plus settings(), bounds() and qbit()
from ConfigurationService and _task_policy() from TaskService.
"""

from dataclasses import replace
import hashlib
import re
import shutil
import time
import stat
from collections import defaultdict
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from .explanations import explain, status_text
from .secrets import public_diagnostic_path
from .worker import collect_busy
from ..capabilities import OFFSET, PAGE_100, capability
from ..config import AgentError
from ..config.file_service import CALL_AUDIENCE
from ..config.settings import DOWNLOAD_DEFAULTS
from ..integrations.downloaders.qbittorrent import completion_snapshot, ready, reported_file_path, selected_media
from ..integrations.resources import resource_object
from ..paths.validation import source_relative
from ..library.files import fingerprint, media_files, readable_stat, reparse
from ..domain import VIDEO, DownloadRequest, JobStatus, JobStep, MediaRef, TaskPayload
from ..jobs.job_steps import Transition
from ..store.store import encode


# qBittorrent torrent list filters; "paused" became "stopped" in qBittorrent 5.
TORRENT_STATES = frozenset({"all", "downloading", "seeding", "completed", "paused", "stopped", "active", "inactive",
                            "stalled", "errored"})


def torrent_summary(raw):
    """Keep the listed fields of one untrusted torrent entry, or None when it has no valid hash."""
    if not isinstance(raw, dict) or not isinstance(raw.get("hash"), str) or not re.fullmatch(
            r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", raw["hash"]):
        return None

    def text(key):
        value = raw.get(key)
        return value[:1024] if isinstance(value, str) else ""

    def count(key):
        value = raw.get(key)
        return value if type(value) is int and value >= 0 else None

    completed = count("completion_on")
    return {"hash": raw["hash"].lower(), "name": text("name"), "category": text("category"),
            "tags": sorted({tag.strip() for tag in text("tags").split(",") if tag.strip()}),
            "size": count("size"), "completed_on": completed or None}


def completed_downloads(records):
    """Keep display paths out of stored snapshots and their deduplication keys."""
    for record in records:
        event = record.copy()
        reported_paths = event.pop("reported_paths", {})
        yield event, reported_paths


class DownloadService:
    """Download requests, event ingestion, and stable source snapshots."""

    @capability('read', audiences=('mcp',))
    def search_resources(self, query: str, limit: int = 25):
        self.bounds(limit, maximum=100)
        items = resource_object(self._resources().search(query, limit)).get("items")
        if not isinstance(items, list) or not all(isinstance(entry, dict) for entry in items):
            raise AgentError("remote_error", "Resource search requires a list of result objects")
        return [{key: entry[key] for key in ("id", "title", "size", "quality") if key in entry}
                for entry in items[:limit]]

    def _resources(self):
        return self.integrations.resources(self.settings("resource_source"))

    def _candidate(self, resource_id, policy):
        if not isinstance(resource_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", resource_id):
            raise AgentError("invalid_arguments", "Expected a resource identifier")
        candidate = resource_object(self._resources().item(resource_id))
        magnet = candidate.get("magnet", "")
        size, quality = candidate.get("size"), candidate.get("quality")
        if candidate.get("id") != resource_id or candidate.get("authorized") is not True:
            raise AgentError("download_denied", "Resource source has not authorized this candidate")
        if type(size) is not int or not 0 < size <= policy["max_bytes"] or quality not in policy["qualities"]:
            raise AgentError("download_denied", "Resource size or quality exceeded download policy")
        if not isinstance(magnet, str) or len(magnet) > 4096 or not magnet.startswith("magnet:?"):
            raise AgentError("download_denied", "Expected a magnet for the authorized resource")
        parameters = parse_qs(urlsplit(magnet).query)
        hashes = parameters.get("xt", [])
        if len(hashes) != 1 or not re.fullmatch(r"urn:btih:[a-fA-F0-9]{40}", hashes[0]):
            raise AgentError("download_denied", "Only a single hexadecimal BitTorrent v1 identifier is accepted")
        if set(parameters) - {"xt", "dn"}:
            raise AgentError("download_denied", "Configure authorized trackers on qBittorrent")
        return hashes[0][9:].lower(), size, magnet

    @capability('mutate')
    def submit_downloads(self, resource_id: str):
        return self._queue_download(resource_id, self._task_policy("manual"))

    def _queue_download(self, resource_id, task_policy):
        self.config.require("submit_downloads")
        policy = self.settings("download_policy")
        torrent_hash, size, _ = self._candidate(resource_id, policy)
        instance = policy["instance"]
        key = f"requested:{instance}:{torrent_hash}"
        request = DownloadRequest(resource_id, torrent_hash, size, instance, self.config.policy_version)
        return self.store.enqueue("organize_and_scrape", TaskPayload(request=request, policy=task_policy), key, step=JobStep.DOWNLOAD)

    def _reverified_download(self, request):
        if request.policy_version == self.config.policy_version:
            return request
        self.config.require("submit_downloads")
        policy = {**DOWNLOAD_DEFAULTS, **self.settings("download_policy")}
        if policy["instance"] != request.instance:
            raise AgentError("download_changed", "下载器已变化，请核对原下载请求。")
        torrent_hash, size, _ = self._candidate(request.resource_id, policy)
        if (torrent_hash, size) != (request.torrent_hash, request.size):
            raise AgentError("download_changed", "下载资源已变化，请核对原下载请求。")
        return replace(request, policy_version=self.config.policy_version)

    def _download_step(self, job):
        self.config.require("submit_downloads")
        policy = {**DOWNLOAD_DEFAULTS, **self.settings("download_policy")}
        snapshot = job.task.request
        if snapshot is None or snapshot.policy_version != self.config.policy_version:
            raise AgentError("policy_changed", "Download authorization configuration changed")
        qbit = self.qbit(snapshot.instance)
        torrent_hash = snapshot.torrent_hash
        current = qbit.torrent(torrent_hash)
        root_id, probe = qbit.map(policy["save_path"], "mediaagent-space-check")
        root = self.files.root(root_id)
        directory = self.files.path(root, probe).parent
        if not directory.is_dir():
            raise AgentError("storage_unavailable", "Authorized download directory is unavailable")
        if current is None and job.step == JobStep.DOWNLOAD:
            resolved_hash, size, magnet = self._candidate(snapshot.resource_id, policy)
            if resolved_hash != torrent_hash or size != snapshot.size:
                raise AgentError("download_changed", "Authorized candidate changed before submission")
            if shutil.disk_usage(directory).free < size + policy["reserve_bytes"]:
                raise AgentError("storage_unavailable", "Insufficient free space for authorized download")
            qbit.add_magnet(magnet, policy["save_path"])
        if current is not None:
            if qbit.category and current.get("category") != qbit.category:
                raise AgentError("download_denied", "Existing torrent uses a different category")
            actual_root, actual_path = qbit.map(current["save_path"], "mediaagent-space-check")
            if (actual_root, actual_path) != (root_id, probe):
                raise AgentError("download_denied", "Existing torrent uses a different storage location")
            event, _ = next(completed_downloads(qbit.completed(torrent_hash)), (None, None))
            if event:
                self.store.job_files(job.id, replace(job.task, download=event,
                                                     files=tuple(map(MediaRef.from_record, event["files"]))))
                return Transition(JobStatus.READY, JobStep.PLAN, None)
        if time.time() - job.created >= policy["timeout_hours"] * 3600:
            raise AgentError("download_timeout", "Timed out waiting for the authorized download")
        return Transition(JobStatus.WAITING_EVENT, JobStep.DOWNLOAD_WAIT, None, delay=30)

    def _check_download_file(self, root, relative, size, reported_path, instance):
        if type(size) is not int or size < 0:
            raise AgentError("invalid_download_data", "Invalid download file size")
        if not isinstance(root, str) or root not in self.config.roots:
            raise AgentError("unmapped_download", "Unknown download source")
        try:
            path = self.files.file(self.files.root(root), relative)
            if readable_stat(path).st_size != size:
                raise AgentError("size_changed", "Local file size differs from the download")
        except FileNotFoundError as exc:
            message = "File not found at the mapped qBittorrent path"
            details = {"message": message, "instance": instance}
            if path := public_diagnostic_path(self.config.data, reported_path):
                details["reported_path"] = path
            raise AgentError("qbittorrent_file_missing", message, details=details) from exc
        except OSError as exc:
            raise AgentError("file_unavailable", "Download file is missing or unreadable") from exc

    def _check_download_files(self, event, reported_paths, *, reviewing=False):
        for entry in event["files"]:
            try:
                self._check_download_file(entry["root"], entry["path"], entry.get("size"),
                                          reported_paths.get(entry.get("index")), event["instance"])
            except AgentError as exc:
                if not reviewing or exc.code not in {"qbittorrent_file_missing", "file_unavailable", "unsafe_path"}:
                    raise

    def _inspect_download_file(self, adapter, torrent, entry, instance):
        name = entry.get("name") if isinstance(entry, dict) else None
        size = entry.get("size") if isinstance(entry, dict) else None
        if not isinstance(name, str) or len(name) > 4096 or type(size) is not int or size < 0:
            return {"name": None, "reason": "invalid_download_data"}
        row = {"name": name, "size": size, "reason": "reachable"}
        try:
            source_relative(name.replace("\\", "/"))
            root, relative = adapter.map(torrent.get("save_path"), name)
            row.update(root=root, path=relative)
            self._check_download_file(root, relative, size, reported_file_path(torrent["save_path"], name), instance)
        except AgentError as exc:
            row["reason"] = exc.code
            if exc.details and "reported_path" in exc.details:
                row["reported_path"] = exc.details["reported_path"]
        return row

    @capability("read", limit=PAGE_100, offset=OFFSET)
    def inspect_download_files(self, instance: str, torrent_hash: str, limit: int = 50, offset: int = 0):
        self.bounds(limit, offset, 100)
        if not isinstance(torrent_hash, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", torrent_hash):
            raise AgentError("invalid_arguments", "Expected a torrent hash")
        selected = torrent_hash.lower()
        adapter = self.qbit(instance)
        torrent = adapter.torrent(selected)
        if (not torrent or not isinstance(torrent, dict) or torrent.get("hash") != selected
                or adapter.category and torrent.get("category") != adapter.category):
            raise AgentError("not_found", "Torrent unavailable in this instance and category")
        files = adapter.files(selected)
        if not isinstance(files, list):
            raise AgentError("invalid_download_data", "Expected torrent files")
        rows = []
        blocked = None
        missing_path = None
        selected_files = []
        has_video = False
        for index, entry in enumerate(files):
            visible = offset <= index < offset + limit
            try:
                selected_file = selected_media(entry)
            except AgentError as exc:
                selected_file = False
                blocked = blocked or exc.code
            if not (visible or selected_file):
                continue
            row = self._inspect_download_file(adapter, torrent, entry, instance)
            if visible:
                rows.append(row)
            if selected_file:
                selected_files.append({"index": entry.get("index", index), "size": entry["size"],
                                       "root": row.get("root"), "path": row.get("path")})
                has_video |= Path(entry["name"]).suffix.lower() in VIDEO
                if not blocked and row["reason"] != "reachable":
                    blocked = row["reason"]
                    missing_path = row.get("reported_path")
        if len({file["index"] for file in selected_files}) != len(selected_files):
            blocked = blocked or "invalid_download_data"
        if not has_video or not ready(torrent):
            blocked = blocked or "download_changed"
        existing = None
        if not isinstance(torrent.get("tags", ""), str) or not isinstance(torrent.get("name"), str):
            blocked = blocked or "invalid_download_data"
        if not blocked:
            event = completion_snapshot(instance, torrent, selected_files)
            existing = self._existing_download(event, self._completion_key(event))
        video_paths = [(f["root"], f["path"]) for f in selected_files
                       if f["root"] and f["path"] and Path(f["path"]).suffix.lower() in VIDEO]
        jobs = self.store.download_job_history(instance, selected, video_paths)
        for job in jobs:
            job["policy"] = job["policy"] or self._task_policy("legacy").record()
            job["status_text"] = status_text(job["status"])
        return {"items": rows, "total": len(files), "jobs": jobs, "latest_job_id": jobs[0]["id"] if jobs else None, "job_id": existing["id"] if existing else None,
                "blocked_reason": blocked,
                **({"blocked_explanation": explain(blocked, instance=instance, reported_path=missing_path)} if blocked else {})}

    @capability('read', audiences=('mcp', 'chat'))
    def inspect_download(self, instance: str, torrent_hash: str):
        event, _ = self._find_download(instance, torrent_hash)
        return event

    def _find_download(self, instance, torrent_hash):
        if not isinstance(torrent_hash, str) or not torrent_hash.isascii() or not all(
                c in "0123456789abcdefABCDEF" for c in torrent_hash) or len(torrent_hash) not in {40, 64}:
            raise AgentError("invalid_arguments", "Expected a torrent hash")
        records = self.qbit(instance).completed(torrent_hash.lower())
        return next(((event, paths) for event, paths in completed_downloads(records)
                     if event.get("hash") == torrent_hash.lower() and event.get("instance") == instance), (None, {}))

    @capability('read', audiences=('mcp', 'chat'), state={"enum": sorted(TORRENT_STATES)}, limit=PAGE_100,
                offset=OFFSET, description="List torrents in a downloader, newest first, with the job ID that "
                                           "already handles each one")
    def list_downloads(self, instance: str, state: str = "completed", limit: int = 100, offset: int = 0):
        """List torrents in one downloader, newest first, with the job that already handles each one."""
        self.bounds(limit, offset, 100)
        if state not in TORRENT_STATES:
            raise AgentError("invalid_arguments", "Unknown torrent state")
        adapter = self.qbit(instance)
        order = "completion_on" if state == "completed" else "added_on"
        torrents = adapter.torrents(filter=state, sort=order, reverse="true", limit=limit, offset=offset)
        if not isinstance(torrents, list):
            raise AgentError("invalid_download_data", "Downloader returned an unexpected torrent list")
        items = [item for item in map(torrent_summary, torrents[:limit]) if item]
        jobs = self.store.download_jobs(instance, [item["hash"] for item in items])
        for item in items:
            job = jobs.get(item["hash"])
            item["job_id"], item["job_status"] = (job["id"], job["status"]) if job else (None, None)
        return items

    def _discover_added(self, adapter, errors):
        scope = f"download-added:{adapter.name}"
        before = self.store.recall(scope)
        now = int(time.time())
        if before is None:
            self.store.remember(scope, now)
            return []
        results = []
        torrents = adapter.torrents()
        if not isinstance(torrents, list):
            errors.append({"instance": adapter.name, "code": "invalid_download_data"})
            return results
        for index, raw in enumerate(torrents):
            torrent_hash = raw.get("hash") if isinstance(raw, dict) else None
            if not isinstance(torrent_hash, str) or not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", torrent_hash):
                errors.append({"instance": adapter.name, "index": index, "code": "invalid_download_data"})
                continue
            added, tags, category = raw.get("added_on"), raw.get("tags", ""), raw.get("category", "")
            if type(added) is not int or added < 0 or not isinstance(tags, str) or not isinstance(category, str):
                errors.append({"instance": adapter.name, "hash": torrent_hash, "code": "invalid_download_data"})
                continue
            if added < before:
                continue
            attributes = {"instance": adapter.name, "category": category,
                          "tags": sorted(tag.strip() for tag in tags.split(",") if tag.strip())}
            if not self.config.automation.rule("download_added", attributes):
                continue
            requested = self.store.job_for_event(f"requested:{adapter.name}:{torrent_hash}")
            if requested and requested["status"] not in {"FAILED", "CANCELLED"}:
                continue
            key = f"added:{adapter.name}:{torrent_hash}:{added}"
            pending = {"instance": adapter.name, "hash": torrent_hash, "added_on": added}
            payload = TaskPayload(policy=self._task_policy("download_added", attributes=attributes), added=pending)
            job = self.store.enqueue("organize_and_scrape", payload, key, step=JobStep.ADDED_WAIT)
            results.append(job["id"])
        self.store.remember(scope, now)
        return results

    @staticmethod
    def _completion_key(torrent):
        digest = hashlib.sha256(encode([torrent["hash"], torrent["added_on"], torrent["files"]]).encode()).hexdigest()
        return f"qbit:{torrent['instance']}:{digest}"

    def _existing_download(self, torrent, key):
        instance = torrent["instance"]
        requested = self.store.job_for_event(f"requested:{instance}:{torrent['hash']}")
        added = self.store.job_for_event(f"added:{instance}:{torrent['hash']}:{torrent['added_on']}")
        if added and added["status"] not in {"CANCELLED", "FAILED"}:
            return added
        if requested and (requested["status"] not in {"FAILED", "CANCELLED", "COMPLETED"}
                          or requested["body"].get("download") == torrent):
            return requested
        return self.store.job_for_event(key)

    def _record_download(self, torrent, reported_paths):
        key = self._completion_key(torrent)
        existing = self._existing_download(torrent, key)
        if existing:
            return existing
        self._check_download_files(torrent, reported_paths)
        payload = TaskPayload(tuple(map(MediaRef.from_record, torrent["files"])),
                              self._task_policy("download_completed", attributes=torrent), download=torrent)
        return self.store.enqueue("organize_and_scrape", payload, key)

    @capability('propose', audiences=('mcp',))
    def notify_download(self, instance: str, torrent_hash: str):
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot enqueue jobs")
        event, reported_paths = self._find_download(instance, torrent_hash)
        if not event:
            raise AgentError("download_changed", "The torrent is not ready for archive")
        return self._record_download(event, reported_paths)

    @capability('propose', audiences=('mcp',))
    def sync(self):
        result = self._sync(scheduled=False)
        if result.get("waiting") and CALL_AUDIENCE.get() in {"operator", "web"}:
            raise AgentError("invalid_state", result["waiting"])
        return result

    def download_sync_wait(self):
        if not self.store.recall("download-sync:fresh-setup"):
            return None
        return ("下载同步正在等待首次配置。请完成首次设置的「审批方式」步骤，"
                "或运行 mediaagent config set automation.sync_downloads true 开启轮询。")

    def _sync(self, *, scheduled):
        jobs, errors = [], []
        if reason := self.download_sync_wait():
            return {"jobs": jobs, "errors": errors, "waiting": reason}
        if self.config.mode == "consult" and not scheduled:
            raise AgentError("permission_denied", "Consult mode cannot enqueue jobs")
        for instance in self.config.data.get("qbittorrent", {}):
            # Observe confirmation before acquiring the policy snapshot for this instance.
            # A guide finishing during admission must not release a pre-confirmation snapshot.
            if reason := self.download_sync_wait():
                return {"jobs": jobs, "errors": errors, "waiting": reason}
            with collect_busy(errors, instance=instance), self.work_unit():
                if self.config.mode == "consult" or scheduled and not self.config.automation.sync_downloads:
                    break
                if reason := self.download_sync_wait():
                    return {"jobs": jobs, "errors": errors, "waiting": reason}
                settings = self.config.data.get("qbittorrent", {}).get(instance)
                if settings is None:
                    continue
                if not settings.get("mappings") and not self.config.path_space.has_view(f"qbit.{instance}"):
                    continue
                try:
                    adapter = self.qbit(instance)
                    if any(rule.event == "download_added" for rule in self.config.automation.triggers):
                        jobs.extend(self._discover_added(adapter, errors))
                    for torrent, reported_paths in completed_downloads(adapter.completed()):
                        if "error" in torrent:
                            errors.append({"instance": instance, "hash": torrent["hash"], "code": torrent["error"]})
                            continue
                        try:
                            jobs.append(self._record_download(torrent, reported_paths)["id"])
                        except AgentError as exc:
                            errors.append({"instance": instance, "hash": torrent["hash"], "code": exc.code})
                except (AgentError, OSError, ValueError, KeyError, TypeError) as exc:
                    errors.append({"instance": instance, "code": getattr(exc, "code", "invalid_download_data")})
        return {"jobs": jobs, "errors": errors}

    @capability('propose', audiences=('mcp',))
    def scan(self, source: str | None = None, enqueue: bool = False):
        return self._scan(source, enqueue, "file_changed")

    def run_scheduled_scans(self, errors=None):
        results = []
        for schedule in self.config.automation.schedules:
            with collect_busy(errors, event="scheduled", source=schedule.source), self.work_unit(lock="scheduled-scan"):
                if self.config.mode == "consult" or schedule not in self.config.automation.schedules:
                    continue
                key = f"scheduled-scan:{schedule.source}"
                now = time.time()
                previous = self.store.recall(key)
                if previous is not None and now - previous < schedule.every_seconds:
                    continue
                results.extend(self._scan(schedule.source, True, "scheduled"))
                self.store.remember(key, now)
        return results

    def _scan(self, source, enqueue, event):
        if enqueue and self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot enqueue jobs")
        sources = [source] if source else list(self.config.roots)
        result = []
        for key in sources:
            if key not in self.config.roots:
                raise AgentError("not_found", "Unknown source root")
            root = self.files.root(key)
            groups = defaultdict(list)
            for path, info in media_files(root):
                if reparse(info) or not stat.S_ISREG(info.st_mode):
                    continue
                if enqueue and time.time() - info.st_mtime < self.config.automation.scan_min_age:
                    continue
                value = path.relative_to(root).as_posix()
                source_relative(value)
                groups[path.parent].append({"root": key, "path": value, "fingerprint": fingerprint(info)})
            for group in groups.values():
                if not any(Path(ref["path"]).suffix.lower() in VIDEO for ref in group):
                    continue
                group.sort(key=lambda ref: ref["path"])
                if enqueue:
                    digest = hashlib.sha256(encode(group).encode()).hexdigest()
                    payload = TaskPayload(tuple(map(MediaRef.from_record, group)),
                                          self._task_policy(event, attributes={"source": key}))
                    result.append(self.store.enqueue("organize_and_scrape", payload, f"scan:{digest}")["id"])
                else:
                    result.extend(group)
        return result

    def _download_current(self, job, *, reviewing=False):
        snapshot = job.task.download
        if snapshot:
            current, reported_paths = self._find_download(snapshot["instance"], snapshot["hash"])
            if not current or current["files"] != snapshot["files"] or current["added_on"] != snapshot["added_on"]:
                raise AgentError("download_changed", "Download is incomplete or its location changed")
            self._check_download_files(snapshot, reported_paths, reviewing=reviewing)
