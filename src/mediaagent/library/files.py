import os
import stat
from itertools import islice
from tempfile import TemporaryFile
from collections import defaultdict
from pathlib import Path

from ..errors import AgentError, SettingError
from ..domain import MEDIA, LinkItem
from ..paths.validation import relative
from .operations import matches


def fingerprint(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def reparse(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def walk_error(error):
    raise AgentError("storage_unavailable", f"Cannot read storage: {error.filename}") from error


def media_files(root, recursive=True):
    for directory, folders, files in os.walk(root, onerror=walk_error):
        directory = Path(directory)
        folders[:] = sorted(name for name in folders if not reparse((directory / name).lstat())) if recursive else []
        for name in sorted(files):
            path = directory / name
            if path.suffix.lower() in MEDIA:
                yield path, path.lstat()


class Files:
    def __init__(self, config):
        self.config = config

    def root(self, key):
        root = self.config.library if key == "library" else self.config.roots[key]
        location = "library.path" if key == "library" else f"sources.{key}"
        if root is None:
            raise SettingError("configuration", location, "Configure a media library path")
        try:
            for parent in [*reversed(root.parents), root]:
                info = parent.lstat()
                if reparse(info) or not stat.S_ISDIR(info.st_mode):
                    raise SettingError("unsafe_path", location, "Expected a directory without symlinks")
        except OSError:
            raise SettingError("storage_unavailable", location, "Storage directory is unavailable") from None
        marker = self.config.mount_markers.get(key)
        if marker:
            try:
                self.file(root, marker, create=False).open("rb").close()
            except (AgentError, OSError) as exc:
                code = exc.code if isinstance(exc, AgentError) else "storage_unavailable"
                raise SettingError(code, f"mount_markers.{key}", "Storage unavailable. Expected a readable regular file") from None
        return root

    def verify_roots(self):
        for key in self.config.roots:
            root = self.root(key)
            try:
                with os.scandir(root) as entries:
                    next(entries, None)
                if not os.access(root, os.X_OK):
                    raise PermissionError
            except OSError:
                raise SettingError("storage_unavailable", f"sources.{key}", "Source is not readable") from None
        if self.config.library:
            library = self.root("library")
            try:
                with TemporaryFile(dir=library, prefix=".mediaagent-write-probe-") as stream:
                    stream.write(b"0")
            except OSError:
                raise SettingError("storage_unavailable", "library.path", "Library is not writable") from None

    def portable(self, root):
        """Only configured source roots hold names chosen outside MediaAgent."""
        return root not in self.config.roots.values()

    def path(self, root, value, create=False):
        parts = relative(value, portable=self.portable(root)).parts
        parent = root
        for name in parts[:-1]:
            parent /= name
            try:
                info = parent.lstat()
            except FileNotFoundError:
                if not create:
                    continue
                parent.mkdir(exist_ok=True)
                info = parent.lstat()
            if reparse(info) or not stat.S_ISDIR(info.st_mode):
                raise AgentError("unsafe_path", f"Unsafe parent: {parent}")
        return parent / parts[-1]

    def file(self, root, value, create=False):
        path = self.path(root, value, create=create)
        if not stat.S_ISREG(path.lstat().st_mode) or reparse(path.lstat()):
            raise AgentError("unsafe_path", f"Expected regular file: {path}")
        return path

    def source(self, item):
        path = self.file(self.root(item.root), item.source)
        if tuple(fingerprint(path.stat())) != item.fingerprint:
            raise AgentError("source_changed", f"Source changed: {path}")
        with path.open("rb") as handle:
            if tuple(fingerprint(os.fstat(handle.fileno()))) != item.fingerprint:
                raise AgentError("source_changed", f"Source changed: {path}")
        return path

    def item(self, root_id, source, target, mode, **extra):
        root = self.root(root_id)
        path = self.file(root, source)
        relative(target)
        if path.suffix.lower() not in MEDIA or Path(target).suffix.lower() != path.suffix.lower():
            raise AgentError("invalid_media", "Source and target must have the same supported extension")
        return LinkItem(root_id, source, target, mode, tuple(fingerprint(path.stat())), extra)

    def migration(self, limit, to="symlink", targets=None):
        library = self.root("library")
        source_index = defaultdict(list)
        roots = {key: self.root(key) for key in self.config.roots}
        if to == "symlink":
            for key, root in roots.items():
                for path, info in media_files(root):
                    if stat.S_ISREG(info.st_mode) and not reparse(info) and info.st_nlink > 1 and info.st_ino:
                        source_index[(info.st_dev, info.st_ino)].append((key, path))
        if targets is None:
            selected = media_files(library)
        else:
            paths = [self.path(library, target) for target in targets]
            selected = ((path, path.lstat()) for path in paths)
        items, skipped = [], []
        for path, info in selected:
            if len(items) == limit:
                break
            target = path.relative_to(library).as_posix()
            try:
                if to == "hardlink":
                    if not path.is_symlink():
                        raise AgentError("invalid_media", "Target is not a symbolic link")
                    source = path.resolve(strict=True)
                    sources = [(key, source) for key, root in roots.items() if source.is_relative_to(root)]
                    previous = "symlink"
                    old_link = os.readlink(path)
                else:
                    if reparse(info):
                        skipped.append({"target": target, "reason": "existing_symlink"})
                        continue
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink < 2 or not info.st_ino:
                        reason = "inode_unavailable" if stat.S_ISREG(info.st_mode) and info.st_nlink > 1 else "not_shared"
                        skipped.append({"target": target, "reason": reason})
                        continue
                    sources = source_index.get((info.st_dev, info.st_ino), [])
                    previous, old_link = "hardlink", None
                if len(sources) != 1:
                    skipped.append({"target": target, "reason": "ambiguous_source" if sources else "no_source"})
                    continue
                key, source = sources[0]
                details = {"previous_mode": previous}
                if old_link is not None:
                    details["previous_link"] = old_link
                else:
                    details.update(links=info.st_nlink, relative_link=os.path.relpath(source, path.parent))
                item = self.item(key, source.relative_to(roots[key]).as_posix(), target, to, **details)
                self.source(item)
                if not matches(source, path, previous, old_link):
                    raise AgentError("source_changed", "Source or target changed during scan")
                with path.open("rb") as handle:
                    current = os.fstat(handle.fileno())
                if tuple(fingerprint(current)) != item.fingerprint:
                    raise AgentError("source_changed", "Source or target changed during scan")
                items.append(item)
            except (AgentError, OSError, RuntimeError, ValueError) as exc:
                skipped.append({"target": target, "reason": getattr(exc, "code", "unreadable_or_incompatible")})
        return items, skipped

    @staticmethod
    def match(path, source, mode):
        return matches(source, path, mode)

    def check(self, limit=100, offset=0, managed=None):
        library = self.root("library")
        for key in self.config.roots:
            self.root(key)
        def statuses():
            remaining = dict(managed or {})
            for path, info in media_files(library):
                target = path.relative_to(library).as_posix()
                item = remaining.pop(target, None)
                if not item and not reparse(info):
                    continue
                status = "ok" if path.is_file() else "broken"
                if item and status == "ok":
                    try:
                        source = self.source(LinkItem.from_record(item))
                        if not matches(source, path, item["mode"]):
                            status = "changed"
                    except (AgentError, OSError):
                        status = "changed"
                yield {"target": target, "status": status}
            for target in remaining:
                yield {"target": target, "status": "broken"}
        return list(islice(statuses(), offset, offset + limit))
