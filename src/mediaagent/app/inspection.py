"""Storage browsing and checks for local roots and declared service paths."""

import hashlib
import os
import shutil
import time
from pathlib import Path

from ..i18n import msg
from ..capabilities import capability
from ..config import AgentError
from ..config.file_service import CALL_AUDIENCE
from ..config.libraries import library_layout
from ..domain import VIDEO
from ..integrations.http import secret_directory
from ..paths.directories import open_directory
from ..paths.pathspace import PathSpace
from ..paths.topology import absolute, local_mounts, mount_for, sample_signature
from ..paths.validation import relative
from ..store.store import encode


TIME_LIMIT = 10
PROBE_ERRORS = (AgentError, OSError, ValueError, TypeError, KeyError)


def subject_id(name, location):
    return hashlib.sha256(encode([name, location]).encode()).hexdigest()


def mount_candidates(config, mounts=None):
    reserved = [Path(p) for p in ("/dev", "/proc", "/sys", "/etc", "/run", "/tmp", "/usr", "/boot")]
    reserved.extend((config.filename.parent, config.state, secret_directory()))
    return [row for row in (local_mounts() if mounts is None else mounts) if
        (path := Path(row["path"])) != Path("/") and not any(
            path == p or p in path.parents or path in p.parents for p in reserved) and os.path.isdir(path)]


# Kernel interfaces can be mounted at arbitrary paths inside a media share.
SPECIAL_FILESYSTEMS = frozenset("""
    proc sysfs devtmpfs devpts cgroup cgroup2 securityfs debugfs tracefs configfs
    pstore efivarfs bpf fusectl mqueue hugetlbfs rpc_pipefs binfmt_misc autofs
    nsfs selinuxfs smackfs resctrl functionfs usbfs
""".split())
FOLDER_LIMIT = 200
ENTRY_LIMIT = 1000
PREVIEW_LIMIT = 5


DOWNLOAD_NAMES = {"download", "downloads", "下载", "下載", "torrents"}
MEDIA_NAMES = {"media", "library", "媒体库", "媒體庫"}


def download_tree(path, sources):
    return path.name.casefold() in DOWNLOAD_NAMES or any(
        path.is_relative_to(source) or source.is_relative_to(path) for source in sources)


def guide_libraries(config, root, folders, occupied, language):
    if root.name.casefold() in DOWNLOAD_NAMES:
        return []
    layout = config.layout
    configured = ("libraries" in config.data.get("library", {}) or config.data.get("destinations"))
    keep = configured and (config.library or layout != library_layout({}))
    rows = list(layout["libraries"]) if keep else []
    names = {row["name"] for row in rows}
    paths = {row["folder"].casefold() for row in rows}

    def append(name, folder, kind):
        base = name
        index = 1
        while name in names:
            index += 1
            name = f"{base} ({index})"
        rows.append({"name": name, "folder": folder, "type": kind})
        names.add(name)
        paths.add(folder.casefold())

    for row in folders:
        path = row["folder"].casefold()
        if not any(path == existing or existing.startswith(path + "/") for existing in paths):
            append(row["name"], row["folder"], row["type"])
    for kind, chinese, english in (("movie", "电影", "Movies"), ("tv", "电视剧", "TV Shows")):
        if not any(row["type"] == kind for row in rows):
            base = chinese if language.startswith("zh") else english
            folder = base
            index = 1
            while folder.casefold() in paths or folder.casefold() in occupied:
                index += 1
                folder = f"{base} ({index})"
            if not download_tree(root / folder, config.roots.values()):
                append(folder, folder, kind)
    return rows


