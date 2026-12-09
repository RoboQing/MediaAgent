"""Attachment staging and resolution in the private state directory shared by all interfaces."""

import errno
import hashlib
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
from ..library.files import fingerprint, reparse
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


def storage_path(root, identifier, name):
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
    return root / identifier / name


def published_path(root, filename):
    if not isinstance(filename, str) or not UPLOAD_PREFIX.match(filename):
        raise AgentError("invalid_path", "Expected a published upload name")
    identifier, name = filename[:32], filename[33:]
    validate_name(name)
    return storage_path(root, identifier, name)


def is_published(root, name, path):
    try:
        return published_path(root, name) == path
    except AgentError:
        return False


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
    if path.parent != root:
        check_directory(path.parent)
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
def staging_entry(path):
    """Resolve the parent from the filesystem root without following redirected directories."""
    if os.name != "posix":
        for directory in reversed(path.parents):
            check_directory(directory)
        yield path, None
        return
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_PATH", os.O_RDONLY)
    with ExitStack() as stack:
        fd = os.open(path.anchor, flags)
        stack.callback(os.close, fd)
        for directory in path.parent.parts[1:]:
            try:
                fd = os.open(directory, flags, dir_fd=fd)
            except OSError as exc:
                raise AgentError("unsafe_path", "Upload directory changed or is unavailable") from exc
            stack.callback(os.close, fd)
        yield path.name, fd


def require_same_entry(leaf, parent_fd, expected):
    current = os.stat(leaf, dir_fd=parent_fd, follow_symlinks=False)
    if reparse(current) or not os.path.samestat(expected, current):
        raise AgentError("source_changed", "Staging entry changed")


def remove_bucket(bucket, expected):
    with staging_entry(bucket) as (leaf, parent_fd):
        require_same_entry(leaf, parent_fd, expected)
        try:
            os.rmdir(leaf, dir_fd=parent_fd)
        except OSError as exc:
            if exc.errno != errno.ENOTEMPTY:
                raise


@contextmanager
def staging_file(root):
    with NamedTemporaryFile(dir=root, prefix=TEMP_PREFIX, delete=False) as handle:
        opened = os.fstat(handle.fileno())
        try:
            if os.name == "posix":
                fcntl.flock(handle, fcntl.LOCK_EX)
            yield handle
        finally:
            if os.name == "nt":
                handle.close()
            try:
                with staging_entry(Path(handle.name)) as (leaf, parent_fd):
                    require_same_entry(leaf, parent_fd, opened)
                    os.unlink(leaf, dir_fd=parent_fd)
            except FileNotFoundError:
                pass


def publish_staged(handle, root, path):
    temp = Path(handle.name)
    opened = os.fstat(handle.fileno())
    if os.name == "nt":
        handle.close()
    with staging_entry(temp) as (source, root_fd):
        require_same_entry(source, root_fd, opened)
        if path.parent == root:
            os.link(source, path.name if root_fd is not None else path, src_dir_fd=root_fd, dst_dir_fd=root_fd)
            return
        bucket = path.parent.name if root_fd is not None else path.parent
        os.mkdir(bucket, mode=0o700, dir_fd=root_fd)
        created = os.stat(bucket, dir_fd=root_fd, follow_symlinks=False)
        try:
            with staging_entry(path) as (leaf, parent_fd):
                actual = os.fstat(parent_fd) if parent_fd is not None else path.parent.lstat()
                if not os.path.samestat(actual, created):
                    raise AgentError("source_changed", "Upload directory changed")
                os.link(source, leaf, src_dir_fd=root_fd, dst_dir_fd=parent_fd)
        except (OSError, AgentError):
            remove_bucket(path.parent, created)
            raise


