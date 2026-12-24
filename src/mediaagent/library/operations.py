from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from tempfile import NamedTemporaryFile
import errno
import os
import stat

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


def link_text(source, target, override=None):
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
        if os.path.lexists(self.target) and not self.verify():
            raise AgentError(ErrorCode.TARGET_CONFLICT, msg("fs_target_exists", target=self.target))

    def apply(self):
        self.validate()
        if self.verify():
            return
        self.create()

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
            os.link(temporary, self.target)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        flush_directory(self.target.parent)
        return True

    def rollback(self):
        if self.verify():
            self.target.unlink()
            flush_directory(self.target.parent)
