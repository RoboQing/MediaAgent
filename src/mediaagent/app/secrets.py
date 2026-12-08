"""Credential reference validation and the atomic writer of credential files, shared by the CLI and the WebUI.

Not a capability and not a Service mixin: interfaces call it after their own authentication. It relies on no
Service attribute, only on the MEDIAAGENT_SECRET_DIR environment variable. secret() reads a configured credential
reference; it is re-exported here for interfaces that authenticate their own listeners.
"""

import errno
import os
import re
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..errors import AgentError
from ..integrations.http import secret, secret_directory, secret_path

__all__ = ["PRIVATE_REFERENCE", "private_reference", "secret", "write_private_value"]


PRIVATE_REFERENCE = re.compile(
    r"(?:qbittorrent|tmm|plex)_[a-zA-Z0-9_-]{1,32}_[0-9a-f]{12}_(?:username|password|key|token)")


def private_reference(reference):
    if not isinstance(reference, str) or not PRIVATE_REFERENCE.fullmatch(reference):
        raise AgentError("invalid_arguments", "Invalid private input reference")
    return reference


def private_value_provided(reference):
    try:
        info = secret_path(reference).lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISREG(info.st_mode) and info.st_size > 0


def file_identity(info):
    # Detect both atomic replacements and in-place edits without reading the value.
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def private_file_identity(reference):
    try:
        return file_identity(secret_path(reference).lstat())
    except FileNotFoundError:
        return None


_REPLACE_ANY = object()
NO_HARD_LINKS = {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK, errno.ENOSYS}


def create_exclusive(target, value):
    """Create a new credential file without ever replacing an existing one."""
    try:
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except FileExistsError:
        raise AgentError("invalid_state", "Credential file already exists") from None
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(value)
            handle.flush()
            info = os.fstat(handle.fileno())
            os.utime(handle.fileno(), ns=(info.st_atime_ns, info.st_mtime_ns - 1))
            os.fsync(handle.fileno())
            return file_identity(os.fstat(handle.fileno()))
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def write_private_value(reference, value, *, expected_file=_REPLACE_ANY):
    """Atomically store one credential under its generated reference in the secret directory.

    This is the only writer of credential files. It is not a capability: interfaces call it directly
    after their own authentication, and the value never reaches logs, audit rows or responses.
    """
    private_reference(reference)
    if isinstance(value, str):
        value = value.encode()
    if not isinstance(value, bytes) or not 1 <= len(value) <= 8192:
        raise AgentError("invalid_arguments", "Invalid private input length")
    directory = secret_directory()
    temp = None
    try:
        with NamedTemporaryFile(dir=directory, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(value)
            handle.flush()
            if expected_file is not _REPLACE_ANY:
                # Backdate by one filesystem timestamp unit. Even a same-size edit
                # in this clock tick then changes mtime, without a digest of the value.
                info = os.fstat(handle.fileno())
                os.utime(handle.fileno(), ns=(info.st_atime_ns, info.st_mtime_ns - 1))
            os.fsync(handle.fileno())
            target = directory / reference
            if expected_file is None:
                try:
                    os.link(temp, target)
                except FileExistsError:
                    raise AgentError("invalid_state", "Credential file already exists") from None
                except OSError as exc:
                    # Some NAS shares (SMB, FUSE) refuse hard links. Fall back to an exclusive create.
                    if exc.errno not in NO_HARD_LINKS:
                        raise
                    return create_exclusive(target, value)
                temp.unlink()
            else:
                if expected_file is not _REPLACE_ANY and private_file_identity(reference) != expected_file:
                    raise AgentError("invalid_state", "Credential file changed")
                os.replace(temp, target)
            temp = None
            return file_identity(os.fstat(handle.fileno()))
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
