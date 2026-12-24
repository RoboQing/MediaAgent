"""Open an existing absolute directory without walking through redirected entries."""

import os
from contextlib import ExitStack, contextmanager
from pathlib import Path


def open_private(path):
    """Return a descriptor for a new owner-only file, never replacing an existing path."""
    if os.name == "nt":
        from .windows import create_private
        path = Path(os.path.abspath(path))
        with open_directory(path.parent):
            return create_private(path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    info = os.fstat(fd)
    if info.st_mode & 0o077 or info.st_uid != os.geteuid():
        os.close(fd)
        if os.path.samestat(info, os.lstat(path)):
            os.unlink(path)
        raise PermissionError("Private file permissions are not enforced")
    return fd


@contextmanager
def open_directory(path):
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Expected an absolute directory without parent traversal")
    if os.name == "nt":
        from .windows import directory
        with ExitStack() as stack:
            for parent in (*reversed(path.parents), path):
                stack.enter_context(directory(parent))
            yield path
        return

    flags = os.O_DIRECTORY | os.O_NOFOLLOW
    traverse = flags | getattr(os, "O_PATH", os.O_RDONLY)
    fd = os.open(path.anchor, traverse)
    try:
        for name in path.parts[1:]:
            child = os.open(name, traverse, dir_fd=fd)
            os.close(fd)
            fd = child
        directory = os.open(".", flags | os.O_RDONLY, dir_fd=fd)
        try:
            yield directory
        finally:
            os.close(directory)
    finally:
        os.close(fd)
