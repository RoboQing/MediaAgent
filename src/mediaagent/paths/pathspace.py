from dataclasses import dataclass
from pathlib import Path, PurePath, PureWindowsPath
import os
import re

from ..errors import AgentError
from ..i18n import msg
from .topology import absolute, mount_for
from .validation import source_relative


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", value):
        raise AgentError("invalid_arguments", msg("fs_identifier"))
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
                raise AgentError("configuration", msg("fs_qbit_source"))
            mapped = "/".join((*subfolder, *saved.relative_to(remote).parts, *relative))
            parts(mapped)
            matches.append((len(remote.parts), root, mapped))
    if not matches:
        raise AgentError("unmapped_download", msg("fs_qbit_mapping", instance=service.removeprefix("qbit.")))
    longest = max(row[0] for row in matches)
    chosen = [(root, path) for depth, root, path in matches if depth == longest]
    if len(chosen) != 1:
        raise AgentError("configuration", msg("fs_qbit_ambiguous"))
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
            raise AgentError("invalid_arguments", msg("fs_mount_count"))
        mounts = []
        for value in rows:
            if not isinstance(value, dict) or set(value) != {"service", "storage", "physical", "visible"}:
                raise AgentError("invalid_arguments", msg("fs_mount_fields"))
            mounts.append(Mount(identifier(value["storage"]), absolute(value["physical"]),
                                identifier(value["service"]), absolute(value["visible"])))
        return cls(mounts)

    @classmethod
    def configure(cls, value, local):
        if not isinstance(value, dict) or set(value) - {"storages", "roots"}:
            raise AgentError("configuration", msg("fs_space_fields"))
        storages = value.get("storages", {})
        roots = value.get("roots", {})
        if not isinstance(storages, dict) or not isinstance(roots, dict) or not storages or "library" not in roots:
            raise AgentError("configuration", msg("fs_space_root"))
        mounts = []
        bases = {}
        for name, storage in storages.items():
            identifier(name)
            if (not isinstance(storage, dict) or set(storage) - {"physical", "local", "views"}
                    or not isinstance(storage.get("local"), str) or not storage["local"]):
                raise AgentError("configuration", msg("fs_space_paths"))
            physical, base = absolute(storage.get("physical")), local(storage["local"])
            bases[name] = (base, physical)
            mounts.append(Mount(name, physical, "mediaagent", absolute(str(base))))
            views = storage.get("views", {})
            if not isinstance(views, dict):
                raise AgentError("configuration", msg("fs_space_views"))
            for service, view in views.items():
                if (identifier(service) == "mediaagent" or not isinstance(view, dict)
                        or set(view) - {"path", "visible"}):
                    raise AgentError("configuration", msg("fs_service_view"))
                mounts.append(Mount(name, physical.joinpath(*parts(view.get("path", "."))),
                                    service, absolute(view.get("visible"))))
        local_roots, coordinates = {}, {}
        for name, definition in roots.items():
            identifier(name)
            if not isinstance(definition, dict) or set(definition) - {"storage", "path", "marker"}:
                raise AgentError("configuration", msg("fs_space_storage"))
            storage_name = identifier(definition.get("storage"))
            if storage_name not in bases:
                raise AgentError("configuration", msg("fs_space_storage"))
            marker = definition.get("marker")
            if marker is not None and len(parts(marker)) != 1:
                raise AgentError("configuration", msg("fs_marker_filename"))
            base, physical = bases[storage_name]
            relative = parts(definition.get("path", "."))
            local_roots[name] = LocalRoot(base.joinpath(*relative), marker)
            coordinates[name] = (storage_name, physical.joinpath(*relative))
        space = cls(mounts, local_roots)
        for name, root in local_roots.items():
            if space._physical("mediaagent", absolute(str(root.path))) != {coordinates[name]}:
                raise AgentError("configuration", msg("fs_space_overlap", name=name))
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

    def source_location(self, root, path):
        """Local sources can be longer than the limit on external absolute paths."""
        local = Path(os.path.normpath(root / source_relative(path)))
        locations = self._physical("mediaagent", local)
        return next(iter(locations)) if len(locations) == 1 else None

    def source_views(self, location):
        return (path for _, path in self._projections([location], "mediaagent"))

    def _projections(self, coordinates, target):
        return [(len(mount.physical.parts), mount.visible.joinpath(*physical.relative_to(mount.physical).parts))
                for storage, physical in coordinates for mount in self.mounts
                if mount.service == target and mount.storage == storage and physical.is_relative_to(mount.physical)]

    @staticmethod
    def _preferred(options):
        depth = max((row[0] for row in options), default=-1)
        return {path for size, path in options if size == depth}

    def _translate(self, origin, path, target, required=False):
        coordinates = self._physical(origin, path)
        if len(coordinates) > 1:
            raise AgentError("configuration", msg("fs_multiple_locations", origin=origin))
        visible = self._preferred(self._projections(coordinates, target))
        if len(visible) > 1:
            raise AgentError("configuration", msg("fs_multiple_paths", target=target))
        if not visible and required:
            raise AgentError("configuration", msg("fs_unmapped_storage", target=target))
        return next(iter(visible), None)

    def has_view(self, service):
        return any(row.service == service for row in self.mounts)

    def may_access(self, service, path):
        """For destructive actions, treat ambiguous physical paths as potentially shared."""
        locations = self._physical("mediaagent", absolute(str(path)))
        return len(locations) != 1 or bool(self._projections(locations, service))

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

    def download_folder(self, service, save, roots, mappings):
        """Resolve a save folder with the same rules used for the files inside it."""
        name, relative = self.download_ref(service, save, "sample.mkv", roots, mappings)
        return name, Path(relative).parent

    def download_ref(self, service, save, filename, roots, legacy_mappings=()):
        relative = parts(filename.replace(chr(92), "/"))
        if not relative:
            raise AgentError("invalid_path", msg("fs_torrent_path"))
        saved = absolute(save)
        if self.has_view(service):
            try:
                local = self._translate(service, saved.joinpath(*relative), "mediaagent")
            except AgentError as exc:
                if exc.code != "configuration":
                    raise
                raise AgentError("unmapped_download", msg("fs_ambiguous_download")) from exc
            if local is None:
                raise AgentError("unmapped_download", msg("fs_missing_download"))
            matches = [(name, absolute(str(root))) for name, root in roots.items()
                       if local.is_relative_to(absolute(str(root)))]
            if len(matches) == 1:
                name, root = matches[0]
                return name, "/".join(parts(local.relative_to(root).as_posix()))
            raise AgentError("unmapped_download", msg("fs_outside_source"))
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
        if source_mount and target_mount and source_mount.get("hardlinks", True) and target_mount.get("hardlinks", True):
            hardlink = ("same_mount_requires_write_check" if source_mount["id"] == target_mount["id"]
                        else "different_mounts")
        relative = (Path(os.path.relpath(source, target.parent)).parts
                    if source.anchor.casefold() == target.anchor.casefold() else None)
        origin = self.locate("mediaagent", source)
        destination = self.locate("mediaagent", target)

        def layout(consumer, targets):
            if relative is None:
                return "unreachable_source"
            if len(destination) != 1 or len(origin) != 1:
                return "unverified"
            # Follow the relative link in the consumer's namespace. Its preferred
            # source alias may differ, and a nested bind can shadow the shared tree.
            reachable = False
            blocked = []
            for depth, visible in targets:
                actual = self.locate(consumer, visible)
                if len(actual) != 1:
                    return "unverified"
                if actual != destination:
                    # A more specific bind hides this library alias. No link starts here.
                    continue
                projected = _normalize(visible.parent.joinpath(*relative))
                reached = self.locate(consumer, projected)
                if len(reached) > 1:
                    return "unverified"
                accessible = reached == origin
                if not accessible and isinstance(projected, PureWindowsPath):
                    # Reverse translation can carry Windows casing into a POSIX coordinate.
                    # Compare the visible spelling, then rule out an overriding bind.
                    accessible = any(alias == projected and self.locate(consumer, alias) == origin
                                     for _, alias in self._projections(origin, consumer))
                if accessible:
                    reachable = True
                else:
                    blocked.append((depth, visible))
            # Conflicting results or equally preferred failing views are inconclusive.
            if reachable and not blocked:
                return "same_layout"
            if not reachable and len(self._preferred(blocked)) == 1:
                return "unreachable_source"
            return "unverified"

        views = {}
        for consumer in consumers:
            targets = self._projections(destination, consumer)
            if targets:
                views[consumer] = layout(consumer, targets)
        return {"hardlink": hardlink, "symlink_in_consumer": "unverified" if not views else views}


def _normalize(path):
    components = []
    for part in path.parts[1:]:
        if part == ".." and components:
            components.pop()
        elif part != "..":
            components.append(part)
    return type(path)(path.anchor).joinpath(*components)
