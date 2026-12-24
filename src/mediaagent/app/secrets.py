"""Private credential files and request-local rollback of uncommitted writes."""

import json
import logging
import os
import re
import sqlite3
import tomllib
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from ..i18n import msg
from ..config.catalog import entries
from ..config.document import sync_directory
from ..config.file_service import ALLOCATION, CLEANUP, PENDING, PRIVATE_PENDING, allocation_record, private_volume
from ..config.proposals import file_references
from ..errors import AgentError
from ..integrations.http import contains_secret, open_secret, read_secret_file, secret, secret_directory
from ..paths.directories import open_private

__all__ = ["PRIVATE_REFERENCE", "private_reference", "secret", "write_private_value"]


PRIVATE_REFERENCE = re.compile(
    r"(?:qbittorrent|tmm|plex|tmdb|resource_source)_[a-zA-Z0-9_-]{1,32}_[0-9a-f]{12}_(?:username|password|key|token)"
    r"|model_[a-zA-Z0-9_-]{1,32}_[0-9a-f]{12}_key")


def private_reference(reference):
    if not isinstance(reference, str) or not PRIVATE_REFERENCE.fullmatch(reference):
        raise AgentError("invalid_arguments", msg("app_private_reference"))
    return reference


def credential_values(data):
    for _, (spec, reference) in entries(data):
        if not spec.credential or not reference:
            continue
        try:
            value = (read_secret_file(reference)[0] if spec.path[-1].endswith("_file")
                     else os.environ.get(reference))
        except FileNotFoundError:
            continue
        except (OSError, ValueError, AgentError):
            yield None
        else:
            if value:
                yield value


def public_diagnostic_path(data, path):
    """Only publish an intact path if it can be checked against configured credentials."""
    if not isinstance(path, str) or not path:
        return None
    for value in credential_values(data):
        if value is None or contains_secret(path, [value]):
            return None
    return path


CHAT_CREDENTIALS = ContextVar("settings_chat_credentials")


@contextmanager
def settings_credentials(data):
    """The background chat worker inherits this turn's set through copy_context."""
    token = CHAT_CREDENTIALS.set({value for value in credential_values(data) if value})
    try:
        yield
    finally:
        CHAT_CREDENTIALS.reset(token)


