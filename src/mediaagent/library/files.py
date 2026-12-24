import errno
import os
import stat
from contextlib import ExitStack, contextmanager, suppress
from itertools import islice
from tempfile import TemporaryFile
from collections import defaultdict
from pathlib import Path

from ..i18n import msg
from ..errors import AgentError, SettingError
from ..domain import MEDIA, LinkItem
from ..paths.directories import open_directory
from ..paths.validation import relative
from .operations import matches


TRANSFER_PERMISSIONS = {"copy": "copy_files", "move": "move_files", "in_place": "organize_in_place"}
IN_PLACE_EXTENSIONS = MEDIA | {".nfo", ".jpg", ".jpeg", ".png", ".webp"}


def fingerprint(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def readable_stat(path):
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise AgentError("unsafe_path", msg("fs_regular_file"))
        return info


def reparse(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def walk_error(error):
    raise AgentError("storage_unavailable", msg("fs_read_storage", path=error.filename)) from error


def media_files(root, recursive=True):
    for directory, folders, files in os.walk(root, onerror=walk_error):
        directory = Path(directory)
        folders[:] = sorted(name for name in folders if not reparse((directory / name).lstat())) if recursive else []
        for name in sorted(files):
            path = directory / name
            if path.suffix.lower() in MEDIA:
                yield path, path.lstat()


DEFAULT_LIBRARY_MARKER = ".mediaagent-online"


def library_write_error(exc):
    if exc.errno == errno.ENOSPC:
        message = msg("disk_full")
    elif exc.errno == getattr(errno, "EDQUOT", -1):
        message = msg("quota_exceeded")
    elif exc.errno in {errno.EACCES, errno.EPERM, errno.EROFS}:
        message = msg("library_write")
    else:
        message = msg("library_device")
    return SettingError("storage_unavailable", "library.path", message)


@contextmanager
def stage_library_marker(library, marker_name, *, source=False):
    """Adopt an existing marker, or remove our new file if publishing the settings fails."""
    marker_path = library / relative(marker_name)
    with ExitStack() as stack:
        try:
            directory = stack.enter_context(open_directory(marker_path.parent))
            fd = directory if isinstance(directory, int) else None
            name = marker_path.name if fd is not None else marker_path
            try:
                marker = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644, dir_fd=fd)
            except FileExistsError:
                marker = None  # The normal marker checks verify existing entries.
        except (FileNotFoundError, NotADirectoryError):
            if source:
                raise AgentError("storage_unavailable", msg("source_not_found")) from None
            raise SettingError("storage_unavailable", "library.path",
                               msg("library_not_found")) from None
        except OSError as exc:
            if source:
                raise AgentError("storage_unavailable", msg("check_marker")) from None
            raise library_write_error(exc) from None
        if marker is None:
            yield
            return
        with os.fdopen(marker, "wb") as stream:
            created = os.fstat(stream.fileno())
        try:
            yield
        except BaseException:
            try:
                if os.path.samestat(created, os.stat(name, dir_fd=fd, follow_symlinks=False)):
                    os.unlink(name, dir_fd=fd)
            except FileNotFoundError:
                pass
            raise


def probe_library_write(folder):
    try:
        with TemporaryFile(dir=folder, prefix=".mediaagent-write-probe-") as stream:
            stream.write(b"0")
    except OSError as exc:
        raise library_write_error(exc) from None


@contextmanager
def stage_library_folders(root, libraries, *, retained=(), temporary=False):
    """Roll back newly created empty folders on failure, or after a temporary probe."""
    created = []
    try:
        for library in libraries:
            folder = relative(library["folder"])
            with suppress(FileNotFoundError), open_directory(root / folder):
                probe_library_write(root / folder)
                continue
            if library["folder"] in retained:  # Unchanged default folders may not exist yet.
                continue
            parent = root
            for part in folder.parts:
                child = parent / part
                with open_directory(parent) as directory:
                    fd = directory if isinstance(directory, int) else None
                    name = part if fd is not None else child
                    try:
                        os.mkdir(name, dir_fd=fd)
                    except FileExistsError:
                        pass
                    else:
                        created.append((child, os.stat(name, dir_fd=fd, follow_symlinks=False)))
                with open_directory(child):
                    pass
                parent = child
        yield
        if not temporary:
            created.clear()
    finally:
        for child, info in reversed(created):
            try:
                with open_directory(child.parent) as parent:
                    fd = parent if isinstance(parent, int) else None
                    name = child.name if fd is not None else child
                    if os.path.samestat(info, os.stat(name, dir_fd=fd, follow_symlinks=False)):
                        os.rmdir(name, dir_fd=fd)
            except OSError:
                pass


class Files:
    def __init__(self, config):
        self.config = config

    def root(self, key):
        root = self.config.library if key == "library" else self.config.roots[key]
        location = "library.path" if key == "library" else f"sources.{key}"
        if root is None:
            raise SettingError("configuration", location, msg("choose_library_folder"))
        try:
            for parent in [*reversed(root.parents), root]:
                info = parent.lstat()
                if reparse(info) or not stat.S_ISDIR(info.st_mode):
                    raise SettingError("unsafe_path", location, msg("real_folder"))
        except OSError:
            raise SettingError("storage_unavailable", location, msg("folder_access")) from None
        marker = self.config.mount_markers.get(key)
        if marker:
            try:
                self.file(root, marker, create=False).open("rb").close()
            except (AgentError, OSError) as exc:
                if key == "library" and isinstance(exc, FileNotFoundError):
                    raise SettingError("storage_unavailable", "mount_markers.library",
                                       msg("library_marker_missing")) from None
                code = exc.code if isinstance(exc, AgentError) else "storage_unavailable"
                raise SettingError(code, f"mount_markers.{key}", msg("confirm_storage")) from None
        return root

    def verify_sources(self):
        for key in self.config.roots:
            self.verify_source(key)

    def verify_source(self, key):
        root = self.root(key)
        try:
            with os.scandir(root) as entries:
                next(entries, None)
            if not os.access(root, os.X_OK):
                raise PermissionError
        except OSError:
            raise SettingError("storage_unavailable", f"sources.{key}", msg("read_source")) from None

    def verify_library(self):
        probe_library_write(self.root("library"))

    def verify_roots(self):
        self.verify_sources()
        if self.config.library:
            self.verify_library()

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
                raise AgentError("unsafe_path", msg("fs_unsafe_parent", parent=parent))
        return parent / parts[-1]

    def file(self, root, value, create=False):
        path = self.path(root, value, create=create)
        if not stat.S_ISREG(path.lstat().st_mode) or reparse(path.lstat()):
            raise AgentError("unsafe_path", msg("fs_regular_path", path=path))
        return path

    def source(self, item):
        path = self.file(self.root(item.root), item.source)
        if tuple(fingerprint(path.stat())) != item.fingerprint:
            raise AgentError("source_changed", msg("fs_source_changed", path=path))
        with path.open("rb") as handle:
            if tuple(fingerprint(os.fstat(handle.fileno()))) != item.fingerprint:
                raise AgentError("source_changed", msg("fs_source_changed", path=path))
        return path

    def organized_link_matches(self, library, item, source=None):
        """Return None only for an absent directory entry, including a missing parent."""
        path = self.path(library, item.target)
        try:
            info = path.lstat()
        except FileNotFoundError:
            return None
        try:
            if item.mode == "hardlink" or item.mode in TRANSFER_PERMISSIONS:
                return (stat.S_ISREG(info.st_mode) and not reparse(info)
                        and tuple(fingerprint(info)) == item.fingerprint)
            if item.mode == "symlink" and item.root in self.config.roots:
                source = source or self.source(item)
                return matches(source, path, item.mode, item.relative_link)
        except FileNotFoundError:
            return False
        except AgentError as exc:
            if exc.code != "source_changed":
                raise
        return False

    def item(self, root_id, source, target, mode, *, identity=None, link_type=None, library=None,
             destination=None, existing_work=None, video_target=None, previous_mode=None, previous_link=None,
             relative_link=None, links=None):
        root = self.root(root_id)
        path = self.file(root, source)
        relative(target)
        allowed = IN_PLACE_EXTENSIONS if mode == "in_place" else MEDIA
        if path.suffix.lower() not in allowed or Path(target).suffix.lower() != path.suffix.lower():
            raise AgentError("invalid_media", msg("fs_same_extension"))
        return LinkItem(root_id, source, target, mode, tuple(fingerprint(path.stat())), identity=identity,
                        link_type=link_type, library=library, destination=destination, existing_work=existing_work,
                        video_target=video_target, previous_mode=previous_mode, previous_link=previous_link,
                        relative_link=relative_link, links=links)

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
                        raise AgentError("invalid_media", msg("fs_not_symlink"))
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
                item = self.item(key, source.relative_to(roots[key]).as_posix(), target, to,
                                 previous_mode=previous, previous_link=old_link,
                                 links=info.st_nlink if old_link is None else None,
                                 relative_link=os.path.relpath(source, path.parent) if old_link is None else None)
                self.source(item)
                if not matches(source, path, previous, old_link):
                    raise AgentError("source_changed", msg("fs_changed_during_scan"))
                with path.open("rb") as handle:
                    current = os.fstat(handle.fileno())
                if tuple(fingerprint(current)) != item.fingerprint:
                    raise AgentError("source_changed", msg("fs_changed_during_scan"))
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
                        record = LinkItem.from_record(item)
                        source = None if record.mode in TRANSFER_PERMISSIONS else self.source(record)
                        if not self.organized_link_matches(library, record, source):
                            status = "changed"
                    except (AgentError, OSError):
                        status = "changed"
                yield {"target": target, "status": status}
            for target, item in remaining.items():
                if item["mode"] == "in_place" and Path(target).suffix.lower() not in MEDIA:
                    continue
                yield {"target": target, "status": "broken"}
        return list(islice(statuses(), offset, offset + limit))
