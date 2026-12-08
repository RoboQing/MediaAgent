"""Attachment staging and resolution in the private state directory shared by all interfaces."""

import os
import re
import stat
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

if os.name == "posix":
    import fcntl

from ..capabilities import OFFSET, PAGE_100, REFS, capability
from ..errors import AgentError
from ..library import uploads
from ..library.files import reparse
from ..paths.validation import relative

TEMP_PREFIX = ".upload-"
UPLOAD_PREFIX = re.compile(r"([0-9a-f]{32})-")
CHAT_ATTACHMENT_TOOLS = {"inspect_uploads", "inspect_subtitle_inputs", "propose_subtitles", "queue_harness_goal"}


def validate_name(name):
    if (not isinstance(name, str) or not name or not name.isprintable() or name in {".", ".."}
            or "/" in name or "\\" in name or len(name.encode("utf-8")) > 255):
        raise AgentError("invalid_path", "Expected one printable filename of at most 255 UTF-8 bytes")


def upload_root(service, create=False):
    root = service.config.state / "subtitle-uploads"
    if create:
        root.mkdir(mode=0o700, exist_ok=True)
    check_directory(root)
    return root


def check_directory(path):
    try:
        info = path.lstat()
    except FileNotFoundError as exc:
        raise AgentError("not_found", "Upload directory is unavailable") from exc
    if reparse(info) or not stat.S_ISDIR(info.st_mode):
        raise AgentError("unsafe_path", "Unsafe upload directory")


def storage_path(root, identifier, name, create=False):
    filename = identifier + "-" + name
    if os.name == "nt":
        # Keep printable names with NTFS stream syntax or reserved characters out
        # of Win32 paths. The caller still receives the original name in the ref.
        try:
            relative(filename)
            if len(filename.encode()) > 255:
                relative(name)
        except AgentError:
            suffix = Path(name).suffix
            safe_suffix = suffix if re.fullmatch(r"\.[a-zA-Z0-9]{1,16}", suffix) else ""
            return root / (identifier + "-attachment" + safe_suffix)
    if len(filename.encode()) <= 255:
        return root / filename
    # Preserve the entire public ref on filesystems with 255-byte directory entries.
    directory = root / identifier
    if create:
        directory.mkdir(mode=0o700)
    check_directory(directory)
    return directory / name


def upload_path(service, ref):
    if not isinstance(ref, dict) or set(ref) != {"root", "path"} or ref["root"] != "uploads":
        raise AgentError("invalid_arguments", "Expected an uploads reference")
    filename = ref["path"]
    if not isinstance(filename, str):
        raise AgentError("invalid_path", "Invalid upload reference")
    identifier, _, name = filename.partition("-")
    root = upload_root(service)
    if not re.fullmatch("[0-9a-f]{32}", identifier) or not name.isprintable():
        # Older subtitle refs use the portable path resolver. Staging temporary
        # files have no published ref and are never available for inspection.
        if filename.startswith(TEMP_PREFIX):
            raise AgentError("not_found", "Unknown upload")
        return service.files.file(root, filename)
    validate_name(name)
    path = storage_path(root, identifier, name)
    try:
        info = path.lstat()
    except FileNotFoundError as exc:
        raise AgentError("not_found", "Unknown upload") from exc
    if reparse(info) or not stat.S_ISREG(info.st_mode):
        raise AgentError("unsafe_path", "Expected a regular upload file")
    return path


def stored_files(root):
    """Enumerate regular files, tolerating removals during an unlocked quota estimate."""
    for path in root.iterdir():
        try:
            info = path.lstat()
            if reparse(info):
                continue
            if stat.S_ISREG(info.st_mode):
                yield path.name, path, info
            elif stat.S_ISDIR(info.st_mode) and re.fullmatch("[0-9a-f]{32}", path.name):
                for child in path.iterdir():
                    info = child.lstat()
                    if stat.S_ISREG(info.st_mode) and not reparse(info):
                        yield path.name + "-" + child.name, child, info
        except FileNotFoundError:
            continue


def published_bytes(root):
    return sum(info.st_size for name, _, info in stored_files(root) if not name.startswith(TEMP_PREFIX))


@contextmanager
def staging_file(root):
    handle = NamedTemporaryFile(dir=root, prefix=TEMP_PREFIX, delete=False)
    try:
        with handle:
            # Windows denies deletion while this handle is open. Mark the file
            # on POSIX too, so a writer can pause past the retention window.
            if os.name == "posix":
                fcntl.flock(handle, fcntl.LOCK_EX)
            yield handle
    finally:
        Path(handle.name).unlink(missing_ok=True)


