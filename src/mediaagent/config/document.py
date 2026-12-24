"""Read, patch and atomically publish a comment-preserving TOML document."""

import errno
import hashlib
import os
import stat
import time
import tomllib
from uuid import uuid4
from collections import defaultdict, deque
from contextlib import contextmanager
from copy import copy
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

import tomlkit
from tomlkit.container import OutOfOrderTableProxy
from tomlkit.items import AoT, Array, InlineTable, String, Whitespace

from ..i18n import msg
from ..errors import AgentError
from ..paths.directories import open_directory, open_private


@dataclass(frozen=True)
class Document:
    raw: bytes
    fingerprint: tuple
    inode: int

    @classmethod
    def read(cls, path):
        with path.open("rb") as stream:
            raw = stream.read()
            info = os.fstat(stream.fileno())
        return cls(raw, (info.st_mtime_ns, info.st_size, hashlib.sha256(raw).hexdigest()), info.st_ino)


def patch(table, target):
    """Recurse through tables, keeping TOML trivia on all unchanged items."""
    for key in list(table):
        if key not in target:
            del table[key]
    for key, value in target.items():
        if key in table:
            patch_item(table, key, value)
        else:
            table[key] = value


def patch_item(container, key, value):
    old = container[key]
    if isinstance(old, dict) and isinstance(value, dict):
        patch(old, value)
    elif isinstance(old, list) and isinstance(value, list) and not (isinstance(old, AoT) and not value):
        try:
            if not patch_array(old, value):
                return
            # Trivia can move a comma behind a comment. Verify the emitted TOML,
            # including the value types, before keeping the in-place edit.
            parsed = tomllib.loads(tomlkit.dumps({"v": old}))
            if tomlkit.dumps(parsed, sort_keys=True) == tomlkit.dumps({"v": value}, sort_keys=True):
                return
        except (tomllib.TOMLDecodeError, tomlkit.exceptions.TOMLKitError, IndexError):
            pass
        container[key] = value
    else:
        plain = old.unwrap() if hasattr(old, "unwrap") else old
        if type(plain) is type(value) and plain == value:
            return
        if isinstance(old, String) and isinstance(value, str):
            try:
                value = String.from_raw(value, old.type)
            except ValueError:
                pass  # A literal string may need to become a basic string.
        container[key] = value


def move_array_items(array, order):
    items = [array[i] for i in order]
    if isinstance(array, AoT):
        for table in items[:-1]:
            if not (table.as_string() or table.trivia.trail).endswith("\n"):
                table.add(tomlkit.nl())
        array[:] = items
        return
    # tomlkit's public list operations leave comments behind. Its pinned Array
    # representation groups each item with its separator and trailing comment.
    slots = list(array._index_map.values())
    groups = array._value
    leading = [groups[start:end] for start, end in zip([0, *(i + 1 for i in slots)], slots)]
    rebuilt = []
    for index, source in enumerate(order):
        slot = copy(groups[slots[index]])
        slot.comment = groups[slots[source]].comment
        rebuilt.extend(leading[source])
        rebuilt.append(slot)
    rebuilt.extend(groups[slots[-1] + 1:])
    for previous, following in zip(rebuilt, rebuilt[1:]):
        if previous.comment and (not following.indent or "\n" not in following.indent.s):
            following.indent = Whitespace("\n" + (following.indent.s if following.indent else ""))
    array._value = rebuilt
    array._reindex()
    for index, item in enumerate(items):
        array[index] = item


def patch_array(array, target):
    def tokens(values):
        return [tomlkit.dumps({"v": value}, sort_keys=True) for value in values]

    before, after = tokens(array.unwrap()), tokens(target)
    if before == after:
        return False
    if len(before) == len(after):
        remaining = defaultdict(deque)
        for i, token in enumerate(before):
            if token != after[i]:
                remaining[token].append(i)
        order = []
        for i, token in enumerate(after):
            if token == before[i]:
                order.append(i)
            else:
                order.append(remaining[token].popleft() if remaining[token] else None)
        if any(i != source for i, source in enumerate(order) if source is not None):
            unused = iter(sorted(i for indices in remaining.values() for i in indices))
            move_array_items(array, [next(unused) if i is None else i for i in order])
        for index, value in enumerate(target):
            patch_item(array, index, value)
        return True
    # Align unchanged elements even when an insertion shifts their indices.
    diff = SequenceMatcher(None, before, after, autojunk=False)
    for tag, start, end, new_start, new_end in reversed(diff.get_opcodes()):
        if tag == "equal":
            continue
        shared = min(end - start, new_end - new_start)
        for offset in range(shared):
            patch_item(array, start + offset, target[new_start + offset])
        if start + shared < end:
            del array[start + shared:end]
        for offset, value in enumerate(target[new_start + shared:new_end]):
            array.insert(start + shared + offset, value)
    return True


