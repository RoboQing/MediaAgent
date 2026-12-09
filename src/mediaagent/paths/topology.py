"""Translate host, container and SMB paths from operator-provided mount evidence."""

import re
import json
import subprocess
import hashlib
import os
import stat
from pathlib import Path, PurePosixPath, PureWindowsPath

from ..errors import AgentError


def absolute(value):
    if not isinstance(value, str) or not value or len(value) > 2048 or any(ord(c) < 32 for c in value):
        raise AgentError("invalid_path", "Expected an absolute path")
    path = PureWindowsPath(value) if PureWindowsPath(value).drive else PurePosixPath(value)
    if not path.is_absolute() or ".." in path.parts:
        raise AgentError("invalid_path", "Expected an absolute path without parent traversal")
    return path


def local_mounts():
    table = Path("/proc/self/mountinfo")
    if not table.is_file():
        return []
    mounts = []
    for line in table.read_text().splitlines():
        fields = line.split()
        mount = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields[4])
        mounts.append({"id": fields[0], "path": mount, "filesystem": fields[fields.index("-") + 1]})
    return mounts


def mount_for(path):
    mounts = [row for row in local_mounts() if Path(row["path"]) in (path, *path.parents)]
    return max(mounts, key=lambda mount: len(Path(mount["path"]).parts), default=None)


def translate(path, mounts):
    from .pathspace import PathSpace

    return PathSpace.declared(mounts).candidates(path)


def collect_mounts(storage, containers, docker="docker"):
    """Run on an authorized Docker host. Request only the mount list, excluding container environment."""
    rows = []
    for assignment in containers:
        service, _, container = assignment.partition("=")
        if any(not re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", value) for value in (storage, service, container)):
            raise AgentError("invalid_arguments", "Expected storage label and SERVICE=CONTAINER")
        try:
            command = [docker, "inspect", "--type", "container", "--format", "{{json .Mounts}}", "--", container]
            result = subprocess.run(command, capture_output=True, timeout=10, check=True)
            mounts = json.loads(result.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise AgentError("storage_unavailable", "Could not obtain Docker mount metadata") from exc
        rows.extend({"service": service, "storage": storage, "physical": mount["Source"], "visible": mount["Destination"]}
                    for mount in mounts if mount.get("Type") in {"bind", "volume"})
    # Omit config, state and credential mounts before exporting evidence for chat.
    return [row for row in rows if not any(part.casefold() in {"private", "secrets", "tls", "state", "config"}
                                           or part.startswith(".") and part.casefold() == ".env"
                                           for path in (row["physical"], row["visible"]) for part in absolute(path).parts)
            and not row["visible"].endswith(('.toml', '.env', '.pem', '.key'))]


def sample_signature(file):
    """Fingerprint a bounded sample for comparison across different mount namespaces."""
    with file.open("rb") as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size == 0:
            raise AgentError("invalid_media", "Path sample needs a nonempty regular file")
        digest = hashlib.sha256(handle.read(8192))
        if before.st_size > 8192:
            handle.seek(max(8192, before.st_size - 8192))
            digest.update(handle.read(8192))
        after = os.fstat(handle.fileno())
        if before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns:
            raise AgentError("source_changed", "File changed during the path check")
    return {"size": before.st_size, "sample_sha256": digest.hexdigest()}
