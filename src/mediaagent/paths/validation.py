"""Validation of relative paths below storage roots, portable to Windows and SMB shares where required."""

import ntpath
import os
import re
from pathlib import Path, PureWindowsPath

from ..errors import AgentError
from ..i18n import msg


def reserved(part):
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(part)
    return bool(re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]",
                             part.partition(".")[0].rstrip(" "), re.IGNORECASE))


def relative(value, portable=True):
    """Validate a relative path below a storage root.

    Portable paths (the library and anything MediaAgent names) must also be valid on Windows and SMB
    shares. Source paths name files that already exist, so on a POSIX host they may use characters
    such as ':' that Windows rejects; traversal, separators and control characters stay forbidden.
    """
    if not isinstance(value, str):
        raise AgentError("invalid_path", msg("fs_path_type"))
    strict = portable or os.name == "nt"
    parts = value.split("/")
    if ((strict and PureWindowsPath(value).anchor) or value.startswith("/")
            or any(part in {"", ".", ".."} or "\\" in part or any(ord(c) < 32 for c in part)
                   or strict and (part.endswith((".", " ")) or any(c in part for c in ':*?"<>|') or reserved(part))
                   for part in parts)):
        raise AgentError("invalid_path", msg("fs_relative_path"))
    return Path(*parts)


def source_relative(value):
    return relative(value, portable=False)
