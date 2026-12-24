"""No-overwrite transfers. The journal records intent before each rename or unlink."""

import errno
import hashlib
import os
import shutil
import stat

from ..domain import MEDIA
from ..errors import AgentError
from ..i18n import msg
from .files import IN_PLACE_EXTENSIONS, reparse
from .operations import directory_id, entry_id, flush_directory, rename_exclusive as _rename


def _changed(path):
    return AgentError("target_changed", msg("fs_transfer_changed", path=path.name))


def _entry(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if reparse(info) or not stat.S_ISREG(info.st_mode) or not info.st_ino:
        raise _changed(path)
    return entry_id(info, path)


def _verify(path, expected, *, renamed=False):
    observed = _entry(path)
    # A successful rename changes ctime. Only tolerate that in the uncommitted rename window.
    if not observed or not expected or (observed != expected and not (renamed and observed[:-1] == expected[:-1])):
        raise _changed(path)
    return observed


def _digest(path, expected):
    _verify(path, expected)
    with path.open("rb") as stream:
        if entry_id(os.fstat(stream.fileno()), path) != expected:
            raise _changed(path)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    _verify(path, expected)
    return digest


class Transfer:
    def __init__(self, executor, plan, ordinal):
        self.executor, self.plan, self.ordinal = executor, plan, ordinal
        self.files, self.store = executor.files, executor.store
        self.item = item = plan.items[ordinal]
        self.mode = item.mode
        self.key = f"transfer:{plan.id}:{ordinal}"
        self.receipt = self.store.recall(self.key) or {}
        self.library = executor._library(plan)
        if (item.root == "library") != (self.mode == "in_place"):
            raise AgentError("unsafe_path", msg("fs_relative_path"))
        self.source = self.files.path(self.files.root(item.root), item.source)
        self.target = self.files.path(self.library, item.target)
        allowed = IN_PLACE_EXTENSIONS if self.mode == "in_place" else MEDIA
        if (self.source.suffix.lower() not in allowed or self.source.suffix.lower() != self.target.suffix.lower()
                or self.mode == "in_place" and self.source.parent != self.target.parent
                or item.source == item.target and self.mode == "in_place"):
            raise AgentError("invalid_media", msg("fs_same_extension"))
        self.temp = self.target.with_name(f".mediaagent-{plan.id}-{ordinal}.tmp")
        self.back = self.source.with_name(f".mediaagent-{plan.id}-{ordinal}.back")
        if self.receipt:
            self._parents()

    def _parents(self):
        self.executor._library(self.plan)
        self.files.path(self.files.root(self.item.root), self.item.source)
        self.files.path(self.library, self.item.target)
        if (directory_id(self.source.parent) != self.receipt.get("source_parent")
                or directory_id(self.target.parent) != self.receipt.get("target_parent")):
            raise AgentError("storage_unavailable", msg("fs_transfer_directory"))

    def _save(self, progress, **values):
        progress.update(values)
        self.store.remember(self.key, self.receipt)

    def _check_move(self):
        self.executor.check_configuration()
        if self.executor.check_move:
            self.executor.check_move(self.item)
        if self.mode == "move" and self.source.lstat().st_nlink != 1:
            raise AgentError("source_changed", msg("fs_transfer_linked"))

    def _original(self):
        try:
            self.files.source(self.item)
        except FileNotFoundError as exc:
            raise AgentError("source_changed", msg("missing_source", source=self.item.source)) from exc
        if self.receipt:
            return _verify(self.source, self.receipt.get("original"))
        return _entry(self.source)

    def _free(self, path, *, reverse=False):
        if not os.path.lexists(path):
            return
        if self.mode == "in_place":
            # Swaps and case-only renames are safe only if this entry itself will be staged.
            info = _entry(path)
            for other in self.plan.items:
                name = other.target if reverse else other.source
                if tuple(info[1:5]) != other.fingerprint:
                    continue
                selected = self.library / name
                if selected.name == path.name and selected.parent == path.parent:
                    return
                if (selected.as_posix().casefold() == path.as_posix().casefold()
                        and path.name not in os.listdir(path.parent)):
                    return
        raise AgentError("target_conflict", msg("fs_target_exists", target=path.name))

    @staticmethod
    def _position(progress, temp, target):
        """Recover an interrupted rename using the previously saved inode and content stamp."""
        if "placed" in progress:
            return target, _verify(target, progress["placed"])
        if "staged" in progress:
            if os.path.lexists(temp):
                return temp, _verify(temp, progress["staged"])
            return target, _verify(target, progress["staged"], renamed=True)
        if "renaming" in progress and os.path.lexists(temp):
            return temp, _verify(temp, progress["renaming"], renamed=True)
        return None, None

    def inspect(self):
        position, _ = self._position(self.receipt, self.temp, self.target)
        if self.plan.operations.get(self.ordinal) == "applied" and "placed" not in self.receipt:
            raise _changed(self.target)
        if position is None or self.mode == "copy":
            self._original()
            if self.mode == "move" and self.source.lstat().st_nlink != 1:
                raise AgentError("source_changed", msg("fs_transfer_linked"))
        if position != self.target:
            self._free(self.target)
        if position is None and os.path.lexists(self.temp):
            if _entry(self.temp)[1:3] != self.receipt.get("writing"):
                raise _changed(self.temp)
        if self.mode == "move" and position and os.path.lexists(self.source):
            if self.receipt.get("removed") or not self.receipt.get("copied"):
                raise _changed(self.source)
            self._original()
        if self.mode == "in_place" and position:
            self._free(self.source, reverse=True)
        return position == self.target

    def _copy(self, progress, source, expected, temp):
        # A retry may append only to our own file, after checking that all existing bytes match.
        writing = progress.get("writing")
        partial = _entry(temp)
        if partial and (partial[1:3] != writing or partial[3] > expected[3] or temp.lstat().st_nlink != 1):
            raise _changed(temp)
        completed = partial[3] if partial else 0
        if shutil.disk_usage(temp.parent).free < expected[3] - completed:
            raise AgentError("storage_unavailable", msg("fs_transfer_space"))
        _verify(source, expected)
        digest = hashlib.sha256()
        with source.open("rb") as src, temp.open("r+b" if partial else "xb") as dst:
            current = entry_id(os.fstat(dst.fileno()), temp)
            if entry_id(os.fstat(src.fileno()), source) != expected or partial and current != partial:
                raise _changed(source)
            if not partial:
                self._save(progress, writing=current[1:3], copied=True)
            while block := src.read(1024 * 1024):
                digest.update(block)
                prefix = min(completed, len(block))
                if prefix and dst.read(prefix) != block[:prefix]:
                    raise _changed(temp)
                completed -= prefix
                if len(block) > prefix:
                    dst.write(block[prefix:])
            dst.flush()
            os.fsync(dst.fileno())
        # The last write timestamp can advance when Windows closes the write handle.
        result = _entry(temp)
        if not result or result[1:3] != current[1:3] or result[3] != expected[3]:
            raise _changed(temp)
        _verify(source, expected)
        self._save(progress, staged=result, sha256=digest.hexdigest())

    def _stage(self, progress, source, expected, temp, target, *, reverse=False):
        self._parents()
        position, stamp = self._position(progress, temp, target)
        if position:
            if "staged" not in progress:
                self._save(progress, staged=stamp)
            return
        _verify(source, expected)
        if self.mode != "copy" and not progress.get("copied"):
            if os.path.lexists(temp):
                raise _changed(temp)
            self._save(progress, renaming=expected)
            if not reverse:
                self._check_move()
            self._parents()
            _verify(source, expected)
            try:
                _rename(source, temp)
            except OSError as exc:
                if self.mode == "in_place" or (exc.errno != errno.EXDEV and getattr(exc, "winerror", None) != 17):
                    raise
                progress.pop("renaming")
            else:
                self._save(progress, staged=_verify(temp, expected, renamed=True))
                return
        self._copy(progress, source, expected, temp)

    def _publish(self, progress, source, expected, temp, target, *, reverse=False):
        self._parents()
        position, stamp = self._position(progress, temp, target)
        if progress.get("copied") and _digest(position, stamp) != progress["sha256"]:
            raise _changed(position)
        if position == temp:
            if progress.get("copied"):
                _verify(source, expected)
            self._parents()
            _verify(temp, stamp)
            _rename(temp, target)
            stamp = _verify(target, stamp, renamed=True)
        self._save(progress, placed=stamp)
        if self.mode != "copy" and progress.get("copied"):
            if os.path.lexists(source):
                if progress.get("removed") or _digest(source, expected) != progress["sha256"]:
                    raise _changed(source)
                if not reverse:
                    self._check_move()
                self._parents()
                _verify(target, stamp)
                _verify(source, expected)
                source.unlink()
                flush_directory(source.parent)
            self._save(progress, removed=True)
        self._parents()
        _verify(target, stamp)

    def stage(self):
        if not self.receipt:
            original = self._original()
            self.files.path(self.library, self.item.target, create=True)
            self._save(self.receipt, original=original, source_parent=directory_id(self.source.parent),
                       target_parent=directory_id(self.target.parent))
        self._stage(self.receipt, self.source, self.receipt["original"], self.temp, self.target)

    def publish(self):
        self._publish(self.receipt, self.source, self.receipt["original"], self.temp, self.target)

    def undo_entries(self, state):
        """Only offer the exact copy or rename we own, including a staged file after interruption."""
        receipt = self.receipt
        if not receipt:
            if state == "applying":
                self._original()
                return []
            raise _changed(self.target)
        reverse = receipt.get("reverse")
        if reverse:
            entry = reverse["entry"]
            saved = self.library / entry["path"]
            if entry["kind"] == "restore":
                position, _ = self._position(reverse, self.back, self.source)
                if position != self.source:
                    self._free(self.source, reverse=True)
                if not position or reverse.get("copied") and os.path.lexists(saved):
                    _verify(saved, reverse["original"])
            else:
                self._original()
                if os.path.lexists(saved):
                    _verify(saved, reverse["original"])
            return [entry]
        position, stamp = self._position(receipt, self.temp, self.target)
        if not position:
            self._original()
            if state != "applying":
                raise _changed(self.target)
            if not os.path.lexists(self.temp):
                return []
            position, stamp = self.temp, _entry(self.temp)
            if stamp[1:3] != receipt.get("writing"):
                raise _changed(position)
            # An interrupted copy is removable only while its bytes are a prefix of the source.
            with self.source.open("rb") as src, position.open("rb") as dst:
                while block := dst.read(1024 * 1024):
                    if block != src.read(len(block)):
                        raise _changed(position)
        if receipt.get("sha256") and _digest(position, stamp) != receipt["sha256"]:
            raise _changed(position)
        remove = self.mode == "copy" or (receipt.get("copied") and not receipt.get("removed")
                                         and os.path.lexists(self.source))
        if remove:
            self._original()
        else:
            self._free(self.source, reverse=True)
        return [{"path": position.relative_to(self.library).as_posix(), "kind": "remove" if remove else "restore",
                 "root": self.item.root, "source": self.item.source, "identity": ":".join(map(str, stamp))}]

    def stage_undo(self, entry):
        reverse = self.receipt.setdefault("reverse", {})
        path = self.files.path(self.library, entry["path"])
        if not reverse:
            expected = [int(value) for value in entry["identity"].split(":")]
            _verify(path, expected)
            self._save(reverse, entry=entry, original=expected)
        if entry["kind"] == "restore":
            self._stage(reverse, path, reverse["original"], self.back, self.source, reverse=True)

    def undo(self, entry):
        reverse = self.receipt["reverse"]
        path = self.files.path(self.library, entry["path"])
        if entry["kind"] == "restore":
            self._publish(reverse, path, reverse["original"], self.back, self.source, reverse=True)
        else:
            self._parents()
            self._original()
            if os.path.lexists(path):
                _verify(path, reverse["original"])
                path.unlink()
                flush_directory(path.parent)
        self._parents()