def migration_comments(item):
    if item is None or isinstance(item, Whitespace):
        return
    if isinstance(item, OutOfOrderTableProxy):
        for child in item.values():
            yield from migration_comments(child)
        return
    if comment := item.trivia.comment:
        yield comment
    if isinstance(item, dict):
        for _, child in item.value.body:
            yield from migration_comments(child)
    elif isinstance(item, AoT):
        for child in item:
            yield from migration_comments(child)
    elif isinstance(item, Array):
        for group in item._value:
            yield from migration_comments(group.value)
            yield from migration_comments(group.comment)


def render(original, data):
    document = tomlkit.parse(original.decode("utf-8"))
    # Keep annotations from retired destination rules and Plex section IDs
    # alongside their replacement library settings.
    comments = []
    if "libraries" in data.get("library", {}):
        if "destinations" not in data:
            comments.extend(migration_comments(document.get("destinations")))
        if "sections" not in data.get("plex", {}):
            comments.extend(migration_comments(document.get("plex", {}).get("sections")))
    patch(document, data)
    notes = document if isinstance(document.get("library"), InlineTable) else document.get("library")
    for comment in comments:
        notes.add(tomlkit.comment(comment.removeprefix("#").lstrip()))
    return document.as_string().encode()


@contextmanager
def staged(path, content, mode):
    path = Path(os.path.abspath(path))
    with open_directory(path.parent):
        temporary = path.with_name(f".{path.name}.{uuid4().hex}")
        fd = open_private(temporary)
        created = os.fstat(fd)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                if os.name == "posix":
                    os.fchmod(fd, mode)
                os.fsync(fd)
            yield temporary
        finally:
            try:
                if os.path.samestat(temporary.lstat(), created):
                    temporary.unlink()
            except FileNotFoundError:
                pass


def sync_directory(directory):
    if os.name == "posix":
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            try:
                os.fsync(fd)
            except OSError as exc:
                if exc.errno not in {errno.EINVAL, errno.ENOTSUP}:
                    raise
        finally:
            os.close(fd)


def require_current(path, expected):
    if Document.read(path).fingerprint != expected:
        raise AgentError("configuration_changed", msg("config_validation_changed"))


def preserve_owner(fd, info):
    owner = os.fstat(fd)
    if (owner.st_uid, owner.st_gid) != (info.st_uid, info.st_gid):
        try:
            os.fchown(fd, info.st_uid, info.st_gid)
        except (AttributeError, OSError) as exc:
            raise AgentError("configuration", msg("config_file_owner")) from exc


def prepare_replacement(temp, path, expected):
    info = path.lstat()
    if any(not stat.S_ISREG(entry.st_mode) or getattr(entry, "st_file_attributes", 0) & 0x400
           for entry in (info, temp.lstat())):
        raise AgentError("configuration", msg("config_symlink"))
    if (info.st_mtime_ns, info.st_size) != expected[:2]:
        raise AgentError("configuration_changed", msg("config_replace_changed"))
    if os.name == "nt":
        # The staged file already has its private ACL and was flushed through the write handle.
        return
    with temp.open("rb") as stream:
        fd = stream.fileno()
        preserve_owner(fd, info)
        os.fchmod(fd, stat.S_IMODE(info.st_mode))
        os.fsync(fd)


def replace_config(temp, path, state, expected):
    directory = Path(os.path.abspath(state)) / "config-backups"
    directory.mkdir(mode=0o700, exist_ok=True)
    current = Document.read(path)
    if current.fingerprint != expected:
        raise AgentError("configuration_changed", msg("config_validation_changed"))
    require_current(path, expected)
    prepare_replacement(temp, path, expected)
    with staged(directory / "config", current.raw, 0o600) as backup:
        os.replace(backup, directory / f"{time.time_ns():020d}.toml")
    sync_directory(directory)
    require_current(path, expected)
    prepare_replacement(temp, path, expected)
    for older in sorted(directory.glob("*.toml"))[:-20]:
        older.unlink()
    os.replace(temp, path)