def redact_chat(value):
    """Keep the structure of the conversation and replace private text at the model boundary."""
    if isinstance(value, dict):
        return {key: redact_chat(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_chat(item) for item in value]
    if not isinstance(value, str):
        return value
    for credential in sorted(CHAT_CREDENTIALS.get(), key=len, reverse=True):
        # Context and tool results are JSON text. Keep unrelated URL escapes intact.
        escaped = json.dumps(credential, ensure_ascii=False)[1:-1]
        value = value.replace(escaped, "[redacted]").replace(credential, "[redacted]")
        if contains_secret(value, [credential], reject_unresolved=False):
            value = re.sub("".join(encoded_char(c) for c in credential), "[redacted]", value)
            if contains_secret(value, [credential], reject_unresolved=False):
                return "[redacted]"
    return value


def encoded_char(char):
    """A URL may percent-encode any subset of a credential's UTF-8 bytes."""
    encoded = "".join(f"%(?:25){{0,2}}{byte:02x}" for byte in char.encode())
    literal = "[ +]|%(?:25)?2[bB]" if char == " " else re.escape(char)
    return f"(?:{literal}|(?i:{encoded}))"


def public_setting_value(data, key, value):
    """A saved downloader path can contain credentials echoed by the provider."""
    if key.startswith("qbittorrent.") and key.endswith(".mappings") and value:
        return [{**row, "remote": public_diagnostic_path(data, row["remote"])} for row in value]
    return value


def private_value_provided(reference):
    try:
        return bool(read_secret_file(reference)[0])
    except (OSError, ValueError, AgentError):
        return False


def file_identity(info):
    # Detect both atomic replacements and in-place edits without reading the value.
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def private_file_identity(reference):
    try:
        with open_secret(reference) as handle:
            return file_identity(os.fstat(handle.fileno()))
    except FileNotFoundError:
        return None
    except OSError:
        raise AgentError("invalid_state", msg("app_private_file")) from None


_REPLACE_ANY = object()
logger = logging.getLogger(__name__)


def matches(path, identity):
    try:
        return identity is not None and file_identity(path.lstat())[:4] == identity[:4]
    except FileNotFoundError:
        return False


def remove_written(path, identity):
    if matches(path, identity):
        path.unlink()


def create_exclusive(target, value):
    """Create a new credential file without ever replacing an existing one."""
    try:
        descriptor = open_private(target)
    except FileExistsError:
        raise AgentError("invalid_state", msg("app_private_exists")) from None
    identity = None
    try:
        try:
            with os.fdopen(descriptor, "wb", closefd=False) as handle:
                handle.write(value)
                handle.flush()
                info = os.fstat(descriptor)
                if os.name == "posix":
                    os.utime(descriptor, ns=(info.st_atime_ns, info.st_mtime_ns - 1))
                # An editor can modify the file while fsync is in progress.
                identity = file_identity(os.fstat(descriptor))
                os.fsync(descriptor)
        finally:
            if identity is None:
                identity = file_identity(os.fstat(descriptor))
            os.close(descriptor)
    except BaseException:
        remove_written(target, identity)
        raise
    # Windows may not expose the final mtime until the write handle closes.
    current = file_identity(target.lstat())
    fields = 3 if os.name == "nt" else len(identity)
    if current[:fields] != identity[:fields]:
        raise AgentError("invalid_state", msg("app_credential_changed"))
    return current


def private_bytes(value):
    if isinstance(value, str):
        value = value.encode()
    if not isinstance(value, bytes) or not 1 <= len(value) <= 8192:
        raise AgentError("invalid_arguments", msg("app_private_length"))
    return value


def private_entry(reference, previous=None, owner=None):
    return {"id": uuid.uuid4().hex, "reference": private_reference(reference), "previous": previous, "owner": owner}


def input_paths(entry):
    directory = secret_directory()
    stem = ".input-" + uuid.UUID(hex=entry["id"]).hex
    return directory / private_reference(entry["reference"]), directory / (stem + ".new"), directory / (stem + ".old")


def publish_private_input(entry, value):
    target, candidate, backup = input_paths(entry)
    data = private_bytes(value)
    if entry["previous"] is None:
        entry["written"] = create_exclusive(target, data)
    else:
        with open_secret(entry["reference"]) as handle:
            if file_identity(os.fstat(handle.fileno())) != entry["previous"]:
                raise AgentError("invalid_state", msg("app_credential_changed"))
            entry["backup"] = create_exclusive(backup, handle.read(8193))
        entry["candidate"] = create_exclusive(candidate, data)
        if private_file_identity(entry["reference"]) != entry["previous"]:
            raise AgentError("invalid_state", msg("app_credential_changed"))
        os.replace(candidate, target)
        entry["written"] = entry["candidate"]
    sync_directory(target.parent)
    identity = private_file_identity(entry["reference"])
    if not identity or identity[:4] != entry["written"][:4]:
        raise AgentError("invalid_state", msg("app_credential_changed"))
    return identity


def abort_private_write(store, journal):
    # An editor may have adopted a staged credential while verification ran.
    try:
        live = set(file_references(tomllib.loads(Path(journal["path"]).read_text(encoding="utf-8"))))
    except (OSError, ValueError):
        return  # Leave the journal for recovery when the live references are unknown.
    markers = []
    leftovers = []
    for entry in journal["files"]:
        target, candidate, backup = input_paths(entry)
        unconfirmed = "written" in entry
        if entry["reference"] not in live and matches(target, entry.get("written")):
            if entry["previous"] is None:
                target.unlink()
                unconfirmed = False
            elif matches(backup, entry.get("backup")):
                os.replace(backup, target)
                unconfirmed = False
                markers.append(("setup:staged:" + entry["reference"],
                                {"proposal": entry["owner"], "file": file_identity(target.lstat())}))
        remove_written(candidate, entry.get("candidate"))
        remove_written(backup, entry.get("backup"))
        if unconfirmed or candidate.exists() or backup.exists() or (entry["previous"] is None and target.exists()):
            leftovers.append(entry["reference"])
    sync_directory(secret_directory())
    if leftovers:
        allocation = allocation_record(journal, "abandoned")
        allocation["references"] = leftovers
        markers.append((ALLOCATION + journal["id"], allocation))
    store.remember_many(markers, forget=[PRIVATE_PENDING])


@contextmanager
def private_write(store, path, entries, values):
    volume = private_volume()
    if volume is None:
        raise AgentError("configuration", msg("app_credential_folder"))
    journal = {"id": uuid.uuid4().hex, "path": str(path), "volume": volume,
               "files": [dict(entry) for entry in entries]}
    store.remember(PRIVATE_PENDING, journal)
    try:
        written = [publish_private_input(entry, value) for entry, value in zip(journal["files"], values, strict=True)]
        yield journal, written
    except BaseException:
        # A still-pending TOML replacement could already reference these files.
        if (private_volume() == volume and store.recall(PRIVATE_PENDING) and not store.recall(PENDING)):
            abort_private_write(store, journal)
        raise


def retry_private_cleanup(store, path):
    try:
        for scope, entry, _ in store.recall_all(CLEANUP):
            if entry["volume"] != private_volume() or entry["path"] != str(path):
                continue
            backup = input_paths(entry)[2]
            try:
                remove_written(backup, entry["backup"])
                sync_directory(backup.parent)
                store.remember_many([], forget=[scope])
            except OSError:
                logger.warning("Private backup cleanup deferred for %s", entry["reference"])
    except (OSError, sqlite3.Error):
        logger.warning("Private backup cleanup deferred")


def write_private_value(reference, value, *, expected_file=_REPLACE_ANY):
    """Atomically store one credential under its generated reference in the secret directory.

    Used by terminal private-input. Proposal and settings writes also journal their publication.
    """
    private_reference(reference)
    value = private_bytes(value)
    if private_volume() is None:
        raise AgentError("configuration", msg("app_credential_folder"))
    directory = secret_directory()
    target = directory / reference
    if expected_file is None:
        return create_exclusive(target, value)
    # Validate the existing file even for an explicit operator replacement.
    current = private_file_identity(reference)
    if expected_file is not _REPLACE_ANY and current != expected_file:
        raise AgentError("invalid_state", msg("app_credential_changed"))
    temp = directory / (".private-" + uuid.uuid4().hex)
    identity = create_exclusive(temp, value)
    try:
        if (not matches(temp, identity)
                or expected_file is not _REPLACE_ANY and private_file_identity(reference) != expected_file):
            raise AgentError("invalid_state", msg("app_credential_changed"))
        os.replace(temp, target)
        sync_directory(directory)
        current = private_file_identity(reference)
        if not current or current[:4] != identity[:4]:
            raise AgentError("invalid_state", msg("app_credential_changed"))
        return current
    finally:
        remove_written(temp, identity)
