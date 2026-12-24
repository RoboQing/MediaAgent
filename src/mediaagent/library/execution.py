from dataclasses import replace
import hashlib
import json
import os
import stat
from pathlib import Path

from ..i18n import msg
from .nfo import seed_nfo
from ..config.file_service import SNAPSHOT
from ..errors import AgentError, HardlinkCrossMount
from ..paths import topology
from ..domain import VIDEO, LinkItem, LinkPlan, Placement, valid_journal
from .duplicates import validate_additions
from .files import TRANSFER_PERMISSIONS, fingerprint, media_files, reparse
from .transfers import Transfer
from .subtitles import MAX_SUBTITLE, TEXT, language as subtitle_language
from .operations import ConvertLink, Link, Safety, WriteSidecar, directory_id, entry_id, flush_directory


def seed_location(item):
    """Where a seed NFO for an organization item goes, relative to the library."""
    target = Path(item["target"])
    if target.suffix.lower() not in VIDEO or not item.get("tmdb_id") or item.get("type") not in {"movie", "tv"}:
        return None
    if item["type"] == "tv":
        return target.parent.parent / "tvshow.nfo" if len(target.parts) >= 3 else None
    return target.parent / "movie.nfo" if len(target.parts) >= 2 else None


def seed_stamp(path):
    """The content alone cannot distinguish our seed from a replacement."""
    try:
        info = path.lstat()
        if stat.S_ISREG(info.st_mode) and not reparse(info) and info.st_ino and info.st_nlink == 1:
            return entry_id(info, path)
    except OSError:
        pass
    return None