def stage_upload(service, name, stream):
    """Atomically publish a file from a binary reader or an iterator of byte chunks."""
    validate_name(name)
    limits = service.config.uploads
    root = upload_root(service, create=True)
    remaining = min(limits["max_file_bytes"], limits["max_total_bytes"] - published_bytes(root))
    if remaining < 0:
        raise AgentError("upload_too_large", "Upload storage limit exceeded")

    with staging_file(root) as handle:
        if hasattr(stream, "read"):
            chunks = iter(lambda: stream.read(min(64 * 1024, remaining + 1)), b"")
        else:
            chunks = stream
        for chunk in chunks:
            remaining -= memoryview(chunk).nbytes
            if remaining < 0:
                raise AgentError("upload_too_large", "Upload exceeds the file or storage limit")
            handle.write(chunk)
        handle.flush()
        size = handle.tell()

        with service.store.lock("uploads"):
            if published_bytes(root) + size > limits["max_total_bytes"]:
                raise AgentError("upload_too_large", "Upload storage limit exceeded")
            handle.close()
            identifier = uuid4().hex
            path = storage_path(root, identifier, name, create=True)
            try:
                os.link(handle.name, path)
            except OSError:
                if path.parent != root:
                    path.parent.rmdir()
                raise
        return {"root": "uploads", "path": identifier + "-" + name}


class UploadService:
    """Inspect attachments under the configured state directory."""

    @capability("read", audiences=("mcp", "chat", "goal"), files=REFS, limit=PAGE_100, offset=OFFSET)
    def inspect_uploads(self, files: list[dict], limit: int = 20, offset: int = 0):
        """Inspect attachment content, returning untrusted previews or bounded archive listings."""
        self.bounds(limit, offset, 100)
        if not isinstance(files, list) or not 1 <= len(files) <= 200:
            raise AgentError("invalid_arguments", "Supply one to 200 upload references")
        paths = [(ref, upload_path(self, ref)) for ref in files]
        return [{**ref, **uploads.inspect(path), "extension": Path(ref["path"]).suffix.lower()}
                for ref, path in paths[offset:offset + limit]]


def referenced_uploads(value):
    # Free-text objectives and chat messages can also contain a pasted upload ref.
    if isinstance(value, str):
        yield from UPLOAD_PREFIX.findall(value)
    elif isinstance(value, dict):
        if value.get("root") == "uploads" and isinstance(value.get("path"), str):
            yield value["path"]
        for item in value.values():
            yield from referenced_uploads(item)
    elif isinstance(value, list):
        for item in value:
            yield from referenced_uploads(item)


def remove_stale_temp(path):
    """Reclaim an abandoned temp file only if its writer has released it."""
    try:
        if os.name == "posix":
            with path.open("rb") as handle:
                try:
                    fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    return
                path.unlink()
        else:
            path.unlink()
    except FileNotFoundError:
        pass  # The writer removed its own file.
    except PermissionError as exc:
        if getattr(exc, "winerror", None) != 32:  # An open Windows handle denies deletion.
            raise


def cleanup_uploads(service):
    """Expire unreferenced uploads and reclaim abandoned staging files."""
    try:
        root = upload_root(service)
    except AgentError as exc:
        if exc.code == "not_found":
            return
        raise
    cutoff_ns = time.time_ns() - service.config.uploads["retention_days"] * 86_400_000_000_000
    with ExitStack() as stack:
        try:
            stack.enter_context(service.store.lock("uploads"))
        except AgentError as exc:
            if exc.code == "busy":
                return
            raise
        expired = []
        for name, path, info in stored_files(root):
            if info.st_mtime_ns < cutoff_ns:
                if name.startswith(TEMP_PREFIX):
                    remove_stale_temp(path)
                else:
                    expired.append((name, path))
        if not expired:
            return
        retained = set()
        for record, chat_turn in service.store.upload_reference_records(cutoff_ns / 1e9):
            retained.update(referenced_uploads(record))
            # Legacy chat steps omitted tool arguments. Preserve old files whenever
            # a live session used an attachment tool whose inputs were not recorded.
            if chat_turn and isinstance(record, dict) and any(
                    step.get("tool") in CHAT_ATTACHMENT_TOOLS and "uploads" not in step
                    for step in record.get("steps", [])):
                return

        offset = 0
        while identifiers := service.goals.page(100, offset):
            for identifier in identifiers:
                goal = service.get_harness_goal(identifier)
                if goal["status"] not in {"COMPLETED", "FAILED", "CANCELLED", "DRY_RUN"}:
                    retained.update(referenced_uploads(goal))
            offset += len(identifiers)

        for name, path in expired:
            if name not in retained and name.partition("-")[0] not in retained:
                path.unlink()
                if path.parent != root:
                    path.parent.rmdir()
