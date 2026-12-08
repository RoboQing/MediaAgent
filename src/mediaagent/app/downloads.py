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
from ..capabilities import OFFSET, PAGE_100, capability
from ..config import AgentError
from ..integrations.resources import resource_object
from ..paths.validation import source_relative
from ..library.files import fingerprint, media_files, reparse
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

    def _download_step(self, job):
        self.config.require("submit_downloads")
        policy = self.settings("download_policy")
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
            if shutil.disk_usage(directory).free < size + policy.get("reserve_bytes", 0):
                raise AgentError("storage_unavailable", "Insufficient free space for authorized download")
            qbit.add_magnet(magnet, policy["save_path"])
        if current is not None:
            if qbit.category and current.get("category") != qbit.category:
                raise AgentError("download_denied", "Existing torrent uses a different category")
            actual_root, actual_path = qbit.map(current["save_path"], "mediaagent-space-check")
            if (actual_root, actual_path) != (root_id, probe):
                raise AgentError("download_denied", "Existing torrent uses a different storage location")
            event = next(iter(qbit.completed(torrent_hash)), None)
            if event:
                self.store.job_files(job.id, replace(job.task, download=event,
                                                     files=tuple(map(MediaRef.from_record, event["files"]))))
                return Transition(JobStatus.READY, JobStep.PLAN, None)
        if time.time() - job.created >= policy.get("timeout_hours", 168) * 3600:
            raise AgentError("download_timeout", "Timed out waiting for the authorized download")
        return Transition(JobStatus.WAITING_EVENT, JobStep.DOWNLOAD_WAIT, None, delay=30)

    @capability('read', audiences=('mcp', 'chat'))
    def inspect_download(self, instance: str, torrent_hash: str):
        if not isinstance(torrent_hash, str) or not torrent_hash.isascii() or not all(
                c in "0123456789abcdefABCDEF" for c in torrent_hash) or len(torrent_hash) not in {40, 64}:
            raise AgentError("invalid_arguments", "Expected a torrent hash")
        return next(iter(self.qbit(instance).completed(torrent_hash)), None)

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

    def _discover_added(self, adapter):
        scope = f"download-added:{adapter.name}"
        before = self.store.recall(scope)
        now = int(time.time())
        if before is None:
            self.store.remember(scope, now)
            return []
        results = []
        for raw in adapter.torrents():
            added = raw.get("added_on")
            if not isinstance(added, int) or added < before:
                continue
            attributes = {"instance": adapter.name, "category": raw.get("category", ""),
                          "tags": sorted(tag.strip() for tag in raw.get("tags", "").split(",") if tag.strip())}
            if not self.config.automation.rule("download_added", attributes):
                continue
            requested = self.store.job_for_event(f"requested:{adapter.name}:{raw['hash']}")
            if requested and requested["status"] not in {"FAILED", "CANCELLED"}:
                continue
            key = f"added:{adapter.name}:{raw['hash']}:{added}"
            pending = {"instance": adapter.name, "hash": raw["hash"], "added_on": added}
            payload = TaskPayload(policy=self._task_policy("download_added", attributes=attributes), added=pending)
            job = self.store.enqueue("organize_and_scrape", payload, key, step=JobStep.ADDED_WAIT)
            results.append(job["id"])
        self.store.remember(scope, now)
        return results

    def _record_download(self, torrent):
        instance = torrent["instance"]
        requested = self.store.job_for_event(f"requested:{instance}:{torrent['hash']}")
        added = self.store.job_for_event(f"added:{instance}:{torrent['hash']}:{torrent['added_on']}")
        if added and added["status"] not in {"CANCELLED", "FAILED"}:
            return added
        if requested and (requested["status"] not in {"FAILED", "CANCELLED", "COMPLETED"}
                          or requested["body"].get("download") == torrent):
            return requested
        key = hashlib.sha256(encode([torrent["hash"], torrent["added_on"], torrent["files"]]).encode()).hexdigest()
        payload = TaskPayload(tuple(map(MediaRef.from_record, torrent["files"])),
                              self._task_policy("download_completed", attributes=torrent), download=torrent)
        return self.store.enqueue("organize_and_scrape", payload, f"qbit:{instance}:{key}")

    @capability('propose', audiences=('mcp',))
    def notify_download(self, instance: str, torrent_hash: str):
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot enqueue jobs")
        event = self.inspect_download(instance, torrent_hash)
        if not event:
            raise AgentError("download_changed", "The torrent is not ready for archive")
        return self._record_download(event)

    @capability('propose', audiences=('mcp',))
    def sync(self):
        jobs, errors = [], []
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot enqueue jobs")
        for instance, settings in self.config.data.get("qbittorrent", {}).items():
            if not settings.get("mappings") and not self.config.path_space.has_view(f"qbit.{instance}"):
                continue
            try:
                adapter = self.qbit(instance)
                if any(rule.event == "download_added" for rule in self.config.automation.triggers):
                    jobs.extend(self._discover_added(adapter))
                for torrent in adapter.completed():
                    jobs.append(self._record_download(torrent)["id"])
            except (AgentError, OSError, ValueError, KeyError, TypeError) as exc:
                errors.append({"instance": instance, "code": getattr(exc, "code", "invalid_download_data")})
        return {"jobs": jobs, "errors": errors}

    @capability('propose', audiences=('mcp',))
    def scan(self, source: str | None = None, enqueue: bool = False):
        return self._scan(source, enqueue, "file_changed")

    def run_scheduled_scans(self):
        results = []
        for schedule in self.config.automation.schedules:
            with self.store.lock("scheduled-scan"):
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

    def _download_current(self, job):
        snapshot = job.task.download
        if snapshot:
            current = self.inspect_download(snapshot["instance"], snapshot["hash"])
            if not current or current["files"] != snapshot["files"] or current["added_on"] != snapshot["added_on"]:
                raise AgentError("download_changed", "Download is incomplete or its location changed")
