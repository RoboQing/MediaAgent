"""Placement choices and explicitly selected, same-directory library renames."""

import hashlib
import os
import shutil

from ..capabilities import capability
from ..config.libraries import owner_for
from ..config.settings import PLACEMENT_PERMISSIONS
from ..domain import LinkPlan, OrganizationBody
from ..errors import AgentError
from ..i18n import msg
from ..library.files import readable_stat
from ..paths import topology
from ..paths.validation import relative
from ..store.store import encode


class PlacementService:
    def _download_source(self, root, path):
        for name, settings in self.config.data.get("qbittorrent", {}).items():
            if any(row["source"] == root for row in settings.get("mappings", ())):
                return True
            view = "qbit." + name
            space = self.config.path_space
            if space.has_view(view) and space.may_access(view, self.config.roots[root] / path):
                return True
        return False

    def _check_move(self, item):
        if item.mode == "in_place":
            self.config.require("organize_in_place")
            if item.root != "library" or not owner_for(item.source, self.config.layout["libraries"]):
                raise AgentError("unsafe_path", msg("rename_library_only"))
            return
        self.config.require("move_files")
        if item.root not in self.config.roots or self._download_source(item.root, item.source):
            raise AgentError("permission_denied", msg("move_download"))

    @capability("read")
    def placement_options(self, root: str | None = None, path: str | None = None):
        """Report storage constraints separately from operator permissions."""
        if root is None:
            root = next(iter(self.config.roots), None)
        if root is not None and root not in self.config.roots:
            raise AgentError("invalid_arguments", msg("placement_source"))
        reasons = {}
        try:
            if not root:
                raise AgentError("configuration", msg("placement_source"))
            self.files.verify_source(root)
            source = self.files.root(root)
            library = self.files.root("library")
            if path is not None:
                source = self.files.file(source, path)
                info = readable_stat(source)
            else:
                info = source.stat()
            if not os.access(library, os.W_OK | os.X_OK):
                raise AgentError("storage_unavailable", msg("placement_unavailable"))
            mounts = topology.local_mounts()
            other = info.st_dev != library.stat().st_dev or topology.different_mounts(source, library, mounts)
            if other:
                reasons["hardlink"] = msg("placement_mount")
            elif not topology.supports_hardlinks(source, library):
                reasons["hardlink"] = msg("placement_unavailable")
            if source.anchor.casefold() != library.anchor.casefold():
                reasons["symlink"] = msg("placement_unavailable")
            if path is not None and shutil.disk_usage(library).free < info.st_size:
                reasons["copy"] = msg("placement_space")
                if other:
                    reasons["move"] = msg("placement_space")
            if self._download_source(root, path or "") or path is not None and info.st_nlink != 1:
                reasons["move"] = msg("move_download")
            elif not os.access(source.parent if path else source, os.W_OK | os.X_OK):
                reasons["move"] = msg("placement_readonly")
        except (AgentError, OSError) as exc:
            reason = str(exc) if isinstance(exc, AgentError) else msg("placement_unavailable")
            reasons = dict.fromkeys(PLACEMENT_PERMISSIONS, reason)
        options = [{"mode": mode, "available": mode not in reasons, "reason": reasons.get(mode, ""),
                    "permission": permission, "permitted": self.config.mode != "consult"
                    and self.config.permissions.get(permission, False)}
                   for mode, permission in PLACEMENT_PERMISSIONS.items()]
        return {"root": root, "path": path, "options": options}

    def _rename_plan(self, files):
        if not isinstance(files, list) or not 1 <= len(files) <= 100:
            raise AgentError("invalid_arguments", msg("rename_files"))
        items, sources, targets = [], set(), set()
        for row in files:
            if not isinstance(row, dict) or set(row) != {"source", "target"}:
                raise AgentError("invalid_arguments", msg("rename_files"))
            source, name = relative(row["source"]), relative(row["target"])
            if len(name.parts) != 1 or source.name.startswith(".") or name.name.startswith("."):
                raise AgentError("invalid_arguments", msg("rename_files"))
            target = source.with_name(name.name).as_posix()
            owner = owner_for(row["source"], self.config.layout["libraries"])
            if not owner:
                raise AgentError("unsafe_path", msg("rename_library_only"))
            if (target == row["source"] or target.casefold() in targets or row["source"].casefold() in sources):
                raise AgentError("invalid_arguments", msg("rename_duplicate"))
            sources.add(row["source"].casefold())
            targets.add(target.casefold())
            items.append(self.files.item("library", row["source"], target, "in_place", library=owner["name"]))
        body = OrganizationBody(self.config.policy_version, self.config.storage_version)
        plan = LinkPlan("", "organization", "ready", body, tuple(items), {})
        result = self.executor.validate(plan, preview=True)
        if not result["valid"]:
            raise AgentError("target_conflict", msg("rename_duplicate"))
        return body.record(items)

    @capability("read", files={"minItems": 1, "maxItems": 100})
    def preview_renames(self, files: list[dict]):
        """Preview the selected library files, including any explicitly listed sidecars."""
        try:
            plan = self._rename_plan(files)
        except OSError:
            raise AgentError("storage_unavailable", msg("placement_unavailable")) from None
        return {"items": plan["items"], "digest": hashlib.sha256(encode(plan).encode()).hexdigest()}

    @capability("mutate", files={"minItems": 1, "maxItems": 100})
    def apply_renames(self, files: list[dict], expected_digest: str):
        """Recheck reviewed names and file identities under the executor lock."""
        with self.store.lock("worker"), self.store.lock():
            self.executor.check_configuration()
            self.config.require("organize_in_place")
            try:
                plan = self._rename_plan(files)
            except OSError:
                raise AgentError("plan_changed", msg("plan_changed")) from None
            if hashlib.sha256(encode(plan).encode()).hexdigest() != expected_digest:
                raise AgentError("plan_changed", msg("plan_changed"))
            saved = self.store.save_plan("organization", plan, renew_applied=True)
            return self.executor.apply_locked(saved["id"])
