"""Translate host, container and SMB paths from operator-provided mount evidence."""

import re
import json
import subprocess
import hashlib
import os
import stat
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

from ..errors import AgentError
from ..i18n import msg


def absolute(value):
    if not isinstance(value, str) or not value or len(value) > 2048 or any(ord(c) < 32 for c in value):
        raise AgentError("invalid_path", msg("fs_absolute_path"))
    path = PureWindowsPath(value) if PureWindowsPath(value).drive else PurePosixPath(value)
    if not path.is_absolute() or ".." in path.parts:
        raise AgentError("invalid_path", msg("fs_absolute_parent"))
    return path


def remote_key(path):
    """Serialize an absolute pathlib prefix for clients that compare mapping rows."""
    if isinstance(path, PureWindowsPath):
        return "windows:" + str(path).lower()
    return "posix:" + str(path)


def local_mounts():
    if sys.platform != "linux":
        # Only probe explicitly selected paths on desktops. Never offer an entire drive for browsing.
        return []
    table = Path("/proc/self/mountinfo")
    try:
        # mountinfo uses ASCII spaces and newlines as delimiters. Other
        # whitespace (including nonbreaking spaces) is literal filename data.
        lines = os.fsdecode(table.read_bytes()).rstrip("\n").split("\n")
    except OSError:
        return []
    # Walk mountpoint components in order: a later mount can cover an older
    # submount that is still listed in mountinfo, including a stack at one path.
    by_path = {}
    self_parent_root = None
    for line in lines:
        if not line:
            continue
        fields = line.split(" ")
        mount = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields[4])
        path = Path(mount)
        row = {"id": fields[0], "path": mount, "filesystem": fields[fields.index("-") + 1]}
        stack = by_path.setdefault(path, {})
        if path == Path("/") and fields[0] == fields[1]:
            self_parent_root = row
        else:
            stack[fields[1]] = row
    visible = {}
    for path in sorted(by_path, key=lambda value: len(value.parts)):
        stack = by_path[path]
        parent = next((visible[p]["id"] for p in path.parents if p in visible), None)
        if path == Path("/"):
            if self_parent_root:
                visible[path] = self_parent_root
                parent = self_parent_root["id"]
            else:
                # The namespace root's parent can be outside our process root.
                parents = stack.keys() - {row["id"] for row in stack.values()}
                if len(parents) != 1:
                    continue
                parent = parents.pop()
        while parent in stack:
            visible[path] = stack.pop(parent)
            parent = visible[path]["id"]
    return list(visible.values())


def _mount_id(path):
    # O_PATH identifies the object reached by the kernel without opening its contents.
    if not hasattr(os, "O_PATH"):
        return None
    fd = os.open(path, os.O_PATH)
    try:
        with open(f"/proc/self/fdinfo/{fd}", "rb") as info:
            for line in info:
                if line.startswith(b"mnt_id:"):
                    return line.split(b":", 1)[1].strip().decode("ascii")
    except OSError:
        return None
    finally:
        os.close(fd)


def _desktop_mount(path):
    info = path.stat()
    if not info.st_ino:
        return None
    if os.name == "nt":
        from .windows import volume
        return volume(path)
    if not info.st_dev:
        return None
    root = path if stat.S_ISDIR(info.st_mode) else path.parent
    while root != root.parent and root.parent.stat().st_dev == info.st_dev:
        root = root.parent
    return {"id": str(info.st_dev), "path": str(root), "filesystem": sys.platform,
            "hardlinks": os.pathconf(path, "PC_LINK_MAX") > 1}


def mount_for(path, mounts=None, *, nearest=True):
    rows = local_mounts() if mounts is None else mounts
    if not rows and sys.platform == "linux":
        return None
    path = Path(path)
    while True:
        try:
            if sys.platform != "linux":
                return _desktop_mount(path)
            mount_id = _mount_id(path)
        except FileNotFoundError:
            if nearest and path.parent != path:
                path = path.parent
                continue
            return None
        except (OSError, ValueError):
            return None
        return next((row for row in rows if row["id"] == mount_id), None)


def different_mounts(source, directory, mounts):
    source_mount = mount_for(source, mounts, nearest=False)
    target_mount = mount_for(directory, mounts)
    return bool(source_mount and target_mount and source_mount["id"] != target_mount["id"])


def supports_hardlinks(source, directory):
    if sys.platform == "linux":
        return True  # The existing mount check and link(2) determine actual Linux support.
    first, second = mount_for(source, nearest=False), mount_for(directory)
    return bool(first and second and first["hardlinks"] and second["hardlinks"])


def translate(path, mounts):
    from .pathspace import PathSpace

    return PathSpace.declared(mounts).candidates(path)


def collect_mounts(storage, containers, docker="docker"):
    """Run on an authorized Docker host. Request only the mount list, excluding container environment."""
    rows = []
    for assignment in containers:
        service, _, container = assignment.partition("=")
        if any(not re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", value) for value in (storage, service, container)):
            raise AgentError("invalid_arguments", msg("fs_docker_arguments"))
        try:
            command = [docker, "inspect", "--type", "container", "--format", "{{json .Mounts}}", "--", container]
            result = subprocess.run(command, capture_output=True, timeout=10, check=True)
            mounts = json.loads(result.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise AgentError("storage_unavailable", msg("fs_docker_metadata")) from exc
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
            raise AgentError("invalid_media", msg("fs_sample_file"))
        digest = hashlib.sha256(handle.read(8192))
        if before.st_size > 8192:
            handle.seek(max(8192, before.st_size - 8192))
            digest.update(handle.read(8192))
        after = os.fstat(handle.fileno())
        if before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns:
            raise AgentError("source_changed", msg("fs_sample_changed"))
    return {"size": before.st_size, "sample_sha256": digest.hexdigest()}
