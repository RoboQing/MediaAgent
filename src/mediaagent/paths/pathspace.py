from dataclasses import dataclass
from pathlib import Path, PurePath
import os
import re

from ..errors import AgentError
from .topology import absolute, mount_for
from .validation import source_relative


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", value):
        raise AgentError("invalid_arguments", "Expected a storage, root, or service identifier")
    return value


def parts(value):
    if value in ("", "."):
        return ()
    return source_relative(value).parts


def mapped_download_ref(service, saved, relative, roots, mappings):
    """Resolve a validated sample against (absolute prefix, source, local subfolder) routes."""
    matches = []
    for remote, root, subfolder in mappings:
        if saved.is_relative_to(remote):
            if root not in roots:
                raise AgentError("configuration", "Unknown qBittorrent source root")
            mapped = "/".join((*subfolder, *saved.relative_to(remote).parts, *relative))
            parts(mapped)
            matches.append((len(remote.parts), root, mapped))
    if not matches:
        raise AgentError("unmapped_download", f"No source mapping for qBittorrent instance: {service.removeprefix('qbit.')}")
    longest = max(row[0] for row in matches)
    chosen = [(root, path) for depth, root, path in matches if depth == longest]
    if len(chosen) != 1:
        raise AgentError("configuration", "Ambiguous qBittorrent root mapping")
    return chosen[0]


@dataclass(frozen=True)
class Mount:
    storage: str
    physical: PurePath
    service: str
    visible: PurePath


@dataclass(frozen=True)
class LocalRoot:
    path: Path
    marker: str | None = None


