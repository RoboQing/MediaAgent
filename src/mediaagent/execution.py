import os
import stat
from pathlib import Path

from .adapters import seed_nfo
from .config import AgentError
from .domain import LinkItem, LinkPlan
from .duplicates import validate_additions
from .files import VIDEO, fingerprint
from .subtitles import TEXT, language as subtitle_language
from .operations import ConvertLink, Link, Safety, WriteSidecar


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
        configured = self.config.data.get("library", {}).get("seed_nfo")
        return bool(self.config.data.get("tmm")) if configured is None else configured is True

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

    def remove_seeds(self, plan):
        if plan["kind"] != "organization":
            return
        library = self.files.root("library")
        for item in plan["items"]:
            location = seed_location(item)
            if location is None:
                continue
            path = self.files.path(library, location.as_posix())
            if self.store.recall(f"seed:{plan['id']}:{location.as_posix()}"):
                expected = seed_nfo(item["type"], item["tmdb_id"], item["title"], item["year"])
                WriteSidecar(path, expected).rollback()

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
        if (self.store.recall("setup:active") or {}) != getattr(self.config, "active_setup", {}):
            raise AgentError("configuration_changed", "Reload configuration before executing")

    def copy_subtitles(self, entries):
        self.config.require("copy_subtitles")
        if not isinstance(entries, list) or not 1 <= len(entries) <= 500:
            raise AgentError("invalid_arguments", "Supply between one and 500 subtitle files")
        with self.store.lock():
            self.check_configuration()
            library = self.files.root("library")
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
                if os.path.lexists(target):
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
            return counts

    @staticmethod
    def link_plan(value):
        if isinstance(value, LinkPlan):
            return value
        if value["kind"] not in {"migration", "organization"}:
            raise AgentError("invalid_state", "Expected a link plan")
        return LinkPlan.from_record(value)

    def operation(self, plan, ordinal, item, create=False):
        source = self.files.source(item)
        target = self.files.path(self.files.root("library"), item.target, create=create)
        desired = Link(source, target, item.mode)
        if plan.kind == "organization":
            return desired
        original_mode = item.details.get("previous_mode", "hardlink")
        original = Link(source, target, original_mode, item.details.get("previous_link"))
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

    def validate(self, plan, preview=False, full_scan=False):
        plan = self.link_plan(plan)
        if plan.status in {"rolling_back", "rolled_back"}:
            raise AgentError("invalid_state", "Plan is already being rolled back")
        keys = set()
        videos, additions = [], []
        conflicts = {}
        library = self.files.root("library") if plan.items else None
        for ordinal, item in enumerate(plan.items):
            key = item.target.casefold()
            if key in keys:
                raise AgentError("target_conflict", "Multiple sources map to the same target")
            keys.add(key)
            try:
                operation, desired = self.inspect(plan, ordinal, item)
                target = operation.desired.target if isinstance(operation, ConvertLink) else operation.target
            except AgentError as exc:
                if not preview or plan.kind != "organization" or exc.code != "target_conflict":
                    raise
                conflicts[item.target] = [item.target]
                continue
            if plan.kind == "organization" and target.suffix.lower() in VIDEO:
                videos.append((item.record(), target))
                if not desired:
                    additions.append((item.record(), target))
        for key in keys:
            parts = key.split("/")
            if any("/".join(parts[:index]) in keys for index in range(1, len(parts))):
                raise AgentError("target_conflict", "One target is another target's parent")
        for target, paths in validate_additions(library, videos, additions, self.store, full_scan).items():
            conflicts[target.relative_to(library).as_posix()] = sorted(path.relative_to(library).as_posix() for path in paths)
        if conflicts and not preview:
            target, paths = next(iter(conflicts.items()))
            raise AgentError("duplicate_media", f"{target} conflicts with {', '.join(paths)}")
        return {"id": plan.id, "valid": not conflicts, "items": len(keys), "conflicts": conflicts}

    def apply(self, plan_id, automatic=False):
        with self.store.lock():
            record = self.store.plan(plan_id)
            plan = self.link_plan(record)
            self.authorize(plan)
            if automatic and (self.config.mode not in {"managed", "autonomous"}
                              or plan.kind == "migration"):
                raise AgentError("permission_denied", "Explicit apply is required")
            self.validate(plan)
            self.store.mark(plan_id, "applying")
            for ordinal, item in enumerate(plan.items):
                operation, desired = self.inspect(plan, ordinal, item)
                state = plan.operations.get(ordinal)
                if desired:
                    self.store.mark(plan_id, "applied" if state in {"applying", "applied"}
                                    else "preexisting", ordinal)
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

    def rollback(self, plan_id):
        with self.store.lock():
            record = self.store.plan(plan_id)
            plan = self.link_plan(record)
            self.authorize(plan, rollback=True)
            work = []
            for ordinal, state in sorted(plan.operations.items(), reverse=True):
                if state not in {"applying", "applied", "reverting"}:
                    continue
                item = plan.items[ordinal]
                operation = self.operation(plan, ordinal, item)
                original = (operation.original.verify() if isinstance(operation, ConvertLink)
                            else not os.path.lexists(operation.target))
                if not operation.verify() and not (original and state in {"applying", "reverting"}):
                    raise AgentError("target_changed", f"Cannot roll back changed target: {item.target}")
                work.append((ordinal, operation))
            self.store.mark(plan_id, "rolling_back")
            self.remove_seeds(record)
            for ordinal, operation in work:
                self.store.mark(plan_id, "reverting", ordinal)
                operation.rollback()
                self.store.mark(plan_id, "reverted", ordinal)
            self.store.mark(plan_id, "rolled_back")
        return self.store.plan(plan_id)
