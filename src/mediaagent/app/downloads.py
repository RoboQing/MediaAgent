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
from urllib.parse import parse_qs, quote
from ..i18n import msg
from .explanations import explain, status_text
from .secrets import credential_values, public_diagnostic_path
from .worker import collect_busy
from ..capabilities import OFFSET, PAGE_100, capability
from ..config import AgentError
from ..config.catalog import SETTINGS_CATALOG
from ..config.file_service import CALL_AUDIENCE
from ..config.settings import DOWNLOAD_DEFAULTS
from ..integrations.downloaders import (
    completion_snapshot, download_features, download_files, ready, reported_file_path, selected_media,
    session_secrets, torrent_digest,
)
from ..integrations.http import contains_secret
from ..integrations.resources import resource_object
from ..paths.directories import open_directory
from ..paths.topology import absolute
from ..paths.validation import source_relative
from ..library.files import fingerprint, media_files, readable_stat, reparse
from ..domain import SUBTITLE, VIDEO, DownloadRequest, Job, JobStatus, JobStep, MediaRef, Placement, TaskPayload
from ..errors import SourceOwned
from ..jobs.job_steps import Transition
from ..recognition.recognition import subtitle_owner, video_candidates
from ..store.store import completion_key, encode


# qBittorrent torrent list filters; "paused" became "stopped" in qBittorrent 5.
TORRENT_STATES = frozenset({"all", "downloading", "seeding", "completed", "paused", "stopped", "active", "inactive",
                            "stalled", "errored"})