class PathSpace:
    """Translate through a storage identity, using the most specific view of each path."""

    def __init__(self, mounts=(), roots=None):
        self.mounts = tuple(mounts)
        self.roots = roots or {}

    @classmethod
    def declared(cls, rows):
        if not isinstance(rows, list) or len(rows) > 100:
            raise AgentError("invalid_arguments", "Expected at most 100 paths from trusted mount evidence")
        mounts = []
        for value in rows:
            if not isinstance(value, dict) or set(value) != {"service", "storage", "physical", "visible"}:
                raise AgentError("invalid_arguments", "Mount evidence requires service, storage, physical and visible")
            mounts.append(Mount(identifier(value["storage"]), absolute(value["physical"]),
                                identifier(value["service"]), absolute(value["visible"])))
        return cls(mounts)

    @classmethod
    def configure(cls, value, local):
        if not isinstance(value, dict) or set(value) - {"storages", "roots"}:
            raise AgentError("configuration", "PathSpace requires storages and roots")
        storages = value.get("storages", {})
        roots = value.get("roots", {})
        if not isinstance(storages, dict) or not isinstance(roots, dict) or not storages or "library" not in roots:
            raise AgentError("configuration", "PathSpace requires a storage and a library root")
        mounts = []
        bases = {}
        for name, storage in storages.items():
            identifier(name)
            if (not isinstance(storage, dict) or set(storage) - {"physical", "local", "views"}
                    or not isinstance(storage.get("local"), str) or not storage["local"]):
                raise AgentError("configuration", "Each PathSpace storage needs a physical and local path")
            physical, base = absolute(storage.get("physical")), local(storage["local"])
            bases[name] = (base, physical)
            mounts.append(Mount(name, physical, "mediaagent", absolute(str(base))))
            views = storage.get("views", {})
            if not isinstance(views, dict):
                raise AgentError("configuration", "PathSpace views must be a table")
            for service, view in views.items():
                if (identifier(service) == "mediaagent" or not isinstance(view, dict)
                        or set(view) - {"path", "visible"}):
                    raise AgentError("configuration", "Service views need a visible path and an optional storage-relative path")
                mounts.append(Mount(name, physical.joinpath(*parts(view.get("path", "."))),
                                    service, absolute(view.get("visible"))))
        local_roots, coordinates = {}, {}
        for name, definition in roots.items():
            identifier(name)
            if not isinstance(definition, dict) or set(definition) - {"storage", "path", "marker"}:
                raise AgentError("configuration", "The root must name a PathSpace storage")
            storage_name = identifier(definition.get("storage"))
            if storage_name not in bases:
                raise AgentError("configuration", "The root must name a PathSpace storage")
            marker = definition.get("marker")
            if marker is not None and len(parts(marker)) != 1:
                raise AgentError("configuration", "The online marker must be a single relative filename")
            base, physical = bases[storage_name]
            relative = parts(definition.get("path", "."))
            local_roots[name] = LocalRoot(base.joinpath(*relative), marker)
            coordinates[name] = (storage_name, physical.joinpath(*relative))
        space = cls(mounts, local_roots)
        for name, root in local_roots.items():
            if space._physical("mediaagent", absolute(str(root.path))) != {coordinates[name]}:
                raise AgentError("configuration", f"PathSpace root {name} overlaps an incompatible local view")
        return space

    def _physical(self, service, path):
        options = [(len(mount.visible.parts), mount.storage,
                    mount.physical.joinpath(*path.relative_to(mount.visible).parts))
                   for mount in self.mounts if mount.service == service and path.is_relative_to(mount.visible)]
        depth = max((row[0] for row in options), default=-1)
        return {(storage, physical) for size, storage, physical in options if size == depth}

    def locate(self, service, path):
        """The storage locations a path seen by a service maps to, from its most specific views."""
        return sorted(self._physical(service, absolute(str(path))), key=str)

    def _translate(self, origin, path, target, required=False):
        coordinates = self._physical(origin, path)
        if len(coordinates) > 1:
            raise AgentError("configuration", f"Path maps to multiple storage locations for {origin}")
        options = [(len(mount.physical.parts), mount.visible.joinpath(*physical.relative_to(mount.physical).parts))
                   for storage, physical in coordinates for mount in self.mounts
                   if mount.service == target and mount.storage == storage and physical.is_relative_to(mount.physical)]
        depth = max((row[0] for row in options), default=-1)
        visible = {path for size, path in options if size == depth}
        if len(visible) > 1:
            raise AgentError("configuration", f"Multiple {target} paths match the same storage location")
        if not visible and required:
            raise AgentError("configuration", f"No {target} view covers this storage location")
        return next(iter(visible), None)

    def has_view(self, service):
        return any(row.service == service for row in self.mounts)

    def to_service(self, service, path):
        return self._translate("mediaagent", absolute(str(path)), service, required=True)

    def from_service(self, service, path):
        return self._translate(service, absolute(str(path)), "mediaagent", required=True)

    def candidates(self, path):
        local = absolute(str(path))
        options = {(mount.service, str(mount.visible.joinpath(*physical.relative_to(mount.physical).parts)), storage)
                   for storage, physical in self._physical("mediaagent", local)
                   for mount in self.mounts if mount.storage == storage and physical.is_relative_to(mount.physical)}
        return [{"service": service, "visible_path": visible, "storage": storage, "evidence": "declared_mounts"}
                for service, visible, storage in sorted(options)]

    def evidence(self):
        return [{"service": item.service, "storage": item.storage, "physical": str(item.physical),
                 "visible": str(item.visible)} for item in self.mounts]

    def download_ref(self, service, save, filename, roots, legacy_mappings=()):
        relative = parts(filename.replace(chr(92), "/"))
        if not relative:
            raise AgentError("invalid_path", "Expected a torrent file path")
        saved = absolute(save)
        if self.has_view(service):
            local = self.from_service(service, saved.joinpath(*relative))
            matches = [(name, absolute(str(root))) for name, root in roots.items()
                       if local.is_relative_to(absolute(str(root)))]
            if len(matches) == 1:
                name, root = matches[0]
                return name, "/".join(parts(local.relative_to(root).as_posix()))
            raise AgentError("unmapped_download", "Downloader file is outside a configured source root")
        mappings = ((absolute(row["remote"]), row["source"], parts(row.get("subfolder", ""))) for row in legacy_mappings)
        return mapped_download_ref(service, saved, relative, roots, mappings)

    def library_path(self, service, library, target, legacy_root=None):
        local = absolute(str(library)).joinpath(*parts(target))
        if self.has_view(service):
            return self.to_service(service, local)
        return absolute(legacy_root or str(library)).joinpath(*parts(target))

    def link_feasibility(self, source, target, consumers=("tmm", "plex")):
        source, target = Path(source), Path(target)
        source_mount, target_mount = mount_for(source), mount_for(target)
        hardlink = "unverified"
        if source_mount and target_mount:
            hardlink = ("same_mount_requires_write_check" if source_mount["id"] == target_mount["id"]
                        else "different_mounts")
        relative = os.path.relpath(source, target.parent)
        views = {}
        for consumer in consumers:
            visible_target = self._translate("mediaagent", absolute(str(target)), consumer)
            visible_source = self._translate("mediaagent", absolute(str(source)), consumer)
            if visible_target is None:
                continue
            projected = visible_target.parent.joinpath(*Path(relative).parts)
            normalized = _normalize(projected)
            views[consumer] = "same_layout" if normalized == visible_source else "unreachable_source"
        return {"hardlink": hardlink, "symlink_in_consumer": "unverified" if not views else views}


def _normalize(path):
    components = []
    for part in path.parts[1:]:
        if part == ".." and components:
            components.pop()
        elif part != "..":
            components.append(part)
    return type(path)(path.anchor).joinpath(*components)
