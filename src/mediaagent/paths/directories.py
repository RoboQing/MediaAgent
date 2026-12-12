"""Open an existing absolute directory without walking through redirected entries."""

import os
import stat
from contextlib import contextmanager


@contextmanager
def open_directory(path):
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Expected an absolute directory without parent traversal")
    if os.name != "posix":
        for parent in (*reversed(path.parents), path):
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise NotADirectoryError(parent)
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