def classify_library(folder, blocked, deadline=None):
    """Count works one level down without following redirected directories."""
    from ..library.duplicates import EPISODE, YEAR, season_number
    counts = {"movie": 0, "tv": 0}
    truncated = False
    contains_download = False

    def children(path):
        nonlocal truncated, contains_download
        with open_directory(path) as directory, os.scandir(directory) as entries:
            for index, entry in enumerate(entries):
                if index >= ENTRY_LIMIT or deadline is not None and time.monotonic() >= deadline:
                    truncated = True
                    return
                child = path / entry.name
                if entry.name.startswith(".") or child in blocked:
                    continue
                is_folder = entry.is_dir(follow_symlinks=False)
                if is_folder and entry.name.casefold() in DOWNLOAD_NAMES:
                    contains_download = True
                    continue
                yield child, is_folder

    for child, directory in children(folder):
        if directory:
            movie = show = False
            for file, nested in children(child):
                if nested:
                    show |= season_number(file.name) is not None
                elif file.suffix.lower() in VIDEO:
                    show |= bool(EPISODE.search(file.stem))
                    movie |= bool(YEAR.match(child.name))
            if show or movie:
                counts["tv" if show else "movie"] += 1
        elif child.suffix.lower() in VIDEO:
            counts["tv" if EPISODE.search(child.stem) else "movie"] += 1
    series = folder.name.casefold() in {"tv", "tv shows", "剧集", "电视剧", "anime", "动画", "动漫"}
    kind = "tv" if counts["tv"] > counts["movie"] or counts["tv"] == counts["movie"] and series else "movie"
    return {"name": folder.name, "folder": folder.name, "type": kind, "counts": counts, "truncated": truncated,
            "contains_download": contains_download}


def folder_access(path):
    readable = os.access(path, os.R_OK | os.X_OK)
    return {"path": str(path), "readable": readable, "writable": readable and os.access(path, os.W_OK)}


def link_checks(space, source, library, consumers=("tmm", "plex")):
    """Project a relative link between validated directories without creating a sample."""
    if source is None or library is None:
        return {"hardlink": "unverified", "symlink_in_consumer": "unverified"}
    return space.link_feasibility(Path(source) / "sample.mkv", Path(library) / "sample.mkv", consumers)


