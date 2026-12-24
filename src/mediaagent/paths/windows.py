"""Native Windows directory handles, file change times and private file creation."""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes as w
import os


class BasicInfo(ctypes.Structure):
    _fields_ = [("creation", ctypes.c_longlong), ("access", ctypes.c_longlong),
                ("write", ctypes.c_longlong), ("change", ctypes.c_longlong), ("attributes", w.DWORD)]


class SecurityAttributes(ctypes.Structure):
    _fields_ = [("length", w.DWORD), ("descriptor", w.LPVOID), ("inherit", w.BOOL)]


if os.name == "nt":
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.CreateFileW.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, ctypes.POINTER(SecurityAttributes),
                                   w.DWORD, w.DWORD, w.HANDLE)
    kernel.CreateFileW.restype = w.HANDLE
    kernel.CloseHandle.argtypes = (w.HANDLE,)
    kernel.LocalFree.argtypes = (w.LPVOID,)
    kernel.GetFileInformationByHandleEx.argtypes = (w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD)


def volume(path):
    root, name = ctypes.create_unicode_buffer(32768), ctypes.create_unicode_buffer(256)
    serial, flags = w.DWORD(), w.DWORD()
    if not kernel.GetVolumePathNameW(str(path), root, len(root)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not kernel.GetVolumeInformationW(root, None, 0, ctypes.byref(serial), None,
                                        ctypes.byref(flags), name, len(name)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not serial.value:
        raise OSError("Missing volume identity")
    return {"path": root.value, "id": f"{root.value.casefold()}:{serial.value}", "filesystem": name.value,
            "hardlinks": bool(flags.value & 0x00400000), "acls": bool(flags.value & 0x00000008)}


def _basic(handle):
    info = BasicInfo()
    if not kernel.GetFileInformationByHandleEx(handle, 0, ctypes.byref(info), ctypes.sizeof(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return info


@contextmanager
def _open(path, share):
    # FILE_READ_ATTRIBUTES, OPEN_EXISTING, BACKUP_SEMANTICS | OPEN_REPARSE_POINT
    handle = kernel.CreateFileW(str(path), 0x80, share, None, 3, 0x02200000, None)
    if handle == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield _basic(handle)
    finally:
        kernel.CloseHandle(handle)


@contextmanager
def directory(path):
    # No FILE_SHARE_DELETE. Hold each ancestor open until the relative operation finishes.
    with _open(path, 3) as info:
        if not info.attributes & 0x10 or info.attributes & 0x400:
            raise NotADirectoryError(path)
        yield


def change_time(path):
    # st_ctime is creation time on Windows, even after deleting and remaking a hard link.
    with _open(path, 7) as info:
        changed = info.change
    if not changed:
        raise OSError("Missing file change time")
    return changed


def create_private(path):
    """Protected DACL at creation time, even if the parent is shared with other users."""
    if not volume(path.parent)["acls"]:
        raise PermissionError("Private files require persistent access control")
    descriptor = w.LPVOID()
    # Owner Rights and Local System only. Never inherit broad read access from the parent.
    if not security.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            "D:P(A;;FA;;;OW)(A;;FA;;;SY)", 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attributes = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
        # GENERIC_WRITE | FILE_READ_ATTRIBUTES (for fstat), CREATE_NEW
        handle = kernel.CreateFileW(str(path), 0x40000080, 1, ctypes.byref(attributes), 1, 0x80, None)
        if handle == w.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.LocalFree(descriptor)
    try:
        return msvcrt.open_osfhandle(handle, os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(handle)
        raise
