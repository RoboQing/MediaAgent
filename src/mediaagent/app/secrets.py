"""Credential reference validation and the atomic writer of credential files, shared by the CLI and the WebUI.

Not a capability and not a Service mixin: interfaces call it after their own authentication. It relies on no
Service attribute, only on the MEDIAAGENT_SECRET_DIR environment variable. secret() reads a configured credential
reference; it is re-exported here for interfaces that authenticate their own listeners.
"""

import os
import re
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..errors import AgentError
from ..integrations.http import secret

__all__ = ["PRIVATE_REFERENCE", "private_reference", "secret", "write_private_value"]


PRIVATE_REFERENCE = re.compile(
    r"(?:qbittorrent|tmm|plex)_[a-zA-Z0-9_-]{1,32}_[0-9a-f]{12}_(?:username|password|key|token)")


def private_reference(reference):
    if not isinstance(reference, str) or not PRIVATE_REFERENCE.fullmatch(reference):
        raise AgentError("invalid_arguments", "Invalid private input reference")
    return reference


def private_value_provided(reference):
    directory = Path(os.environ.get("MEDIAAGENT_SECRET_DIR", "/run/secrets"))
    try:
        info = (directory / private_reference(reference)).lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISREG(info.st_mode) and info.st_size > 0


def write_private_value(reference, value):
    """Atomically store one credential under its generated reference in the secret directory.

    This is the only writer of credential files. It is not a capability: interfaces call it directly
    after their own authentication, and the value never reaches logs, audit rows or responses.
    """
    private_reference(reference)
    if isinstance(value, str):
        value = value.encode()
    if not isinstance(value, bytes) or not 1 <= len(value) <= 8192:
        raise AgentError("invalid_arguments", "Invalid private input length")
    directory = Path(os.environ.get("MEDIAAGENT_SECRET_DIR", "/run/secrets"))
    temp = None
    try:
        with NamedTemporaryFile(dir=directory, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(value)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, directory / reference)
        temp = None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
