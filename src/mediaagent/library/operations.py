from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from tempfile import NamedTemporaryFile
import ctypes
import errno
import os
import stat
import sys

from ..errors import AgentError, ErrorCode, HardlinkCrossMount
from ..i18n import msg


class Safety(StrEnum):
    CREATE = "create"
    REPLACE = "replace"
    REMOVE = "remove"


def flush_directory(directory):
    if os.name == "nt":
        return
    handle = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(handle)
    except OSError as exc:
        if exc.errno not in {errno.EINVAL, errno.ENOTSUP}:
            raise
    finally:
        os.close(handle)


def rename_exclusive(source, target):
    """The last existence check alone cannot prevent os.rename from replacing a POSIX file."""
    if os.name == "nt":
        try:
            os.rename(source, target)
        except FileExistsError as exc:
            raise AgentError("target_changed", msg("fs_transfer_changed", path=target.name)) from exc
    else:
        libc = ctypes.CDLL(None, use_errno=True)
        if sys.platform == "darwin" and hasattr(libc, "renamex_np"):
            result = libc.renamex_np(os.fsencode(source), os.fsencode(target), 4)  # RENAME_EXCL
        elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
            result = libc.renameat2(-100, os.fsencode(source), -100, os.fsencode(target), 1)  # RENAME_NOREPLACE
        else:
            raise AgentError("storage_unavailable", msg("fs_transfer_method"))
        if result:
            error = ctypes.get_errno()
            if error in {errno.EEXIST, errno.ENOTEMPTY}:
                raise AgentError("target_changed", msg("fs_transfer_changed", path=target.name))
            if error in {errno.ENOSYS, errno.EOPNOTSUPP, errno.EINVAL}:
                raise AgentError("storage_unavailable", msg("fs_transfer_method"))
            raise OSError(error, os.strerror(error))
    flush_directory(target.parent)
    if source.parent != target.parent:
        flush_directory(source.parent)


def directory_id(path):
    """Absence is meaningful only on the original storage, including nested mounts."""
    try:
        info = path.lstat()
    except OSError as exc:
        raise AgentError("storage_unavailable", msg("fs_transfer_directory")) from exc
    if not stat.S_ISDIR(info.st_mode) or not info.st_ino:
        raise AgentError("storage_unavailable", msg("fs_transfer_directory"))
    return [info.st_dev, info.st_ino]


def entry_id(info, path=None):
    # A new hardlink to the same source can share inode, size and mtime with a deleted link.
    changed = info.st_ctime_ns
    if os.name == "nt" and path is not None:
        from ..paths.windows import change_time
        changed = change_time(path)
    return [info.st_mode, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, changed]


def link_text(source, target, override=None):
    if override is None and source.anchor.casefold() != target.anchor.casefold():
        raise AgentError("unsafe_path", msg("placement_unavailable"))
    return override if override is not None else os.path.relpath(source, target.parent)


def matches(source, target, mode, text=None):
    from .files import reparse

    try:
        if mode == "symlink":
            return target.is_symlink() and os.readlink(target) == link_text(source, target, text) and target.samefile(source)
        return not reparse(target.lstat()) and target.samefile(source)
    except FileNotFoundError:
        return False


@dataclass(frozen=True)
class Link:
    source: Path
    target: Path
    mode: str
    text: str | None = None
    source_root: Path | None = None
    library: Path | None = None

    safety = Safety.CREATE

    def preview(self):
        return {"safety": self.safety, "target": str(self.target), "mode": self.mode}

    def verify(self):
        return matches(self.source, self.target, self.mode, self.text)

    def validate(self):
        if self.mode not in {"hardlink", "symlink"}:
            raise AgentError(ErrorCode.INVALID_ARGUMENTS, msg("fs_link_mode"))
        if self.mode == "symlink":
            link_text(self.source, self.target, self.text)
        if os.path.lexists(self.target) and not self.verify():
            raise AgentError(ErrorCode.TARGET_CONFLICT, msg("fs_target_exists", target=self.target))

    def apply(self):
        self.validate()
        if self.verify():
            return False
        self.create()
        return True

    def create(self):
        if self.mode == "symlink":
            self.target.symlink_to(link_text(self.source, self.target, self.text))
        else:
            try:
                os.link(self.source, self.target)
            except OSError as exc:
                if exc.errno == errno.EXDEV:
                    raise HardlinkCrossMount(self.source_root or self.source.parent,
                                             self.library or self.target.parent, exdev=True) from exc
                raise
        flush_directory(self.target.parent)

    def rollback(self):
        Remove(self).apply()