class InspectionService:
    """Inspect configured storage and verify shared paths."""

    @capability("read")
    def browse_storage(self, path: str | None = None):
        """List visible storage roots or preview the immediate children of one directory."""
        mounts = local_mounts()
        detected = {Path(row["path"]) for row in mount_candidates(self.config, mounts)}
        candidates = detected.union(self.config.roots.values())
        if self.config.library:
            candidates.add(self.config.library)
        blocked = {Path(row["path"]) for row in mounts if row.get("filesystem") in SPECIAL_FILESYSTEMS}
        blocked.update(map(Path, ("/dev", "/proc", "/sys")))
        blocked.update((self.config.state, secret_directory()))
        # A configured folder can start on the host filesystem. It cannot grant access to
        # a mount at or below that folder which candidate detection excluded.
        for row in mounts:
            mount = Path(row["path"])
            if mount not in detected and any(mount.is_relative_to(root) for root in candidates):
                blocked.add(mount)

        def allowed(folder):
            return folder != Path(folder.anchor) and not any(folder.is_relative_to(p) for p in blocked)

        def visible_child(folder, entry):
            return allowed(folder / entry.name) and not entry.is_symlink()

        def may_have_writable_child(root):
            try:
                with open_directory(root) as directory, os.scandir(directory) as entries:
                    for index, entry in enumerate(entries):
                        if index >= ENTRY_LIMIT:
                            return True  # An incomplete scan cannot justify a Compose repair.
                        if (visible_child(root, entry) and entry.is_dir(follow_symlinks=False)
                                and folder_access(root / entry.name)["writable"]):
                            return True
            except OSError:
                pass
            return False

        roots = sorted(p for p in candidates if allowed(p) and ".." not in p.parts)
        if path is None:
            folders = []
            for root in roots[:FOLDER_LIMIT]:
                try:
                    with open_directory(root):
                        folders.append(folder_access(root))
                except OSError:
                    folders.append({"path": str(root), "readable": False, "writable": False})
            truncated = len(roots) > FOLDER_LIMIT
            needs_mount = (not truncated and not any(row["writable"] for row in folders)
                           and not any(may_have_writable_child(Path(row["path"])) for row in folders if row["readable"]))
            writable = [Path(row["path"]) for row in folders if row["writable"]
                        and Path(row["path"]) not in self.config.roots.values()]
            media = [p for p in writable if p.name.casefold() in MEDIA_NAMES and not download_tree(p, self.config.roots.values())]
            recommendation = media[0] if len(media) == 1 else None
            if len(writable) == 1 and not self.config.library:
                parent = writable[0]
                listing = self.browse_storage(str(parent))
                children = [Path(row["path"]) for row in listing["folders"]]
                downloads = any(download_tree(p, self.config.roots.values()) for p in children)
                if downloads or download_tree(parent, self.config.roots.values()):
                    media = [Path(row["path"]) for row in listing["folders"] if row["writable"]
                             and Path(row["path"]).name.casefold() in MEDIA_NAMES
                             and not download_tree(Path(row["path"]), self.config.roots.values())]
                    recommendation = media[0] if len(media) == 1 else None
                elif not listing["truncated"]:
                    recommendation = parent
            return {"path": None, "folders": folders, "truncated": truncated, "needs_writable_mount": needs_mount,
                    "recommended_library": str(recommendation) if recommendation and not truncated else None}

        folder = Path(path)
        if (not folder.is_absolute() or ".." in folder.parts or not allowed(folder)
                or not any(folder.is_relative_to(root) for root in roots)):
            raise AgentError("invalid_path", msg("select_mounted_folder"))
        folders, examples = [], []
        count, truncated = 0, False
        try:
            with open_directory(folder) as directory, os.scandir(directory) as entries:
                for index, entry in enumerate(entries):
                    if index >= ENTRY_LIMIT:
                        truncated = True
                        break
                    child = folder / entry.name
                    if not visible_child(folder, entry):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if len(folders) < FOLDER_LIMIT:
                            folders.append(folder_access(child))
                        else:
                            truncated = True
                    elif child.suffix.lower() in VIDEO and entry.is_file(follow_symlinks=False):
                        count += 1
                        if len(examples) < PREVIEW_LIMIT:
                            examples.append(entry.name)
        except (OSError, ValueError):
            raise AgentError("storage_unavailable", msg("open_folder")) from None
        return {**folder_access(folder), "folders": sorted(folders, key=lambda row: row["path"]),
                "video_count": count, "examples": sorted(examples), "truncated": truncated}

    @capability("read")
    def inspect_library_folders(self, path: str, links_only: bool = False, language: str | None = None):
        listing = self.browse_storage(path)
        root = Path(path)
        blocked = {Path(row["path"]) for row in local_mounts()} | {self.config.state, secret_directory()}
        rows = []
        deadline = time.monotonic() + TIME_LIMIT
        for item in [] if links_only else listing["folders"]:
            if time.monotonic() >= deadline:
                listing["truncated"] = True
                break
            child = Path(item["path"])
            if child.name.startswith(".") or not item["readable"] or download_tree(child, self.config.roots.values()):
                continue
            try:
                row = classify_library(child, blocked, deadline)
                if not row["contains_download"]:
                    rows.append(row)
            except (FileNotFoundError, PermissionError, NotADirectoryError):
                continue
        counts = {row["folder"]: row["counts"] for row in rows}
        partial = [row["folder"] for row in rows if row["truncated"]]
        if not links_only and root == self.config.library:
            for library in self.config.layout["libraries"]:
                folder = library["folder"]
                if "/" not in folder or time.monotonic() >= deadline:
                    continue
                child = root / folder
                try:
                    self.browse_storage(str(child))
                    result = classify_library(child, blocked, deadline)
                    counts[folder] = result["counts"]
                    if result["truncated"]:
                        partial.append(folder)
                except (AgentError, OSError):
                    continue
        checks = {}
        for name, source in self.config.roots.items():
            try:
                online = self.files.root(name)
            except AgentError:
                online = None
            checks[name] = {"source": str(source), **link_checks(self.config.path_space, online, root)}
        occupied = {Path(item["path"]).name.casefold() for item in listing["folders"]}
        suggestions = [] if links_only else guide_libraries(self.config, root, rows, occupied, language or self.config.language)
        defaults = {}
        for row in suggestions:
            kind, name = row["type"], row["name"]
            if kind not in defaults or self.config.library and self.config.layout["defaults"][kind] == name:
                defaults[kind] = name
        return {"path": path, "folders": rows, "counts": counts, "truncated": listing["truncated"], "link_checks": checks,
                "partial_counts": partial, "suggestions": suggestions, "defaults": defaults}

    @capability('read', audiences=('mcp', 'chat', 'goal'))
    def list_sources(self):
        return [{"id": key} for key in self.config.roots]

    @capability('read', audiences=('mcp', 'chat', 'planner'))
    def storage_status(self):
        result = {}
        for key in ["library", *self.config.roots]:
            try:
                root = self.files.root(key)
                result[key] = {"online": True, "status": "online", "free_bytes": shutil.disk_usage(root).free}
            except (AgentError, OSError) as exc:
                status = "not_configured" if key == "library" and self.config.library is None else "offline"
                result[key] = {"online": False, "status": status, "reason": getattr(exc, "code", "storage_unavailable")}
        return result

    def _path_inspection(self):
        """The configured path space extended with operator-supplied mount evidence."""
        evidence = self.config.data.get("path_evidence", {}).get("mounts", [])
        return PathSpace((*self.config.path_space.mounts, *PathSpace.declared(evidence).mounts))

    @capability('read', audiences=('mcp', 'chat'))
    def inspect_paths(self):
        """Suggest translations using operator-supplied evidence and the current mount namespace."""
        space = self.config.path_space
        inspection = self._path_inspection()
        result = {"roots": {}, "link_checks": {}, "declared_mounts": inspection.evidence()}
        if CALL_AUDIENCE.get() in {"web", "operator"}:
            result["mount_candidates"] = mount_candidates(self.config)
        for name in [*self.config.roots, *(["library"] if self.config.library else [])]:
            try:
                root = self.files.root(name)
            except AgentError as exc:
                result["roots"][name] = {"error": exc.code}
                continue
            candidates = inspection.candidates(root)
            for candidate in candidates:
                key = hashlib.sha256(encode([name, str(root), candidate]).encode()).hexdigest()
                receipt = self.store.recall(f"path_sample:{key}")
                if receipt:
                    candidate["path_sample"] = receipt
            result["roots"][name] = {"local": str(root), "mount": mount_for(root), "candidates": candidates}
        library = result["roots"].get("library")
        if library:
            for name in self.config.roots:
                source = result["roots"][name]
                result["link_checks"][name] = link_checks(space, source.get("local"), library.get("local"))
        return result

    def _resolve_sample(self, base, file):
        local_path = self.files.path(base, file)
        if local_path.suffix.lower() not in VIDEO or not local_path.is_file():
            raise AgentError("invalid_media", msg("app_readable_sample"))
        actual = local_path.resolve(strict=True)
        if not any(actual.is_relative_to(path) for path in [base, *self.config.roots.values()]):
            raise AgentError("unsafe_path", msg("app_video_outside_storage"))
        return actual

    @capability('mutate')
    def verify_path_sample(self, root: str, file: str, consumer: str, receipt: dict):
        if root != "library" and root not in self.config.roots:
            raise AgentError("not_found", msg("app_unknown_storage"))
        if not isinstance(receipt, dict) or set(receipt) != {"path", "size", "sample_sha256"}:
            raise AgentError("invalid_arguments", msg("app_sample_receipt"))
        base = self.files.root(root)
        candidate_path = absolute(receipt["path"])
        actual = self._resolve_sample(base, file)
        candidates = self.inspect_paths()["roots"][root]["candidates"]
        found = [candidate for candidate in candidates if candidate["service"] == consumer
                 and absolute(candidate["visible_path"]).joinpath(*relative(file, portable=self.files.portable(base)).parts) == candidate_path]
        if len(found) != 1:
            raise AgentError("configuration", msg("app_ambiguous_sample"))
        if sample_signature(actual) != {key: receipt[key] for key in ("size", "sample_sha256")}:
            raise AgentError("target_changed", msg("app_sample_mismatch"))
        candidate = {key: value for key, value in found[0].items() if key != "path_sample"}
        key = hashlib.sha256(encode([root, str(base), candidate]).encode()).hexdigest()
        proof = {"sample": file, "consumer_path": receipt["path"], "verified_at": time.time()}
        self.store.remember(f"path_sample:{key}", proof)
        return proof