def stage_upload(service, name, stream):
    """Atomically publish a file from a binary reader or an iterator of byte chunks."""
    service.settings_file.require_current_mount()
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
            service.settings_file.require_current_mount()
            if published_bytes(root) + size > limits["max_total_bytes"]:
                raise AgentError("upload_too_large", "Upload storage limit exceeded")
            identifier = uuid4().hex
            path = storage_path(root, identifier, name)
            publish_staged(handle, root, path)
        return {"root": "uploads", "path": identifier + "-" + name}


def upload_identity(name, info):
    # Preserve exact inode and nanosecond values across a browser round trip.
    return hashlib.sha256(repr((name, fingerprint(info), info.st_ctime_ns)).encode()).hexdigest()


def unlink_reviewed(root, target, public_name, identity, *, temporary=False):
    """Pin staging directories on POSIX so a renamed directory cannot redirect an unlink."""
    with ExitStack() as stack:
        leaf, parent_fd = stack.enter_context(staging_entry(target))
        if target.parent != root:
            bucket = os.fstat(parent_fd) if parent_fd is not None else target.parent.lstat()
        if temporary and os.name == "posix":
            fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
            stack.callback(os.close, fd)
            if upload_identity(public_name, os.fstat(fd)) != identity:
                raise AgentError("source_changed", "Staging file changed")
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return  # The upload is still streaming.
        info = os.stat(leaf, dir_fd=parent_fd, follow_symlinks=False)
        if reparse(info) or not stat.S_ISREG(info.st_mode) or identity != upload_identity(public_name, info):
            raise AgentError("source_changed", "Reviewed upload has changed")
        os.unlink(leaf, dir_fd=parent_fd)
        if target.parent != root:
            remove_bucket(target.parent, bucket)


class UploadService:
    """Inspect attachments under the configured state directory."""

    @capability("read", limit=PAGE_100, offset=OFFSET)
    def list_uploads(self, limit: int = 50, offset: int = 0):
        self.bounds(limit, offset, 100)
        try:
            root = upload_root(self)
        except AgentError as exc:
            if exc.code != "not_found":
                raise
            entries = []
        else:
            entries = sorted((name, info) for name, path, info in stored_files(root)
                             if is_published(root, name, path))
        rows = {}
        now = time.time()
        for name, info in entries[offset:offset + limit]:
            rows[name] = {"path": name, "name": name[33:] if UPLOAD_PREFIX.match(name) else name,
                          "size": info.st_size, "age_seconds": max(0, int(now - info.st_mtime)),
                          "identity": upload_identity(name, info), "uses": []}
        by_id = {name[:32]: row for name, row in rows.items() if UPLOAD_PREFIX.match(name)}
        if rows:
            for use, record in self.store.upload_usage_records():
                for ref in set(referenced_uploads(record)):
                    row = rows.get(ref) or by_id.get(ref)
                    if row and use not in row["uses"]:
                        row["uses"].append(use)
        return {"items": list(rows.values()), "total": len(entries), "max_file_bytes": self.config.uploads["max_file_bytes"]}

    @capability("mutate")
    def discard_upload(self, path: str, identity: str):
        """Discard only the reviewed regular file from private upload staging."""
        root = self.config.state / "subtitle-uploads"
        target = published_path(root, path)
        check_directory(self.config.state)
        with self.store.lock("uploads"):
            self.settings_file.require_current_mount()
            try:
                unlink_reviewed(root, target, path, identity)
            except FileNotFoundError as exc:
                raise AgentError("not_found", "Unknown upload") from exc
        return {"discarded": True}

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
                    try:
                        unlink_reviewed(root, path, name, upload_identity(name, info), temporary=True)
                    except FileNotFoundError:
                        pass  # The writer removed its staging file.
                    except PermissionError as exc:
                        if getattr(exc, "winerror", None) != 32:
                            raise
                elif is_published(root, name, path):
                    expired.append((name, path, upload_identity(name, info)))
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

        for name, path, identity in expired:
            if name not in retained and name.partition("-")[0] not in retained:
                unlink_reviewed(root, path, name, identity)