def torrent_summary(raw, secrets=()):
    """Keep the listed fields of one untrusted torrent entry, or None when it has no valid hash."""
    if not isinstance(raw, dict) or not torrent_digest(raw.get("hash"), secrets):
        return None

    def text(key):
        value = raw.get(key)
        if not isinstance(value, str) or (secrets and contains_secret(value, secrets)):
            return ""
        return value[:1024]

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
            raise AgentError("remote_error", msg("app_invalid_search_results"))
        return [{key: entry[key] for key in ("id", "title", "size", "quality") if key in entry}
                for entry in items[:limit]]

    def _resources(self):
        return self.integrations.resources(self.settings("resource_source"))

    def _candidate(self, resource_id, policy):
        if not isinstance(resource_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", resource_id):
            raise AgentError("invalid_arguments", msg("app_resource_id"))
        candidate = resource_object(self._resources().item(resource_id))
        magnet = candidate.get("magnet", "")
        size, quality = candidate.get("size"), candidate.get("quality")
        if candidate.get("id") != resource_id or candidate.get("authorized") is not True:
            raise AgentError("download_denied", msg("app_unauthorized_resource"))
        if type(size) is not int or not 0 < size <= policy["max_bytes"] or quality not in policy["qualities"]:
            raise AgentError("download_denied", msg("app_download_policy"))
        if (not isinstance(magnet, str) or len(magnet) > 4096 or not magnet.startswith("magnet:?")
                or "#" in magnet or not magnet.isprintable()):
            raise AgentError("download_denied", msg("app_magnet"))
        try:
            parameters = parse_qs(magnet[8:], keep_blank_values=True, strict_parsing=True, errors="strict")
        except ValueError:
            raise AgentError("download_denied", msg("app_magnet")) from None
        hashes = parameters.get("xt", [])
        if len(hashes) != 1 or not re.fullmatch(r"urn:btih:[a-fA-F0-9]{40}", hashes[0]):
            raise AgentError("download_denied", msg("app_torrent_identifier"))
        if set(parameters) - {"xt", "dn"}:
            raise AgentError("download_denied", msg("app_tracker_setup"))
        names = parameters.get("dn", [])
        if len(names) > 1 or names and not names[0].isprintable():
            raise AgentError("download_denied", msg("app_magnet"))
        # The downloader accepts a line-separated list. Send exactly the reviewed hash.
        torrent_hash = hashes[0][9:].lower()
        single = "magnet:?xt=urn:btih:" + torrent_hash
        if names:
            single += "&dn=" + quote(names[0], safe="")
        return torrent_hash, size, single

    @capability('mutate')
    def submit_downloads(self, resource_id: str):
        return self._queue_download(self._download_request(resource_id), self._task_policy("manual"))

    def _download_client(self, instance):
        return self.config.data.get("qbittorrent", {}).get(instance, {}).get("type", "qbittorrent")

    def _require_submission(self, instance):
        settings = self.config.data.get("qbittorrent", {}).get(instance, {})
        if not download_features(settings)["submit"]:
            raise AgentError("download_denied", msg("provider_rpc_submission"))

    def _download_request(self, resource_id):
        self.config.require("submit_downloads")
        policy = self.settings("download_policy")
        self._require_submission(policy["instance"])
        torrent_hash, size, _ = self._candidate(resource_id, policy)
        return DownloadRequest(resource_id, torrent_hash, size, policy["instance"], self.config.policy_version)

    def _queue_download(self, request, task_policy, *, proposal=None):
        key = f"requested:{request.instance}:{request.torrent_hash}"
        task = TaskPayload(request=request, policy=task_policy)
        if proposal is not None:
            return self.goals.submit_download(proposal, task, key)
        return self.store.enqueue("organize_and_scrape", task, key, step=JobStep.DOWNLOAD)

    def _reverified_download(self, request):
        self._require_submission(request.instance)
        if request.policy_version == self.config.policy_version:
            return request
        self.config.require("submit_downloads")
        policy = {**DOWNLOAD_DEFAULTS, **self.settings("download_policy")}
        if policy["instance"] != request.instance:
            raise AgentError("download_changed", msg("downloader_changed"))
        torrent_hash, size, _ = self._candidate(request.resource_id, policy)
        if (torrent_hash, size) != (request.torrent_hash, request.size):
            raise AgentError("download_changed", msg("resource_changed"))
        return replace(request, policy_version=self.config.policy_version)

    def _download_step(self, job):
        self.config.require("submit_downloads")
        policy = {**DOWNLOAD_DEFAULTS, **self.settings("download_policy")}
        snapshot = job.task.request
        if snapshot is None or snapshot.policy_version != self.config.policy_version:
            raise AgentError("policy_changed", msg("app_download_auth_changed"))
        self._require_submission(snapshot.instance)
        qbit = self.qbit(snapshot.instance)
        torrent_hash = snapshot.torrent_hash
        current = qbit.torrent(torrent_hash)
        root_id, probe = qbit.map(policy["save_path"], "mediaagent-space-check")
        root = self.files.root(root_id)
        directory = self.files.path(root, probe).parent
        if not directory.is_dir():
            raise AgentError("storage_unavailable", msg("app_authorized_folder"))
        if current is None and job.step == JobStep.DOWNLOAD:
            resolved_hash, size, magnet = self._candidate(snapshot.resource_id, policy)
            if resolved_hash != torrent_hash or size != snapshot.size:
                raise AgentError("download_changed", msg("app_candidate_changed"))
            if shutil.disk_usage(directory).free < size + policy["reserve_bytes"]:
                raise AgentError("storage_unavailable", msg("app_download_space"))
            qbit.add_magnet(magnet, policy["save_path"])
        if current is not None:
            if qbit.category and current.get("category") != qbit.category:
                raise AgentError("download_denied", msg("app_torrent_category"))
            actual_root, actual_path = qbit.map(current["save_path"], "mediaagent-space-check")
            if (actual_root, actual_path) != (root_id, probe):
                raise AgentError("download_denied", msg("app_torrent_location"))
            event, _ = next(completed_downloads(qbit.completed(torrent_hash)), (None, None))
            if event:
                self.store.job_files(job.id, replace(job.task, download=event,
                                                     files=tuple(map(MediaRef.from_record, event["files"]))))
                return Transition(JobStatus.READY, JobStep.PLAN, None)
        if time.time() - job.created >= policy["timeout_hours"] * 3600:
            raise AgentError("download_timeout", msg("app_download_timeout"))
        return Transition(JobStatus.WAITING_EVENT, JobStep.DOWNLOAD_WAIT, None, delay=30)

    def _may_contain_pending_video(self, instance, save, videos):
        """Rule out unrelated seed locations before requesting their file lists."""
        if not videos:
            return False
        space = self.config.path_space
        service = "qbit." + instance
        if space.has_view(service):
            # A view or source may start below save. Consider all aliases of each video.
            return any(row["service"] == service and absolute(row["visible_path"]).is_relative_to(save)
                       for root, path in videos if root in self.config.roots
                       for row in space.candidates(self.config.roots[root] / path))
        mappings = self.config.data["qbittorrent"][instance].get("mappings", [])
        try:
            root, relative = space.download_ref(service, str(save), "sample.mkv", self.config.roots, mappings)
        except AgentError as exc:
            if exc.code in {"unmapped_download", "configuration"}:
                return False
            raise
        prefix = relative.removesuffix("sample.mkv")
        return any(name == root and path.startswith(prefix) for name, path in videos)

    def _download_access(self, instance, save, filename, size, finished, unreadable, *, pending_videos=None):
        """Check only paths translated into authorized sources, never the reported path itself."""
        settings = self.config.data["qbittorrent"][instance]
        try:
            root, relative = self.config.path_space.download_ref(
                "qbit." + instance, str(save), filename.as_posix(), self.config.roots, settings.get("mappings", []))
        except AgentError as exc:
            if exc.code in {"unmapped_download", "configuration"}:
                return "unmapped" if pending_videos is None else None
            raise
        if pending_videos is not None and (root, relative) not in pending_videos:
            return None
        try:
            if finished:
                self._check_download_file(root, relative, size, None, instance)
            else:
                # The torrent's own subdirectories and final file may not exist yet.
                base = self.files.root(root)
                self.files.path(base, relative)
                directory = base.joinpath(*Path(relative).parts[:-len(filename.parts)])
                with open_directory(directory):
                    pass
        except (AgentError, OSError) as exc:
            # Root validation and completed-file checks can wrap a filesystem timeout.
            if any(isinstance(error, TimeoutError) for error in (exc, exc.__cause__, exc.__context__)):
                raise
            unreadable.add(root)
            return "unreadable"
        return "readable"

    @staticmethod
    def _awaiting_organization(snapshots, torrent, category):
        """None leaves the hash association uncertain, independent of any file references."""
        times = {added for added, previous in snapshots if not category or previous in (None, category)}
        if times and None not in times and "added_on" not in torrent:
            return None
        return None in times or torrent.get("added_on") in times

    def _check_download_file(self, root, relative, size, reported_path, instance):
        if type(size) is not int or size < 0:
            raise AgentError("invalid_download_data", msg("app_download_size"))
        if not isinstance(root, str) or root not in self.config.roots:
            raise AgentError("unmapped_download", msg("app_download_source"))
        try:
            path = self.files.file(self.files.root(root), relative)
            info = readable_stat(path)
            if info.st_size != size:
                raise AgentError("size_changed", msg("app_download_size_changed"))
            return tuple(fingerprint(info))
        except FileNotFoundError as exc:
            client = self._download_client(instance)
            message = ("File not found at the mapped qBittorrent path" if client == "qbittorrent"
                       else msg("provider_rpc_missing"))
            details = {"message": message, "instance": instance, "client": client}
            if path := public_diagnostic_path(self.config.data, reported_path):
                details["reported_path"] = path
            raise AgentError("qbittorrent_file_missing", message, details=details) from exc
        except OSError as exc:
            raise AgentError("file_unavailable", msg("app_missing_download")) from exc

    def _check_download_files(self, event, reported_paths, *, reviewing=False):
        for entry in event["files"]:
            try:
                self._check_download_file(entry["root"], entry["path"], entry.get("size"),
                                          reported_paths.get(entry.get("index")), event["instance"])
            except AgentError as exc:
                if not reviewing or exc.code not in {"qbittorrent_file_missing", "file_unavailable", "unsafe_path"}:
                    raise

    def _inspect_download_file(self, adapter, torrent, entry, instance, *, check):
        name = entry.get("name") if isinstance(entry, dict) else None
        size = entry.get("size") if isinstance(entry, dict) else None
        if not isinstance(name, str) or len(name) > 4096 or type(size) is not int or size < 0:
            return {"name": None, "reason": "invalid_download_data"}, None
        row = {"name": name, "size": size, "reason": "reachable"}
        try:
            source_relative(name.replace("\\", "/"))
            root, relative = adapter.map(torrent.get("save_path"), name)
            row.update(root=root, path=relative)
            if not check:
                return row, None
            reported = reported_file_path(torrent.get("save_path"), name)
            observed = self._check_download_file(root, relative, size, reported, instance)
            return row, observed
        except AgentError as exc:
            row["reason"] = exc.code
            if exc.details and "reported_path" in exc.details:
                row["reported_path"] = exc.details["reported_path"]
        return row, None

    @capability("read", limit=PAGE_100, offset=OFFSET)
    def inspect_download_files(self, instance: str, torrent_hash: str, limit: int = 50, offset: int = 0):
        self.bounds(limit, offset, 100)
        detail, _ = self._download_inspection(instance, torrent_hash, range(offset, offset + limit))
        rows = detail["items"]
        paths = [(r["root"], r["path"]) for r in rows if "work_row" in r and r.get("path")]
        jobs = self.store.download_job_history(instance, torrent_hash.lower(), paths, detail["job_id"],
                                               client=self._download_client(instance))
        for job in jobs:
            job["policy"] = job["policy"] or self._task_policy("legacy").record()
            job["status_text"] = status_text(job["status"])
        return {**detail, "items": rows[offset:offset + limit], "total": len(rows),
                "jobs": jobs, "latest_job_id": jobs[0]["id"] if jobs else None}

    def _download_work(self, instance, videos, placements, subtitle_issues, records):
        """Match downloader entries to work-list positions, independently of torrent history."""
        locate = self.store.source_locator()
        evidence = {locate(*key): value for key, value in placements.items()}

        work, deferred = {}, set()
        # Already placed videos only need their original task position. No need to load
        # one task, download snapshot and plan per episode in a large torrent.
        done = {f["job_id"] for f in videos if f["placement"] == "placed" and f["job_id"]}
        if done:
            for job_id, root, path, index in self.store.placement_positions(done):
                location = locate(root, path)
                placed = evidence.get(location)
                if placed and placed.state == "placed" and placed.job_id == job_id:
                    work[job_id, location] = (self._placed_row((root, path), placed, job_id, index), None)
        pending = {file["job_id"] or file["original_job_id"] for file in videos
                   if (file["job_id"], locate(file.get("root", ""), file.get("path", file["name"]))) not in work}
        for identifier in pending - {None}:
            if identifier not in records:
                job = self.store.job(identifier)
                records[identifier] = job, *self._job_records(job)
            job, plan, files = records[identifier]
            views = {(r.source.root, r.source.path): evidence[locate(r.source.root, r.source.path)] for r in files
                     if locate(r.source.root, r.source.path) in evidence}
            review = dict(job)
            self._review_job(review, plan, files, views, check_targets=True)
            problem = self._job_view(review, plan).get("explanation")
            for row, record in zip(review["work_rows"], files):
                key = identifier, locate(row["root"], row["path"])
                work.setdefault(key, (row, problem))
                if record.review_reason:
                    deferred.add(key)
        actions = SETTINGS_CATALOG["workRows"]["actions"]
        placed = needs_review = 0
        for file in videos:
            job_id = file["job_id"] or file["original_job_id"]
            root, path = file.get("root", ""), file.get("path", file["name"])
            key = job_id, locate(root, path)
            row, problem = work.get(key, (None, None))
            if not row or file["reason"] != "reachable" or row["reason"] == "placed_elsewhere":
                ref = {"root": root, "path": path}
                if file["reason"] != "reachable":
                    ref["explanation"] = explain(file["reason"], instance=instance, reported_path=file.get("reported_path"),
                                                 client=self._download_client(instance))
                fallback, = self._work_rows(None, None, [ref], placements)
                if row:
                    fallback.update(id=row["id"], index=row["index"])
                row = {**fallback, "job_id": job_id}
            action = "view" if job_id else None
            if row["kind"] == "result":
                placed += 1
            elif "selection" in file:
                action = "organize"
            elif row["status"] != "skipped":
                unavailable = file["unavailable_reason"]
                blocked = subtitle_issues.get(file["index"])
                blocker = blocked if blocked and unavailable == blocked["code"] else problem
                storage = next((issue for issue in (row["explanation"], blocker)
                                if issue and issue.get("settings", {}).get("page") in {"storage", "downloader"}), None)
                if storage:
                    row.update(explanation=storage, reason=storage["code"], reason_text=storage["what"])
                    action = "settings"
                elif unavailable == "source_changed":
                    row.update(explanation=explain(unavailable), reason=unavailable, reason_text=None)
                elif row["action"] == "correct":
                    action = "correct"
                if (action == "settings" or row["status"] in {"review", "unrecognized", "uncertain", "conflict"}
                        or key in deferred
                        or unavailable in {"source_changed", "ambiguous_download_job"}):
                    needs_review += 1
            file["work_row"] = {**row, "action": action, "action_text": actions.get(action, "")}
        return {"placed": placed, "remaining": len(videos) - placed, "needs_review": needs_review}

    @capability("propose", index={"minimum": 0})
    def organize_download_file(self, instance: str, torrent_hash: str, index: int, review_version: str):
        if self.config.mode == "consult":
            raise AgentError("permission_denied", msg("app_consult_job"), details={"reason": "consult_mode"})
        if type(index) is not int or index < 0 or not isinstance(review_version, str) or not review_version:
            raise AgentError("invalid_arguments", msg("app_file_revision"))
        detail, tasks = self._download_inspection(instance, torrent_hash, review_index=index)
        row = next((r for r in detail["items"] if r["index"] == index), None)
        if not row or row.get("selection", {}).get("review_version") != review_version:
            raise AgentError("plan_changed", msg("files_updated"))
        if row.get("owner_job_id"):
            return {"id": row["owner_job_id"]}
        task, video_indices = tasks[index]
        return {"id": self.store.enqueue("organize_and_scrape", task, video_indices=video_indices)["id"]}

    def _download_inspection(self, instance, torrent_hash, page=(), *, review_index=None):
        if not isinstance(torrent_hash, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", torrent_hash):
            raise AgentError("invalid_arguments", msg("app_torrent_hash"))
        selected = torrent_hash.lower()
        adapter = self.qbit(instance)
        previous = session_secrets(adapter)
        torrent = adapter.torrent(selected)
        if (not torrent or not isinstance(torrent, dict) or torrent.get("hash") != selected
                or adapter.category and torrent.get("category") != adapter.category):
            raise AgentError("not_found", msg("app_torrent_scope"))
        files = download_files(adapter, torrent, previous)
        rows, observed, refs = [], {}, []
        blocked = inaccessible = None
        indices = set()
        for position, entry in enumerate(files):
            try:
                included = selected_media(entry)
                video = Path(entry["name"]).suffix.lower() in VIDEO
            except AgentError as exc:
                included = video = False
                blocked = blocked or exc.code
            row, stamp = self._inspect_download_file(adapter, torrent, entry, instance, check=included or position in page)
            rows.append(row)
            row["selected"] = included
            index = entry.get("index", position) if isinstance(entry, dict) else None
            if type(index) is not int or index < 0 or index in indices:
                blocked = blocked or "invalid_download_data"
                row["index"] = None
                continue
            row["index"] = index
            indices.add(index)
            # Even an excluded video can be the longest match for a selected subtitle.
            if not row.get("path"):
                if included or video:
                    blocked = blocked or row["reason"]
                continue
            observed[index] = MediaRef(row["root"], row["path"], stamp, row["size"], index)
            if included:
                refs.append(replace(observed[index], fingerprint=None))
                if not stamp:
                    inaccessible = inaccessible or row
        if (not isinstance(torrent.get("name"), str) or type(torrent.get("added_on", 0)) is not int
                or torrent.get("added_on", 0) < 0 or len({(r.root, r.path) for r in refs}) != len(refs)
                or not all(isinstance(torrent.get(k, ""), str) for k in ("category", "tags", "state"))):
            blocked = blocked or "invalid_download_data"
        if not ready(torrent) or not any(Path(ref.path).suffix.lower() in VIDEO for ref in refs):
            blocked = blocked or "download_changed"
        with self.store.connect() as db:
            owners = self.store.source_owners(db, refs)
        original = job_id = conflict = missing_path = event = None
        unavailable = None
        if not blocked:
            event = completion_snapshot(instance, torrent, [ref.record() for ref in refs], self._download_client(instance))
            key = completion_key(event)
            matches = list(self._download_jobs(event, key))
            if matches:
                job = matches[0]
                job_id = job["id"]
                if len(matches) > 1:
                    unavailable = "ambiguous_download_job"
                elif job["status"] not in self.store.TERMINAL or (
                        (saved := job["body"].get("download")) and completion_key(saved) == key):
                    original = job
                else:
                    unavailable = "download_changed"
            else:
                unavailable = "no_download_job"
                try:
                    job_id = self.store.check_owners(refs, owners)
                except SourceOwned as exc:
                    blocked, conflict = exc.details["hint"], exc
            if inaccessible:
                blocked, missing_path = inaccessible["reason"], inaccessible.get("reported_path")
        detail = {"items": rows, "job_id": job_id, "blocked_reason": blocked}
        if conflict:
            detail["owner_job_id"] = conflict.owner_job_id
        if blocked:
            detail["blocked_explanation"] = explain(blocked, instance=instance, reported_path=missing_path,
                                                    client=self._download_client(instance),
                                                    owner_job_id=detail.get("owner_job_id"))
        plan, saved = self._job_records(original) if original else (None, [])
        records = {original["id"]: (original, plan, saved)} if original else {}
        mapped = {(ref.root, ref.path): ref.fingerprint for ref in observed.values() if ref.fingerprint}
        # A placed sibling locks recognition for its whole job, even outside this torrent.
        review_sources = set(mapped)
        if review_index is None:
            for owner in set(owners.values()) - records.keys():
                job = self.store.job(owner)
                records[owner] = (job, *self._job_records(job))
            for _, _, refs in records.values():
                review_sources.update((ref.source.root, ref.source.path) for ref in refs)
        evidence = self.executor.placements(review_sources, with_times=True)
        # Only the original download's selection inherits its skip decisions.
        placements = self._placements(mapped, original, saved, evidence=evidence)
        if plan:
            self._conflict_placements(plan, original, mapped, placements)
        tasks, subtitle_owners = self._download_selections(
            rows, observed, (original, plan, saved), owners, blocked or unavailable, review_index, event, placements)
        if review_index is None:
            videos = [r for r in rows if r["selected"] and Path(r["name"]).suffix.lower() in VIDEO]
            # A missing file blocks submission for the torrent, but only its video needs attention.
            subtitle_issues = {}
            if inaccessible and (owner := subtitle_owners.get(inaccessible["index"])) is not None:
                subtitle_issues[owner] = detail["blocked_explanation"]
            detail["summary"] = self._download_work(instance, videos, evidence, subtitle_issues, records)
        return detail, tasks

    def _download_selections(self, rows, observed, record, owners, unavailable, review_index, event, placements):
        """Decide availability once for the full torrent, before pagination or submission."""
        reviewed = observed.get(review_index)
        retry = owners.get((reviewed.root, reviewed.path)) if reviewed else None
        original, plan, saved = record
        if original:
            # Only files in the original snapshot can be submitted, not extra plan items.
            saved = saved[:len(original["body"].get("files") or [])]
        sources = {(f.source.root, f.source.path): f.source for f in saved}
        pending = self._unverified(original, plan, saved) if original and original["status"] == JobStatus.DRY_RUN else None
        paired = {r.source.index: saved[r.video_index].source.index for r in saved
                  if r.video_index is not None and r.video_index < len(saved) and r.source.index is not None}
        videos = video_candidates((r["root"], r["path"], r["index"]) for r in rows if r.get("path"))
        subtitle_owners = {}
        subtitles = defaultdict(list)
        available = []
        for row in rows:
            key = row.get("root"), row.get("path")
            index = row["index"]
            if row["selected"] and key[1] and Path(key[1]).suffix.lower() in SUBTITLE:
                automatic, _ = subtitle_owner(key[0], Path(key[1]), videos)
                subtitle_owners[index] = paired.get(index, automatic)
            placement = placements.get(key, Placement())
            row["placement"] = placement.state if row["reason"] == "reachable" else "uncertain"
            row["placement_target"] = placement.target
            row["original_job_id"] = original and original["id"]
            row["job_id"] = placement.job_id
            if row["placement"] == "skipped":
                row["skip_reason"] = placement.skip_reason
            # Rebuild an owner's reviewed selection even after it has placed the links.
            owner = owners.get(key)
            if owner:
                row["job_id"] = row["owner_job_id"] = owner
            if not row["selected"]:
                reason = "download_not_selected"
            elif owner and owner != retry:
                reason = "source_owned"
            elif original and original["status"] not in self.store.TERMINAL:
                row["job_id"] = original["id"]
                reason = "source_owned"
            elif row["reason"] != "reachable":
                reason = row["reason"]
            elif unavailable:
                reason = unavailable
            elif not owner and row["placement"] != "absent":
                reason = row["placement"]
                if reason == "uncertain":
                    row["job_id"] = placement.job_id or row["original_job_id"]
            elif not (ref := sources.get(key)) or ref.index not in (None, index):
                reason = "download_not_selected"
            elif ref.source_changed or ref.fingerprint and ref.fingerprint != observed[index].fingerprint:
                reason = "source_changed"
            elif index in subtitle_owners:
                if (owner := subtitle_owners[index]) is not None:
                    subtitles[owner].append(observed[index])
                reason = "not_video"
            elif pending is not None and key not in pending:
                row["job_id"] = original["id"]
                reason = "previewed"
            elif self.config.mode == "consult":
                reason = "permission_denied"
            else:
                available.append(row)
                reason = None
            row["unavailable_reason"] = reason
            if row["placement"] == "placed":
                row["job_id"] = placement.job_id or row["original_job_id"] or row["job_id"]

        if not available:
            return {}, subtitle_owners
        job = Job.from_record(original)
        policy = self._current_task_policy(replace(self._job_policy(job), explicit=("approval", "execution")),
                                           job.task.download, None, current_settings=False)
        names = {r["index"]: r["name"] for r in rows}
        baseline = hashlib.sha256(encode([job.id, event, policy.record()]).encode())
        tasks = {}
        for row in available:
            index = row["index"]
            task = TaskPayload((observed[index], *subtitles[index]), policy, download=event)
            # The selected video is now at position zero, regardless of its torrent index.
            video_indices = {i: 0 for i, ref in enumerate(subtitles[index], 1) if ref.index in paired}
            digest = baseline.copy()
            digest.update(encode([index, task.refs()]).encode())
            if video_indices:
                digest.update(encode(video_indices).encode())
            row["selection"] = {"subtitles": [names[s.index] for s in subtitles[index]],
                                "policy": policy.record(), "review_version": digest.hexdigest()}
            tasks[index] = task, video_indices
        return tasks, subtitle_owners

    @capability('read', audiences=('mcp', 'chat'))
    def inspect_download(self, instance: str, torrent_hash: str):
        event, _ = self._find_download(instance, torrent_hash)
        return event

    def _find_download(self, instance, torrent_hash):
        if not isinstance(torrent_hash, str) or not torrent_hash.isascii() or not all(
                c in "0123456789abcdefABCDEF" for c in torrent_hash) or len(torrent_hash) not in {40, 64}:
            raise AgentError("invalid_arguments", msg("app_torrent_hash"))
        records = self.qbit(instance).completed(torrent_hash.lower())
        return next(((event, paths) for event, paths in completed_downloads(records)
                     if event.get("hash") == torrent_hash.lower() and event.get("instance") == instance), (None, {}))

    @capability('read', audiences=('mcp', 'chat'), state={"enum": sorted(TORRENT_STATES)}, limit=PAGE_100,
                offset=OFFSET, description="List torrents in a downloader, newest first, with the job ID that "
                                           "already handles each one. Optionally filter the requested page by "
                                           "source name and part of the downloader's save path.")
    def list_downloads(self, instance: str, state: str = "completed", limit: int = 100, offset: int = 0,
                       source: str = "", save_path: str = ""):
        """Use downloader offsets even when a filter leaves the requested page empty."""
        self.bounds(limit, offset, 100)
        if state not in TORRENT_STATES:
            raise AgentError("invalid_arguments", msg("app_torrent_state"))
        adapter = self.qbit(instance)
        order = "completion_on" if state == "completed" else "added_on"
        # A downloader can rotate its session while returning data from the previous one.
        previous = session_secrets(adapter)
        torrents = adapter.torrents(filter=state, sort=order, reverse="true", limit=limit, offset=offset)
        if not isinstance(torrents, list):
            raise AgentError("invalid_download_data", msg("app_torrent_list"))
        current = session_secrets(adapter)
        # An anonymous session has no password. Only an unreadable configured credential
        # prevents us from checking whether a folder is safe to display.
        configured = list(credential_values(self.config.data))
        secrets = [*configured, *previous, *current]
        path_secrets = ["://", "@", "?", *secrets]
        mappings = self.config.data["qbittorrent"][instance].get("mappings", [])
        items = []
        for raw in torrents[:limit]:
            item = torrent_summary(raw, secrets)
            if not item:
                continue
            items.append(item)
            path = raw.get("save_path")
            try:
                absolute(path)
                if None in configured or contains_secret(path, path_secrets):
                    continue
                item["save_path"] = path
                item["source"], _ = self.config.path_space.download_folder(
                    f"qbit.{instance}", path, self.config.roots, mappings)
            except AgentError:
                # Keep unmapped downloads visible. A folder is not proof that a file exists.
                continue
        # Never match the provider's raw data. Hidden paths must not be searchable either.
        if source:
            items = [item for item in items if item.get("source") == source]
        if save_path:
            pattern = save_path.casefold()
            items = [item for item in items if pattern in item.get("save_path", "").casefold()]
        jobs = self.store.download_jobs(instance, [item["hash"] for item in items], client=self._download_client(instance))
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
        previous = session_secrets(adapter)
        torrents = adapter.torrents()
        secrets = (*previous, *session_secrets(adapter))
        if not isinstance(torrents, list):
            errors.append({"instance": adapter.name, "code": "invalid_download_data"})
            return results
        for index, raw in enumerate(torrents):
            torrent_hash = raw.get("hash") if isinstance(raw, dict) else None
            if not torrent_digest(torrent_hash, secrets):
                errors.append({"instance": adapter.name, "index": index, "code": "invalid_download_data"})
                continue
            added, tags, category = raw.get("added_on"), raw.get("tags", ""), raw.get("category", "")
            if (type(added) is not int or added < 0 or not isinstance(tags, str) or not isinstance(category, str)
                    or contains_secret(tags, secrets) or contains_secret(category, secrets)):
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

    def _download_jobs(self, torrent, key):
        instance = torrent["instance"]
        # The original request and download-added events are scoped to qBittorrent.
        if "client" not in torrent:
            requested = self.store.job_for_event(f"requested:{instance}:{torrent['hash']}")
            added = self.store.job_for_event(f"added:{instance}:{torrent['hash']}:{torrent['added_on']}")
            if added and added["status"] not in {"CANCELLED", "FAILED"}:
                yield added
            if requested and (requested["status"] not in (*self.store.TERMINAL, "FAILED")
                              or (saved := requested["body"].get("download")) and completion_key(saved) == key):
                yield requested
        if completed := self.store.job_for_event(key):
            yield completed

    def _record_download(self, torrent, reported_paths):
        key = completion_key(torrent)
        existing = next(self._download_jobs(torrent, key), None)
        if existing:
            return existing
        self._check_download_files(torrent, reported_paths)
        payload = TaskPayload(tuple(map(MediaRef.from_record, torrent["files"])),
                              self._task_policy("download_completed", attributes=torrent), download=torrent)
        return self.store.enqueue("organize_and_scrape", payload, key)

    @capability('propose', audiences=('mcp',))
    def notify_download(self, instance: str, torrent_hash: str):
        if self.config.mode == "consult":
            raise AgentError("permission_denied", msg("app_consult_job"), details={"reason": "consult_mode"})
        event, reported_paths = self._find_download(instance, torrent_hash)
        if not event:
            raise AgentError("download_changed", msg("app_torrent_not_ready"))
        return self._record_download(event, reported_paths)

    @capability('propose', audiences=('mcp',))
    def sync(self):
        result = self._sync(scheduled=False)
        self.check_health_due(self.sync_health_signals(result), periodic=False)
        if result.get("waiting") and CALL_AUDIENCE.get() in {"operator", "web"}:
            raise AgentError("invalid_state", result["waiting"])
        return result

    def sync_health_signals(self, result):
        return {scope for error in result["errors"]
                for scope in self.health_signals(error["code"], instance=error["instance"])}

    def download_sync_wait(self):
        if not self.store.recall("download-sync:fresh-setup"):
            return None
        return msg("sync_not_ready")

    def _sync(self, *, scheduled):
        jobs, errors = [], []
        if reason := self.download_sync_wait():
            return {"jobs": jobs, "errors": errors, "waiting": reason}
        if self.config.mode == "consult" and not scheduled:
            raise AgentError("permission_denied", msg("app_consult_job"), details={"reason": "consult_mode"})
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
                if not self.config.download_path_mode(instance):
                    continue
                try:
                    adapter = self.qbit(instance)
                    if download_features(settings)["added"] and any(
                            rule.event == "download_added" for rule in self.config.automation.triggers):
                        jobs.extend(self._discover_added(adapter, errors))
                    for torrent, reported_paths in completed_downloads(adapter.completed()):
                        if "error" in torrent:
                            errors.append({"instance": instance, "hash": torrent["hash"], "code": torrent["error"]})
                            continue
                        try:
                            jobs.append(self._record_download(torrent, reported_paths)["id"])
                        except AgentError as exc:
                            error = {"instance": instance, "hash": torrent["hash"], "code": exc.code}
                            if isinstance(exc, SourceOwned):
                                error["owner_job_id"] = exc.owner_job_id
                            errors.append(error)
                except (AgentError, OSError, ValueError, KeyError, TypeError) as exc:
                    errors.append({"instance": instance, "code": getattr(exc, "code", "invalid_download_data")})
        return {"jobs": jobs, "errors": errors}

    @capability('propose', audiences=('mcp',))
    def scan(self, source: str | None = None, enqueue: bool = False):
        errors = []
        result = self._scan(source, enqueue, "file_changed", errors)
        if errors and result:
            return {"jobs": result, "errors": errors}
        if errors:
            raise SourceOwned(errors[0]["owner_job_id"])
        return result

    def run_scheduled_scans(self, errors=None, *, signals=None):
        results = []
        conflicts = [] if errors is None else errors
        for schedule in self.config.automation.schedules:
            with collect_busy(errors, event="scheduled", source=schedule.source), self.work_unit(lock="scheduled-scan"):
                if self.config.mode == "consult" or schedule not in self.config.automation.schedules:
                    continue
                key = f"scheduled-scan:{schedule.source}"
                now = time.time()
                previous = self.store.recall(key)
                if previous is not None and now - previous < schedule.every_seconds:
                    continue
                try:
                    results.extend(self._scan(schedule.source, True, "scheduled", conflicts))
                except (AgentError, OSError) as exc:
                    if signals is not None:
                        signals.update(self.health_signals(getattr(exc, "code", "io_error"), source=schedule.source))
                    raise
                self.store.remember(key, now)
        if errors is None and conflicts:
            raise SourceOwned(conflicts[0]["owner_job_id"])
        return results

    def _scan(self, source, enqueue, event, errors):
        if enqueue and self.config.mode == "consult":
            raise AgentError("permission_denied", msg("app_consult_job"), details={"reason": "consult_mode"})
        sources = [source] if source else list(self.config.roots)
        result = []
        for key in sources:
            if key not in self.config.roots:
                raise AgentError("not_found", msg("app_source_root"))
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
            for folder, group in groups.items():
                if not any(Path(ref["path"]).suffix.lower() in VIDEO for ref in group):
                    continue
                group.sort(key=lambda ref: ref["path"])
                if enqueue:
                    digest = hashlib.sha256(encode(group).encode()).hexdigest()
                    payload = TaskPayload(tuple(map(MediaRef.from_record, group)),
                                          self._task_policy(event, attributes={"source": key}))
                    try:
                        result.append(self.store.enqueue("organize_and_scrape", payload, f"scan:{digest}")["id"])
                    except SourceOwned as exc:
                        errors.append({"source": key, "event": event, "folder": folder.relative_to(root).as_posix(),
                                       "code": exc.code, "owner_job_id": exc.owner_job_id})
                else:
                    result.extend(group)
        return result

    def _download_current(self, job, *, reviewing=False):
        snapshot = job.task.download
        if snapshot:
            current, reported_paths = self._find_download(snapshot["instance"], snapshot["hash"])
            if not current or completion_key(current) != completion_key(snapshot):
                raise AgentError("download_changed", msg("app_download_changed"))
            self._check_download_files(snapshot, reported_paths, reviewing=reviewing)