class Executor:
    def __init__(self, config, store, files, *, check_move=None):
        self.config, self.store, self.files = config, store, files
        self.check_move = check_move

    def _library(self, plan, *, remember=False):
        library = self.files.root("library")
        key = f"volume:{plan.id}"
        identity = directory_id(library)
        previous = self.store.recall(key)
        if previous is not None and identity != previous:
            raise AgentError("storage_unavailable", msg("fs_transfer_directory"))
        if previous is None and remember:
            self.store.remember(key, identity)
        return library

    def seeding(self):
        """Seed NFOs when TMM scrapes the library, unless library.seed_nfo says otherwise."""
        return self.config.metadata_mode == "tmm" and self.config.seed_nfo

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
                if stamp := seed_stamp(path):
                    self.store.remember(f"seed:{plan['id']}:{location.as_posix()}", stamp)
                written.append(location.as_posix())
        return written

    def rollback_seeds(self, plan):
        if plan["kind"] != "organization":
            return
        library = self.files.root("library")
        targets = {library / item["target"] for item in plan["items"]}
        seen = set()
        for item in plan["items"]:
            location = seed_location(item)
            if location is None or location in seen:
                continue
            seen.add(location)
            if proof := self.store.recall(f"seed:{plan['id']}:{location.as_posix()}"):
                path = self.files.path(library, location.as_posix())
                expected = seed_nfo(item["type"], item["tmdb_id"], item["title"], item["year"])
                yield WriteSidecar(path, expected), proof, targets

    @staticmethod
    def _transfer_mode(plan):
        modes = {item.mode for item in plan.items}
        if not modes.intersection(TRANSFER_PERMISSIONS):
            return None
        if plan.kind != "organization" or len(modes) != 1:
            raise AgentError("invalid_arguments", msg("fs_link_mode"))
        return next(iter(modes))

    def authorize(self, plan, rollback=False):
        self.check_configuration()
        if plan.kind not in {"migration", "organization"}:
            raise AgentError("invalid_state", msg("fs_link_plan"))
        mode = self._transfer_mode(plan)
        self.config.require(TRANSFER_PERMISSIONS[mode] if mode else
                            "migrate_links" if plan.kind == "migration" else "create_links")
        if rollback and plan.body.storage != self.config.storage_version:
            raise AgentError("storage_changed", msg("fs_restore_storage"))
        if not rollback and plan.body.policy != self.config.policy_version:
            raise AgentError("policy_changed", msg("fs_current_config"))

    def check_configuration(self, *, integration=False):
        observed = self.store.recall(SNAPSHOT) or {}
        # Endpoint and credential settings can change without invalidating a placement plan.
        if (self.config.fingerprint and observed.get("path") == str(self.config.filename)
                and (observed.get("execution") != self.config.observed_execution
                     or integration and observed.get("hash") != self.config.fingerprint[2])):
            raise AgentError("configuration_changed", msg("fs_reload_config"))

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
            raise AgentError("target_changed", msg("fs_subtitle_destinations"))
        return preview["destinations"]

    def copy_subtitles(self, entries, *, plan=None, expected_digest=None):
        self.config.require("copy_subtitles")
        if not isinstance(entries, list) or not 1 <= len(entries) <= 500:
            raise AgentError("invalid_arguments", msg("fs_subtitle_count"))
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
                    raise AgentError("invalid_arguments", msg("fs_subtitle_input"))
                video = self.files.path(library, entry["video"])
                if video.suffix.lower() not in VIDEO or not video.is_file():
                    raise AgentError("invalid_media", msg("fs_video_unavailable", video=video))
                if "video_fingerprint" in entry:
                    if fingerprint(video.stat()) != entry["video_fingerprint"]:
                        raise AgentError("target_changed", msg("fs_video_changed", video=video))
                target = video.with_suffix(f".{language}{extension}")
                key = str(target).casefold()
                if key in checked:
                    raise AgentError("target_conflict", msg("fs_subtitle_duplicate", target=target))
                checked[key] = (video, target, content)
                reviewed = destinations.get(entry.get("target"))
                if reviewed == "conflict":
                    raise AgentError("target_conflict", msg("fs_subtitle_exists", target=target))
                if reviewed == "already_present":
                    checked[key] = (video, target, None)
                    counts["already_present"] += 1
                elif os.path.lexists(target):
                    relative = target.relative_to(library).as_posix()
                    existing = self.files.file(library, relative)
                    if existing.stat().st_size != len(content) or existing.read_bytes() != content:
                        raise AgentError("target_conflict", msg("fs_subtitle_exists", target=target))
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
            raise AgentError("invalid_state", msg("fs_link_plan"))
        return LinkPlan.from_record(value)

    def operation(self, plan, ordinal, item, create=False):
        try:
            source = self.files.source(item)
        except FileNotFoundError as exc:
            raise AgentError("source_changed", msg("missing_source", source=item.source)) from exc
        library = self.files.root("library")
        target = self.files.path(library, item.target, create=create)
        desired = Link(source, target, item.mode, source_root=self.config.roots[item.root], library=library)
        if plan.kind == "organization":
            return desired
        original = replace(desired, mode=item.previous_mode or "hardlink", text=item.previous_link)
        return ConvertLink(original, desired, f"{plan.id}-{ordinal}")

    def inspect(self, plan, ordinal, item):
        if item.mode in TRANSFER_PERMISSIONS:
            operation = Transfer(self, plan, ordinal)
            return operation, operation.inspect()
        operation = self.operation(plan, ordinal, item)
        state = plan.operations.get(ordinal)
        if isinstance(operation, ConvertLink):
            operation.validate(recovering=state in {"applying", "applied"})
        else:
            operation.validate()
        desired = operation.verify()
        if state == "applied" and not desired:
            raise AgentError("target_changed", msg("fs_applied_changed", target=item.target))
        return operation, desired

    @staticmethod
    def check_hardlink_mount(operation, desired, mounts):
        if desired:
            return
        link = operation.recovery if isinstance(operation, ConvertLink) else operation
        if link.mode == "hardlink" and not topology.supports_hardlinks(link.source, link.target.parent):
            raise AgentError("storage_unavailable", msg("placement_unavailable"))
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
        if plan.body.storage and plan.body.storage != self.config.storage_version:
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
        mode = self._transfer_mode(plan)
        if mode in {"move", "in_place"} and len({item.fingerprint[:2] for item in plan.items}) != len(plan.items):
            raise AgentError("source_changed", msg("fs_transfer_linked"))
        if plan.status in {"rolling_back", "rolled_back"}:
            raise AgentError("invalid_state", msg("fs_rolling_back"))
        library = None
        if plan.items:
            library = self._library(plan) if plan.status == "applied" else self.files.root("library")
        if not valid_journal(plan.status, len(plan.items), plan.operations):
            raise AgentError("target_changed", msg("fs_link_journal"))
        for ref in plan.ignored_sources:
            try:
                path = self.files.file(self.files.root(ref.root), ref.path)
                observed = tuple(fingerprint(path.stat()))
            except (AgentError, FileNotFoundError) as exc:
                if isinstance(exc, AgentError) and exc.code != "unsafe_path":
                    raise
                raise AgentError("source_changed", msg("fs_ignored_missing", path=ref.path)) from exc
            if observed != ref.fingerprint:
                raise AgentError("source_changed", msg("fs_ignored_changed", path=ref.path))
        keys = set()
        videos, additions = [], []
        conflicts = {}
        sources = [(item.root, item.source) for item in plan.items
                   if plan.kind == "organization" and mode != "in_place"]
        prior = self.placements(sources, exclude_plan=plan.id)
        mount_warning = None
        mounts = topology.local_mounts() if any(item.mode == "hardlink" for item in plan.items) else []
        for ordinal, item in enumerate(plan.items):
            key = item.target.casefold()
            if key in keys:
                raise AgentError("target_conflict", msg("duplicate_target", target=item.target))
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
                    raise AgentError("target_changed", msg("fs_recorded_link", target=item.target))
                if not desired and (placement := prior.get((item.root, item.source))):
                    if placement.state == "uncertain" and not preview:
                        raise AgentError("target_changed", msg("fs_verify_placement", target=placement.target))
                    conflicts[item.target] = [placement.target]
                    continue
            try:
                self.check_hardlink_mount(operation, desired, mounts)
            except HardlinkCrossMount as exc:
                if not preview:
                    raise
                mount_warning = mount_warning or {"code": exc.code, "message": str(exc)}
            if plan.kind == "organization" and mode != "in_place" and target.suffix.lower() in VIDEO:
                videos.append((item.record(), target))
                if not desired:
                    additions.append((item.record(), target))
        for key in keys:
            parts = key.split("/")
            if any("/".join(parts[:index]) in keys for index in range(1, len(parts))):
                raise AgentError("target_conflict", msg("fs_nested_targets"))
        for target, paths in validate_additions(library, videos, additions, self.store, full_scan, listing).items():
            conflicts[target.relative_to(library).as_posix()] = sorted(path.relative_to(library).as_posix() for path in paths)
        if conflicts and not preview:
            target, paths = next(iter(conflicts.items()))
            raise AgentError("duplicate_media", msg("fs_conflict", target=target, conflicts=", ".join(paths)))
        return {"id": plan.id, "valid": not conflicts and mount_warning is None, "items": len(keys),
                "conflicts": conflicts, **({"mount_warning": mount_warning} if mount_warning else {})}

    def apply(self, plan_id, automatic=False, *, job_id=None):
        with self.store.lock():
            return self.apply_locked(plan_id, automatic, job_id=job_id)

    def apply_locked(self, plan_id, automatic=False, *, job_id=None):
        record = self.store.plan(plan_id)
        if record.get("task_policy", {}).get("execution") == "dry_run":
            raise AgentError("permission_denied", msg("dry_plan"))
        if record.get("blocking_plan"):
            raise AgentError("plan_changed", msg("other_plan"))
        plan = self.link_plan(record)
        owner = plan.executing_job
        if job_id and not (plan.status == "ready" and owner is None or
                           plan.status == "applying" and owner == job_id):
            raise AgentError("plan_changed", msg("execution_changed"))
        self.authorize(plan)
        mode = self._transfer_mode(plan)
        if automatic and (self.config.mode not in {"managed", "autonomous"}
                          or mode in {"move", "in_place"} or plan.kind == "migration"):
            raise AgentError("permission_denied", msg("fs_explicit_apply"))
        self.validate(plan)
        if mode and plan.status == "applied":
            return record
        if self.check_move and mode in {"move", "in_place"}:
            for item in plan.items:
                self.check_move(item)
        self._library(plan, remember=plan.status == "ready")
        self.store.mark(plan_id, "applying", executing_job=job_id)
        if mode:
            staged = []
            for ordinal in range(len(plan.items)):
                if plan.operations.get(ordinal) == "applied":
                    continue
                operation = Transfer(self, plan, ordinal)
                self.store.mark(plan_id, "applying", ordinal)
                operation.stage()
                if mode == "in_place":
                    # Free all original names before publishing a swap or case-only rename.
                    staged.append(operation)
                else:
                    operation.publish()
                    self.store.mark(plan_id, "applied", ordinal)
            for operation in staged:
                operation.publish()
                self.store.mark(plan_id, "applied", operation.ordinal)
            if mode != "in_place":
                self.seed_identity(record)
            self.store.mark(plan_id, "applied")
            return self.store.plan(plan_id)
        for ordinal, item in enumerate(plan.items):
            operation, desired = self.inspect(plan, ordinal, item)
            state = plan.operations.get(ordinal)
            if desired:
                created = state == "applied" or state == "applying" and isinstance(operation, ConvertLink)
                self.store.mark(plan_id, "applied" if created else "preexisting", ordinal)
                continue
            if automatic and operation.safety != Safety.CREATE:
                raise AgentError("permission_denied", msg("fs_explicit_apply"))
            self.store.mark(plan_id, "applying", ordinal)
            if isinstance(operation, Link):
                operation = self.operation(plan, ordinal, item, create=True)
            created = operation.apply()
            self.files.source(item)
            if not operation.verify():
                raise AgentError("verification_failed", msg("fs_link_verification", target=item.target))
            if isinstance(operation, Link):
                if created is False:
                    self.store.mark(plan_id, "preexisting", ordinal)
                    continue
                target = operation.target
                info = target.lstat()
                self.store.remember(f"link:{plan_id}:{ordinal}", {
                    "parent": directory_id(target.parent), "entry": entry_id(info, target),
                    "links": info.st_nlink, "directory": entry_id(target.parent.lstat(), target.parent)})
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
                if link.mode == "in_place" or self.files.organized_link_matches(library, link) is None:
                    return "absent"
            else:
                source = None
                if link.mode == "move":
                    original = self.files.path(self.files.root(link.root), link.source)
                    if os.path.lexists(original):
                        return "uncertain"
                elif link.mode != "in_place":
                    source = self.files.source(link)
                if link.mode in TRANSFER_PERMISSIONS:
                    link = replace(link, fingerprint=tuple(item["target_fingerprint"]))
                if self.files.organized_link_matches(library, link, source):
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
        identity = ":".join(map(str, entry_id(info, link.target)))
        return {"path": path, "kind": kind, "identity": identity}

    def _rollback_entries(self, library, operation, state):
        conversion = isinstance(operation, ConvertLink)
        desired = operation.desired if conversion else operation
        entry = self._rollback_entry(library, desired, "restore" if conversion else "remove")
        entries = [entry] if entry else []
        if not entry and state is not None:
            original = operation.original.verify() if conversion else not os.path.lexists(desired.target)
            if not original or state not in {"applying", "reverting"}:
                raise AgentError("target_changed", msg("fs_rollback_target", target=desired.target))
        if conversion:
            recovery = operation.reverse.recovery if entry else operation.recovery
            temporary = self._rollback_entry(library, recovery, "recovery")
            if temporary:
                entries.append(temporary)
            elif os.path.lexists(recovery.target):
                raise AgentError("temporary_conflict", msg("fs_unexpected_recovery", target=recovery.target))
        return entries

    def _rollback_work(self, record, plan, superseded):
        if plan.status == "rolled_back":
            return
        retained = {seed_location(record["items"][i]) for i in superseded}
        for seed, proof, targets in self.rollback_seeds(record):
            if seed.target.relative_to(self.config.library) not in retained:
                yield None, None, (seed, proof, targets)
        for ordinal, state in sorted(plan.operations.items(), reverse=True):
            if state in {"applying", "applied", "reverting"} and ordinal not in superseded:
                yield ordinal, state, plan.items[ordinal]

    def _inspect_rollback(self, library, plan, ordinal, state, item):
        self._library(plan)
        if ordinal is None:
            operation, proof, targets = item
            self.files.path(library, operation.target.relative_to(library).as_posix())
            if seed_stamp(operation.target) != proof:
                return operation, []
            # Another batch or a manual addition can share this show's or film's NFO.
            try:
                if any(path not in targets and path.suffix.lower() in VIDEO
                       for path, _ in media_files(operation.target.parent)):
                    return operation, []
            except (OSError, AgentError):
                return operation, []
        else:
            if item.mode in TRANSFER_PERMISSIONS:
                operation = Transfer(self, plan, ordinal)
                return operation, operation.undo_entries(state)
            if plan.kind == "organization" and state == "applying":
                # Intent alone does not prove this plan created the link.
                return None, []
            if plan.kind == "organization":
                target = self.files.path(library, item.target)
                proof = self.store.recall(f"link:{plan.id}:{ordinal}")
                if proof and directory_id(target.parent) != proof.get("parent"):
                    raise AgentError("storage_unavailable", msg("fs_transfer_directory"))
                try:
                    info = target.lstat()
                except FileNotFoundError:
                    if state == "reverting" and (proof or target.parent.is_dir()):
                        return None, []
                else:
                    observed = entry_id(info, target)
                    if proof and observed != proof.get("entry"):
                        # Another link elsewhere changes ctime without touching this directory.
                        added_alias = (item.mode == "hardlink" and observed[:-1] == proof.get("entry", [])[:-1]
                                       and info.st_nlink > proof.get("links", info.st_nlink)
                                       and entry_id(target.parent.lstat(), target.parent) == proof.get("directory"))
                        if not added_alias:
                            raise AgentError("target_changed", msg("fs_rollback_target", target=item.target))
            operation = self.operation(plan, ordinal, item)
        return operation, self._rollback_entries(library, operation, state)

    def _confirmed_rollback_targets(self, plan, work, confirmation):
        if plan.status == "applying":
            # Closing a stale apply may finish an empty journal, but cannot remove a target.
            return {}
        confirmed = self.store.recall(confirmation)
        if confirmed is not None:
            return confirmed
        return {entry["path"]: entry for ordinal, state, _, operation, entries in work
                if state in {"applied", "reverting"} and isinstance(operation, Link) and operation.mode == "hardlink"
                and self.store.recall(f"link:{plan.id}:{ordinal}")
                for entry in entries}

    def rollback(self, plan_id, expected_digest=None, *, preview=False, job_id=None, resume=False):
        with self.store.lock():
            record = self.store.plan(plan_id)
            plan = self.link_plan(record)
            self.authorize(plan, rollback=True)
            if job_id is not None and (plan.executing_job != job_id or
                    self.store.job(job_id)["status"] in {"DRY_RUN", "CANCELLED"}):
                raise AgentError("invalid_state", msg("fs_rollback_owner"))
            library = self._library(plan)
            changed = AgentError("rollback_changed", msg("fs_rollback_changed"))
            if not valid_journal(plan.status, len(plan.items), plan.operations):
                raise changed
            try:
                superseded = self.store.later_link_targets(plan.id)
                if superseded and self._transfer_mode(plan):
                    raise changed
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
                    raise AgentError("plan_changed", msg("original_changed"))
                confirmed = self._confirmed_rollback_targets(plan, work, confirmation)
                if any(confirmed.get(entry["path"]) != entry for entry in targets):
                    raise changed
            elif digest != expected_digest:
                raise changed
            if plan.status == "rolled_back":
                return record

            def check(ordinal, state, item, entries):
                if ordinal is not None and plan.kind == "organization" and state != "applying":
                    if (item.mode not in TRANSFER_PERMISSIONS and not self.store.recall(f"link:{plan_id}:{ordinal}")
                            or ordinal in self.store.later_link_targets(plan_id)):
                        raise changed
                try:
                    _, current = self._inspect_rollback(library, plan, ordinal, state, item)
                except (AgentError, FileNotFoundError) as exc:
                    raise changed from exc
                if current != entries:
                    raise changed

            # Check the whole confirmed list before the first mutation, including absent targets.
            for ordinal, state, item, _, entries in work:
                check(ordinal, state, item, entries)
            if plan.executing_job and plan.kind == "organization":
                self.store.remember(confirmation, {entry["path"]: entry for entry in targets})
            self.store.mark(plan_id, "rolling_back")
            for ordinal in superseded:
                self.store.mark(plan_id, "preexisting", ordinal)
            for ordinal, state, item, operation, entries in work:
                if isinstance(operation, Transfer) and operation.mode == "in_place" and entries:
                    self.store.mark(plan_id, "reverting", ordinal)
                    check(ordinal, state, item, entries)
                    operation.stage_undo(entries[0])
            for ordinal, state, item, operation, entries in work:
                staged = isinstance(operation, Transfer) and operation.mode == "in_place"
                if ordinal is not None and entries and not staged:
                    self.store.mark(plan_id, "reverting", ordinal)
                check(ordinal, state, item, entries)
                if entries:
                    # As in v0.2, a separate program can replace a file between the final
                    # identity check and unlink/replace. The store lock serializes MediaAgent.
                    if isinstance(operation, Transfer):
                        if not staged:
                            operation.stage_undo(entries[0])
                        operation.undo(entries[0])
                    elif entries[0]["kind"] == "restore":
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
                    self._library(plan)
                    self.store.mark(plan_id, "reverted", ordinal)
            self._library(plan)
            self.store.mark(plan_id, "rolled_back")
            self.store.remember_many([], forget=[confirmation])
        return self.store.plan(plan_id)
