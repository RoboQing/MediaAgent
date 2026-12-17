from dataclasses import replace
import hashlib
import json
import os
import stat
from pathlib import Path

from .nfo import seed_nfo
from ..config.file_service import SNAPSHOT
from ..errors import AgentError, HardlinkCrossMount
from ..paths import topology
from ..domain import VIDEO, LinkItem, LinkPlan, Placement, valid_journal
from .duplicates import validate_additions
from .files import fingerprint
from .subtitles import MAX_SUBTITLE, TEXT, language as subtitle_language
from .operations import ConvertLink, Link, Safety, WriteSidecar, flush_directory


def seed_location(item):
    """Where a seed NFO for an organization item goes, relative to the library."""
    target = Path(item["target"])
    if target.suffix.lower() not in VIDEO or not item.get("tmdb_id") or item.get("type") not in {"movie", "tv"}:
        return None
    if item["type"] == "tv":
        return target.parent.parent / "tvshow.nfo" if len(target.parts) >= 3 else None
    return target.parent / "movie.nfo" if len(target.parts) >= 2 else None


class Executor:
    def __init__(self, config, store, files):
        self.config, self.store, self.files = config, store, files

    def seeding(self):
        """Seed NFOs when TMM scrapes the library, unless library.seed_nfo says otherwise."""
        return self.config.seed_nfo

    def seed_identity(self, plan):
        """Hand each newly linked work's verified TMDB id to the scraper; never touch existing NFOs."""
        if plan["kind"] != "organization" or not self.seeding():
            return []
        library = self.files.root("library")
        written = []
        for item in plan["items"]:
            location = seed_location(item)
            if location is None:
                continue
            path = self.files.path(library, location.as_posix())
            folder = path.parent
            if not folder.is_dir() or folder.is_symlink():
                continue
            existing = [folder / "tvshow.nfo"] if item["type"] == "tv" else [
                folder / "movie.nfo", (library / item["target"]).with_suffix(".nfo")]
            if any(os.path.lexists(candidate) for candidate in existing):
                continue
            operation = WriteSidecar(path, seed_nfo(item["type"], item["tmdb_id"], item["title"], item["year"]))
            if operation.apply():
                self.store.remember(f"seed:{plan['id']}:{location.as_posix()}", True)
                written.append(location.as_posix())
        return written

    def rollback_seeds(self, plan):
        if plan["kind"] != "organization":
            return
        library = self.files.root("library")
        seen = set()
        for item in plan["items"]:
            location = seed_location(item)
            if location is None or location in seen:
                continue
            path = self.files.path(library, location.as_posix())
            if self.store.recall(f"seed:{plan['id']}:{location.as_posix()}"):
                expected = seed_nfo(item["type"], item["tmdb_id"], item["title"], item["year"])
                operation = WriteSidecar(path, expected)
                seen.add(location)
                yield operation

    def authorize(self, plan, rollback=False):
        self.check_configuration()
        if plan.kind not in {"migration", "organization"}:
            raise AgentError("invalid_state", "Expected a link plan")
        self.config.require("migrate_links" if plan.kind == "migration" else "create_links")
        if rollback and plan.storage != self.config.storage_version:
            raise AgentError("storage_changed", "Restore the plan's storage configuration before rollback")
        if not rollback and plan.policy != self.config.policy_version:
            raise AgentError("policy_changed", "Generate a plan with the current configuration")

    def check_configuration(self):
        observed = self.store.recall(SNAPSHOT) or {}
        if (self.config.fingerprint and observed.get("path") == str(self.config.filename)
                and observed.get("execution") != self.config.observed_execution):
            raise AgentError("configuration_changed", "Reload configuration before executing")

    def subtitle_preview(self, plan):
        library = self.files.root("library")
        destinations = {}
        evidence = []
        for item in plan["items"]:
            name = item["target"]
            path = self.files.path(library, name)
            status = "new"
            identity = None
            try:
                info = path.lstat()
            except FileNotFoundError:
                pass
            else:
                identity = fingerprint(info)
                status = "conflict"
                if info.st_size <= MAX_SUBTITLE:
                    try:
                        with self.files.file(library, name).open("rb") as stream:
                            data = stream.read(MAX_SUBTITLE + 1)
                        if hashlib.sha256(data).hexdigest() == item["sha256"]:
                            status = "already_present"
                    except (OSError, AgentError):
                        pass
            destinations[name] = status
            evidence.append((name, status, identity))
        value = json.dumps([plan["id"], plan["status"], evidence]).encode()
        return {"destinations": destinations, "digest": hashlib.sha256(value).hexdigest()}

    def check_subtitle_preview(self, plan, expected_digest):
        preview = self.subtitle_preview(plan)
        if expected_digest is not None and expected_digest != preview["digest"]:
            raise AgentError("target_changed", "Subtitle destinations changed since review")
        return preview["destinations"]

    def copy_subtitles(self, entries, *, plan=None, expected_digest=None):
        self.config.require("copy_subtitles")
        if not isinstance(entries, list) or not 1 <= len(entries) <= 500:
            raise AgentError("invalid_arguments", "Supply between one and 500 subtitle files")
        with self.store.lock():
            self.check_configuration()
            library = self.files.root("library")
            destinations = self.check_subtitle_preview(plan, expected_digest) if expected_digest is not None else {}
            checked = {}
            counts = {"copied": 0, "already_present": 0}
            for entry in entries:
                content = entry["content"]
                language = subtitle_language(entry["language"])
                extension = entry.get("extension", ".ass")
                if (not isinstance(content, bytes) or not 1 <= len(content) <= 512 * 1024
                        or extension not in TEXT):
                    raise AgentError("invalid_arguments", "Invalid subtitle content or language")
                video = self.files.path(library, entry["video"])
                if video.suffix.lower() not in VIDEO or not video.is_file():
                    raise AgentError("invalid_media", f"Video is unavailable: {video}")
                if "video_fingerprint" in entry:
                    if fingerprint(video.stat()) != entry["video_fingerprint"]:
                        raise AgentError("target_changed", f"Subtitle target video changed: {video}")
                target = video.with_suffix(f".{language}{extension}")
                key = str(target).casefold()
                if key in checked:
                    raise AgentError("target_conflict", f"Duplicate subtitle target: {target}")
                checked[key] = (video, target, content)
                reviewed = destinations.get(entry.get("target"))
                if reviewed == "conflict":
                    raise AgentError("target_conflict", f"Subtitle already exists: {target}")
                if reviewed == "already_present":
                    checked[key] = (video, target, None)
                    counts["already_present"] += 1
                elif os.path.lexists(target):
                    relative = target.relative_to(library).as_posix()
                    existing = self.files.file(library, relative)
                    if existing.stat().st_size != len(content) or existing.read_bytes() != content:
                        raise AgentError("target_conflict", f"Subtitle already exists: {target}")
                    checked[key] = (video, target, None)
                    counts["already_present"] += 1
            for video, target, content in checked.values():
                if content is None:
                    continue
                sidecar = WriteSidecar(target, content, stat.S_IMODE(video.stat().st_mode) & 0o666)
                if sidecar.apply():
                    counts["copied"] += 1
                else:
                    counts["already_present"] += 1
            if plan:
                self.store.mark(plan["id"], "applied")
            return counts

    @staticmethod
    def link_plan(value):
        if isinstance(value, LinkPlan):
            return value
        if value["kind"] not in {"migration", "organization"}:
            raise AgentError("invalid_state", "Expected a link plan")
        return LinkPlan.from_record(value)

    def operation(self, plan, ordinal, item, create=False):
        try:
            source = self.files.source(item)
        except FileNotFoundError as exc:
            raise AgentError("source_changed", f"下载目录中找不到原方案的源文件：{item.source}") from exc
        library = self.files.root("library")
        target = self.files.path(library, item.target, create=create)
        desired = Link(source, target, item.mode, source_root=self.config.roots[item.root], library=library)
        if plan.kind == "organization":
            return desired
        original_mode = item.details.get("previous_mode", "hardlink")
        original = replace(desired, mode=original_mode, text=item.details.get("previous_link"))
        return ConvertLink(original, desired, f"{plan.id}-{ordinal}")

    def inspect(self, plan, ordinal, item):
        operation = self.operation(plan, ordinal, item)
        state = plan.operations.get(ordinal)
        if isinstance(operation, ConvertLink):
            operation.validate(recovering=state in {"applying", "applied"})
        else:
            operation.validate()
        desired = operation.verify()
        if state == "applied" and not desired:
            raise AgentError("target_changed", f"Applied link changed: {item.target}")
        return operation, desired

    @staticmethod
    def check_hardlink_mount(operation, desired, mounts):
        if desired or not mounts:
            return
        link = operation.recovery if isinstance(operation, ConvertLink) else operation
        if link.mode == "hardlink" and topology.different_mounts(link.source, link.target.parent, mounts):
            # An interrupted conversion can already have a verified temporary hardlink.
            if isinstance(operation, ConvertLink) and link.verify():
                return
            raise HardlinkCrossMount(link.source_root, link.library)

    def review_mounts(self, record):
        """Attach a live diagnostic without changing the immutable plan or its ID."""
        if (record.get("status") not in {"ready", "applying", "applied"}
                or record.get("kind") not in {"organization", "migration"}
                or not any(item.get("mode") == "hardlink" for item in record["items"])):
            return record
        plan = self.link_plan(record)
        mounts = topology.local_mounts()
        if not mounts or (plan.storage and plan.storage != self.config.storage_version):
            return record
        for ordinal, item in enumerate(plan.items):
            if item.mode != "hardlink" or item.root not in self.config.roots or plan.operations.get(ordinal) == "applied":
                continue
            try:
                operation, desired = self.inspect(plan, ordinal, item)
                self.check_hardlink_mount(operation, desired, mounts)
            except HardlinkCrossMount as exc:
                return {**record, "mount_warning": {"code": exc.code, "message": str(exc)}}
            except (AgentError, OSError):
                # Offline or changed items remain reviewable. Apply validates them again.
                continue
        return record

    def validate(self, plan, preview=False, full_scan=False, *, listing=None):
        plan = self.link_plan(plan)
        if plan.status in {"rolling_back", "rolled_back"}:
            raise AgentError("invalid_state", "Plan is already being rolled back")
        library = self.files.root("library") if plan.items else None
        if not valid_journal(plan.status, len(plan.items), plan.operations):
            raise AgentError("target_changed", "Inconsistent link journal")
        for ref in plan.ignored_sources:
            try:
                path = self.files.file(self.files.root(ref.root), ref.path)
                observed = tuple(fingerprint(path.stat()))
            except (AgentError, FileNotFoundError) as exc:
                if isinstance(exc, AgentError) and exc.code != "unsafe_path":
                    raise
                raise AgentError("source_changed", f"Manually ignored source unavailable: {ref.path}") from exc
            if observed != ref.fingerprint:
                raise AgentError("source_changed", f"Manually ignored source changed: {ref.path}")
        keys = set()
        videos, additions = [], []
        conflicts = {}
        sources = [(item.root, item.source) for item in plan.items] if plan.kind == "organization" else []
        prior = self.placements(sources, exclude_plan=plan.id)
        mount_warning = None
        mounts = topology.local_mounts() if any(item.mode == "hardlink" for item in plan.items) else []
        for ordinal, item in enumerate(plan.items):
            key = item.target.casefold()
            if key in keys:
                raise AgentError("target_conflict", f"多个文件对应同一个目标，请核对识别结果：{item.target}")
            keys.add(key)
            try:
                operation, desired = self.inspect(plan, ordinal, item)
                target = operation.desired.target if isinstance(operation, ConvertLink) else operation.target
            except AgentError as exc:
                if not preview or plan.kind != "organization" or exc.code != "target_conflict":
                    raise
                conflicts[item.target] = [item.target]
                continue
            if plan.kind == "organization":
                if plan.operations.get(ordinal) == "preexisting" and not desired:
                    raise AgentError("target_changed", f"Recorded link changed: {item.target}")
                if not desired and (placement := prior.get((item.root, item.source))):
                    if placement.state == "uncertain" and not preview:
                        raise AgentError("target_changed", f"Cannot verify prior placement: {placement.target}")
                    conflicts[item.target] = [placement.target]
                    continue
            try:
                self.check_hardlink_mount(operation, desired, mounts)
            except HardlinkCrossMount as exc:
                if not preview:
                    raise
                mount_warning = mount_warning or {"code": exc.code, "message": str(exc)}
            if plan.kind == "organization" and target.suffix.lower() in VIDEO:
                videos.append((item.record(), target))
                if not desired:
                    additions.append((item.record(), target))
        for key in keys:
            parts = key.split("/")
            if any("/".join(parts[:index]) in keys for index in range(1, len(parts))):
                raise AgentError("target_conflict", "One target is another target's parent")
        for target, paths in validate_additions(library, videos, additions, self.store, full_scan, listing).items():
            conflicts[target.relative_to(library).as_posix()] = sorted(path.relative_to(library).as_posix() for path in paths)
        if conflicts and not preview:
            target, paths = next(iter(conflicts.items()))
            raise AgentError("duplicate_media", f"{target} conflicts with {', '.join(paths)}")
        return {"id": plan.id, "valid": not conflicts and mount_warning is None, "items": len(keys),
                "conflicts": conflicts, **({"mount_warning": mount_warning} if mount_warning else {})}

    def apply(self, plan_id, automatic=False, *, job_id=None):
        with self.store.lock():
            record = self.store.plan(plan_id)
            if record.get("task_policy", {}).get("execution") == "dry_run":
                raise AgentError("permission_denied", "这是演练整理方案，无法执行建链。")
            if record.get("blocking_plan"):
                raise AgentError("plan_changed", "其他整理方案正在处理这些文件，请在原整理方案执行或撤回后重试。")
            plan = self.link_plan(record)
            owner = record["executing_job"]
            if job_id and not (plan.status == "ready" and owner is None or
                               plan.status == "applying" and owner == job_id):
                raise AgentError("plan_changed", "整理方案的执行状态已变化，请重新核对。")
            self.authorize(plan)
            if automatic and (self.config.mode not in {"managed", "autonomous"}
                              or plan.kind == "migration"):
                raise AgentError("permission_denied", "Explicit apply is required")
            self.validate(plan)
            self.store.mark(plan_id, "applying", executing_job=job_id)
            for ordinal, item in enumerate(plan.items):
                operation, desired = self.inspect(plan, ordinal, item)
                state = plan.operations.get(ordinal)
                if desired:
                    created = state == "applied" or state == "applying" and isinstance(operation, ConvertLink)
                    self.store.mark(plan_id, "applied" if created else "preexisting", ordinal)
                    continue
                if automatic and operation.safety != Safety.CREATE:
                    raise AgentError("permission_denied", "Explicit apply is required")
                self.store.mark(plan_id, "applying", ordinal)
                if isinstance(operation, Link):
                    operation = self.operation(plan, ordinal, item, create=True)
                operation.apply()
                self.files.source(item)
                if not operation.verify():
                    raise AgentError("verification_failed", f"Link failed verification: {item.target}")
                self.store.mark(plan_id, "applied", ordinal)
            self.seed_identity(record)
            self.store.mark(plan_id, "applied")
        return self.store.plan(plan_id)

    def item_placement(self, item, state, storage):
        if storage != self.config.storage_version or state not in {"applied", "preexisting", "reverted"}:
            return "uncertain"
        try:
            link = LinkItem.from_record(item)
            library = self.files.root("library")
            if state == "reverted":
                if self.files.organized_link_matches(library, link) is None:
                    return "absent"
            elif self.files.organized_link_matches(library, link, self.files.source(link)):
                return "placed"
        except (AgentError, OSError, KeyError):
            pass
        return "uncertain"

    def placements(self, sources, exclude_plan=None, *, with_times=False, check=None):
        """Any uncertain operation blocks placement, even alongside a verified link."""
        keys = set(sources)
        check = check or self.placement_lookup(keys, exclude_plan, with_times=with_times)
        return {key: result for key in keys if (result := check(key))}

    def placement_lookup(self, sources, exclude_plan=None, *, with_times=False):
        """Scan the journal once, then check disk only for the sources the caller needs."""
        checks = {}
        for keys, *attempt in self.store.link_operations(sources, exclude_plan, with_times=with_times):
            for key in keys:
                checks.setdefault(key, []).append(attempt)

        def check(key):
            result = None
            for item, state, storage, job, at in checks.get(key, ()):
                evidence = self.item_placement(item, state, storage)
                if evidence == "absent":
                    continue
                if not result or evidence == "uncertain":
                    result = Placement(evidence, item["target"], job, item=item, at=at)
            return result

        return check

    def has_placement(self, record):
        if record.get("blocking_plan"):
            record = self.store.plan(record["blocking_plan"])
        if record["status"] in {"ready", "stale"} and not record["operations"]:
            return False
        return bool(self.placements((item["root"], item["source"]) for item in record["items"]))

    def _rollback_entry(self, library, link, kind):
        path = link.target.relative_to(library).as_posix()
        self.files.path(library, path)
        try:
            info = link.target.lstat()
        except FileNotFoundError:
            return None
        if not link.verify():
            return None
        identity = ":".join(map(str, [info.st_mode, *fingerprint(info)]))
        return {"path": path, "kind": kind, "identity": identity}

    def _rollback_entries(self, library, operation, state):
        conversion = isinstance(operation, ConvertLink)
        desired = operation.desired if conversion else operation
        entry = self._rollback_entry(library, desired, "restore" if conversion else "remove")
        entries = [entry] if entry else []
        if not entry and state is not None:
            original = operation.original.verify() if conversion else not os.path.lexists(desired.target)
            if not original or state not in {"applying", "reverting"}:
                raise AgentError("target_changed", f"Cannot roll back changed target: {desired.target}")
        if conversion:
            recovery = operation.reverse.recovery if entry else operation.recovery
            temporary = self._rollback_entry(library, recovery, "recovery")
            if temporary:
                entries.append(temporary)
            elif os.path.lexists(recovery.target):
                raise AgentError("temporary_conflict", f"Unexpected recovery file: {recovery.target}")
        return entries

    def _rollback_work(self, record, plan, superseded):
        if plan.status == "rolled_back":
            return
        for seed in self.rollback_seeds(record):
            yield None, None, seed
        for ordinal, state in sorted(plan.operations.items(), reverse=True):
            if state in {"applying", "applied", "reverting"} and ordinal not in superseded:
                yield ordinal, state, plan.items[ordinal]

    def _inspect_rollback(self, library, plan, ordinal, state, item):
        if ordinal is None:
            operation = item  # Seed sidecar.
        else:
            if plan.kind == "organization" and state == "applying":
                # Intent alone does not prove this plan created the link.
                return None, []
            if plan.kind == "organization" and state == "reverting":
                target = self.files.path(library, item.target)
                try:
                    target.lstat()
                except FileNotFoundError:
                    # Keep the absence in the snapshot for the final recheck.
                    return None, []
            operation = self.operation(plan, ordinal, item)
        return operation, self._rollback_entries(library, operation, state)

    def _confirmed_rollback_targets(self, plan, work, confirmation):
        if plan.status == "applying":
            # Closing a stale apply may finish an empty journal, but cannot remove a target.
            return {}
        confirmed = self.store.recall(confirmation)
        if confirmed is not None:
            return confirmed
        # Legacy journals have no preview identities. An applied hardlink can still be
        # identified by the verified source inode. Other targets require a fresh preview.
        return {entry["path"]: entry for _, state, _, operation, entries in work
                if state in {"applied", "reverting"} and isinstance(operation, Link) and operation.mode == "hardlink"
                for entry in entries}

    def rollback(self, plan_id, expected_digest=None, *, preview=False, job_id=None, resume=False):
        with self.store.lock():
            record = self.store.plan(plan_id)
            plan = self.link_plan(record)
            self.authorize(plan, rollback=True)
            if job_id is not None and (record["executing_job"] != job_id or
                    self.store.job(job_id)["status"] in {"DRY_RUN", "CANCELLED"}):
                raise AgentError("invalid_state", "Only the executing job can roll back this plan")
            library = self.files.root("library")
            changed = AgentError("rollback_changed", "Rollback targets changed. Preview the rollback again.")
            if not valid_journal(plan.status, len(plan.items), plan.operations):
                raise changed
            try:
                superseded = self.store.later_link_targets(plan.id)
                work = [(ordinal, state, item, *self._inspect_rollback(library, plan, ordinal, state, item))
                        for ordinal, state, item in self._rollback_work(record, plan, superseded)]
            except (AgentError, FileNotFoundError) as exc:
                if preview:
                    raise
                raise changed from exc

            targets = [entry for _, _, _, _, entries in work for entry in entries]
            data = json.dumps([plan_id, targets], sort_keys=True, separators=(",", ":"))
            digest = hashlib.sha256(data.encode()).hexdigest()
            if preview:
                return {"id": plan_id, "status": plan.status, "targets": targets, "digest": digest}
            confirmation = f"rollback:confirmed:{plan_id}"
            if resume:
                if not job_id or plan.kind != "organization" or plan.status not in {"applying", "rolling_back"}:
                    raise AgentError("plan_changed", "原整理方案的状态已变化，请重新核对。")
                confirmed = self._confirmed_rollback_targets(plan, work, confirmation)
                if any(confirmed.get(entry["path"]) != entry for entry in targets):
                    raise changed
            elif digest != expected_digest:
                raise changed
            if plan.status == "rolled_back":
                return record

            def check(ordinal, state, item, entries):
                try:
                    _, current = self._inspect_rollback(library, plan, ordinal, state, item)
                except (AgentError, FileNotFoundError) as exc:
                    raise changed from exc
                if current != entries:
                    raise changed

            # Check the whole confirmed list before the first mutation, including absent targets.
            for ordinal, state, item, _, entries in work:
                check(ordinal, state, item, entries)
            if record["executing_job"] and plan.kind == "organization":
                self.store.remember(confirmation, {entry["path"]: entry for entry in targets})
            self.store.mark(plan_id, "rolling_back")
            for ordinal in superseded:
                self.store.mark(plan_id, "preexisting", ordinal)
            for ordinal, state, item, operation, entries in work:
                if ordinal is not None and entries:
                    self.store.mark(plan_id, "reverting", ordinal)
                check(ordinal, state, item, entries)
                if entries:
                    # As in v0.2, a separate program can replace a file between the final
                    # identity check and unlink/replace. The store lock serializes MediaAgent.
                    if entries[0]["kind"] == "restore":
                        recovery = operation.reverse.recovery
                        if len(entries) == 1:
                            try:
                                recovery.create()
                            except FileExistsError as exc:
                                raise changed from exc
                            temporary = self._rollback_entry(library, recovery, "recovery")
                            if not temporary:
                                raise changed
                            entries = [*entries, temporary]
                        check(ordinal, state, item, entries)
                        os.replace(recovery.target, operation.desired.target)
                        flush_directory(operation.desired.target.parent)
                    else:
                        target = library / entries[0]["path"]
                        target.unlink()
                        flush_directory(target.parent)
                if ordinal is not None:
                    self.store.mark(plan_id, "reverted", ordinal)
            self.store.mark(plan_id, "rolled_back")
            self.store.remember_many([], forget=[confirmation])
        return self.store.plan(plan_id)