@dataclass(frozen=True)
class Remove:
    previous: Link

    safety = Safety.REMOVE

    def preview(self):
        return {**self.previous.preview(), "safety": self.safety}

    def validate(self):
        if os.path.lexists(self.previous.target) and not self.previous.verify():
            raise AgentError(ErrorCode.TARGET_CHANGED, msg("fs_remove_link", target=self.previous.target))

    def apply(self):
        self.validate()
        if self.previous.verify():
            self.previous.target.unlink()
            flush_directory(self.previous.target.parent)

    def verify(self):
        return not os.path.lexists(self.previous.target)

    def rollback(self):
        self.previous.apply()


@dataclass(frozen=True)
class ConvertLink:
    original: Link
    desired: Link
    token: str

    safety = Safety.REPLACE

    @property
    def recovery(self):
        return replace(self.desired, target=self.desired.target.with_name(f".mediaagent-{self.token}.tmp"))

    def preview(self):
        return {**self.desired.preview(), "safety": self.safety, "previous_mode": self.original.mode}

    def validate(self, recovering=False):
        if not self.original.verify() and not (recovering and self.desired.verify()):
            key = "fs_hard_link_changed" if self.original.mode == "hardlink" else "fs_symlink_changed"
            raise AgentError(ErrorCode.TARGET_CHANGED, msg(key, target=self.desired.target))

    def verify(self):
        return self.desired.verify()

    def apply(self):
        self.validate()
        temporary = self.recovery
        if os.path.lexists(temporary.target) and not temporary.verify():
            raise AgentError(ErrorCode.TEMPORARY_CONFLICT, msg("fs_unexpected_recovery", target=temporary.target))
        temporary.apply()
        try:
            if not temporary.verify() or not self.original.verify():
                raise AgentError(ErrorCode.VERIFICATION_FAILED, msg("fs_link_replace", target=self.desired.target))
            os.replace(temporary.target, self.desired.target)
            flush_directory(self.desired.target.parent)
        finally:
            if temporary.verify():
                temporary.rollback()

    @property
    def reverse(self):
        return ConvertLink(self.desired, self.original, f"{self.token}-back")


@dataclass(frozen=True)
class WriteSidecar:
    target: Path
    content: bytes
    mode: int = 0o644

    safety = Safety.CREATE

    def preview(self):
        return {"safety": self.safety, "target": str(self.target), "bytes": len(self.content)}

    def verify(self):
        try:
            info = self.target.lstat()
            return (stat.S_ISREG(info.st_mode) and info.st_size == len(self.content)
                    and self.target.read_bytes() == self.content)
        except FileNotFoundError:
            return False

    def validate(self):
        if os.path.lexists(self.target) and not self.verify():
            raise AgentError(ErrorCode.TARGET_CONFLICT, msg("fs_sidecar_exists", target=self.target))

    def apply(self):
        self.validate()
        if self.verify():
            return False
        temporary = None
        try:
            with NamedTemporaryFile(dir=self.target.parent, prefix=".mediaagent-", delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(self.content)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary, self.mode)
            try:
                os.link(temporary, self.target)
            except OSError as exc:
                if exc.errno not in {errno.ENOSYS, errno.EOPNOTSUPP, errno.EPERM} and os.name != "nt":
                    raise
                # External drives may allow copies but have no hard links.
                rename_exclusive(temporary, self.target)
                temporary = None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        flush_directory(self.target.parent)
        return True

    def rollback(self):
        if self.verify():
            self.target.unlink()
            flush_directory(self.target.parent)
