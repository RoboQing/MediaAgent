"""The settings transaction boundary, shared by reload, local edits and reviewed proposals."""

import errno
import hashlib
import hmac
import secrets
import math
import os
import re
import sqlite3
import tempfile
import time
import tomllib
import uuid
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from copy import deepcopy
from pathlib import Path

from ..i18n import msg
from .libraries import explicit_layout
from ..integrations.http import secret, secret_directory, secret_reference
from ..errors import AgentError, HardlinkCrossMount, PlanImpact, SettingError
from ..paths import topology
from ..library.operations import rename_exclusive
from ..paths.directories import open_directory
from ..store.store import AUDIT_INTERFACE, Store, encode
from . import document
from .catalog import CATALOG, LIBRARY_MESSAGES, DEPLOYMENT, display, key_parts, lookup, visible_entries
from .settings import Config, LEGACY_CONFIG, require_unique_mappings

PLAN_ACK = ContextVar("plan_ack", default=None)


@contextmanager
def confirm_plan_impact(token):
    context = PLAN_ACK.set(token)
    try:
        yield
    finally:
        PLAN_ACK.reset(context)


CALL_AUDIENCE = ContextVar("settings_audience", default="operator")
# Supplied only by the authenticated transport. Resolve under the setup lock so a
# queued operation cannot use an expired or revoked session.
CONFIRMATION_CHECK = ContextVar("web_confirmation_check", default=None)


def require_confirmation(db=None):
    audience = CALL_AUDIENCE.get()
    if audience == "operator":
        return False
    if audience != "web":
        raise AgentError("permission_denied", msg("config_admin"), details={"reason": "administrator"})
    check = CONFIRMATION_CHECK.get()
    if check is None or not check(db):
        raise AgentError("confirmation_required", msg("config_confirm_password"))
    return True


def needs_confirmation(keys, *, proposal=False):
    return any(spec and (spec.tier == "confirm" or spec.tier == "verified" and not proposal) for spec in (lookup(key_parts(key)) for key in keys))


MIGRATED = "settings:migrated-v0.2"
SNAPSHOT = "settings:observed"
PLEX_PROVISIONAL = "path_detection:plex:provisional"
HISTORY = "settings:history:"
PENDING = "settings:pending"
DESKTOP_PENDING = "settings:desktop_pending"
PRIVATE_PENDING = "settings:private_pending"
ALLOCATION = "settings:allocation:"
CLEANUP = "settings:private_cleanup:"


def private_volume():
    try:
        path = Path(os.path.abspath(secret_directory()))
        with open_directory(path) as directory:
            info = os.fstat(directory) if isinstance(directory, int) else path.lstat()
            return [info.st_dev, info.st_ino] if info.st_ino else None
    except OSError:
        return None


def allocation_record(journal, status):
    return {"status": status, "volume": journal["volume"], "path": journal["path"],
            "references": [entry["reference"] for entry in journal["files"]]}


INVALID = (ValueError, TypeError, AttributeError, KeyError, OSError, AgentError)


STORAGE_ERRORS = (sqlite3.Error,) + INVALID


def flattened(data):
    return {key: value for key, (_, value) in visible_entries(data)}


def differences(before, after):
    return sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))


def different_paths(before, after, path=()):
    """Compare the entire round trip, including empty tables and uncatalogued user keys."""
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(before.keys() | after.keys()):
            child = (*path, key)
            if key not in before or key not in after:
                yield display(child)
            else:
                yield from different_paths(before[key], after[key], child)
    elif isinstance(before, list) and isinstance(after, list):
        if len(before) != len(after) or any(list(different_paths(a, b, path)) for a, b in zip(before, after)):
            yield display(path)
    elif type(before) is not type(after) or before != after:
        if not (isinstance(before, float) and isinstance(after, float) and math.isnan(before) and math.isnan(after)):
            yield display(path)


def assign(data, key, value):
    *parents, leaf = key_parts(key)
    table = data
    for part in parents:
        if value is None and part not in table:
            return
        table = table.setdefault(part, {})
    if value is None:
        table.pop(leaf, None)
    else:
        table[leaf] = value


def record(db, scope, value):
    db.execute("INSERT OR REPLACE INTO memory VALUES (?, ?, ?)", (scope, encode(value), time.time()))


def instance_guards(keys, values):
    prefixes = set()
    for key in keys:
        path = key_parts(key)
        if path[:2] == ("intelligence", "backends"):
            prefixes.add(display(path[:3]) + ".")
        elif path[0] in {"qbittorrent", "tmm", "plex", "tmdb", "resource_source", "plugins"}:
            prefixes.add(display(path[:2] if path[0] == "qbittorrent" else path[:1]) + ".")
    return {prefix: hashlib.sha256(encode({k: v for k, v in values.items()
                                          if k.startswith(prefix)}).encode()).hexdigest()
            for prefix in prefixes}


def section_transitions(before, after):
    from .proposals import subject_hash
    changes = {}
    for subject in before.keys() ^ after.keys():
        absent = subject_hash({}, subject, resolve_endpoint=False)
        changes[subject] = {"before": {"exists": subject in before, "fingerprint": before.get(subject, absent)},
                            "after": {"exists": subject in after, "fingerprint": after.get(subject, absent)}}
    return changes


def history_entry(source, before, after, before_endpoints, after_endpoints, proposal=None):
    from .proposals import endpoint_record, endpoint_subjects, integration_path, reference_bindings

    def observed(records, values, subject):
        value = records.get(subject)
        if isinstance(value, dict):
            return value
        # Older snapshots hold the full tuple and the configuration at observation time.
        prefix = integration_path(*subject.split(":", 1))
        return endpoint_record(value, values.get(display((*prefix, "url_env"))))

    keys = differences(before, after)
    return {"id": uuid.uuid4().hex, "time": time.time(), "source": source,
            "interface": AUDIT_INTERFACE.get() or source, "keys": keys,
            "instance_guards": instance_guards(keys, after),
            "bindings": reference_bindings(before, keys),
            "endpoints": {subject: {"before": observed(before_endpoints, before, subject),
                                    "after": observed(after_endpoints, after, subject)}
                          for subject in endpoint_subjects(keys)},
            "before": {k: before.get(k) for k in keys}, "after": {k: after.get(k) for k in keys},
            **({"proposal_id": proposal} if proposal else {})}


def redact_history_urls(entry):
    from .proposals import endpoint_key, endpoint_origin
    originals = {}
    for side in ("before", "after"):
        for key, value in (entry.get(side) or {}).items():
            if value and (spec := lookup(key_parts(key))) and spec.path[-1] in {"url", "mcp_url"}:
                try:
                    origin = endpoint_origin(endpoint_key(value))
                except ValueError:
                    origin = None
                if origin != value:
                    originals.setdefault(side, {})[key] = value
                    entry[side][key] = origin
    return originals


def restored_sources(entry, config):
    """Bind source-specific rules restored by undo to their original locations."""
    sources = set()
    for key in ("preferences.corrections", "preferences.ignore"):
        before, after = entry["before"].get(key) or [], entry["after"].get(key) or []
        sources.update(rule["source"] for rule in before if "source" in rule and rule not in after)
    if not sources:
        return None
    space = config.data.get("pathspace", {})
    locations = {}
    for source in sources:
        root = space.get("roots", {}).get(source, {})
        storage = space.get("storages", {}).get(root.get("storage"), {})
        locations[source] = (str(config.roots.get(source)), config.mount_markers.get(source), root, storage.get("physical"))
    return hashlib.sha256(encode(locations).encode()).hexdigest()


def history_records(entry, runtime):
    from .proposals import plex_connection_stamp
    if "library.libraries" in entry["keys"]:
        entry["plex_endpoint"] = plex_connection_stamp(runtime.data)
    if sources := restored_sources(entry, runtime):
        entry["correction_sources"] = sources
    # Keep literal config values needed by undo outside the readable change history.
    originals = redact_history_urls(entry)
    records = {HISTORY + entry["id"]: entry}
    if {"plex.url", "plex.url_env", "plex.token_env", "plex.token_file", "plex.visible_root", "library.libraries",
        "library.path"}.intersection(entry["keys"]):
        records[PLEX_PROVISIONAL] = None
    if originals:
        records["settings:undo_urls:" + entry["id"]] = originals
    return records


def public_history(entry):
    from .proposals import integration_path
    redact_history_urls(entry)
    entry.pop("plex_endpoint", None)
    entry.pop("correction_sources", None)
    for side in ("before", "after"):
        for row in (entry.get(side) or {}).get("library.libraries") or []:
            if "plex_section" in row:
                row["plex_section"] = str(row["plex_section"])
    for subject, sides in entry.get("endpoints", {}).items():
        for side, value in sides.items():
            if isinstance(value, dict):
                sides[side] = value["display"]
            else:
                # Legacy tuples lack provenance when url_env was unchanged.
                prefix = integration_path(*subject.split(":", 1))
                sides[side] = entry[side].get(display((*prefix, "url_env")))
    return entry


def hardlink_storage_error(config):
    if config.link_mode == "hardlink" and config.library:
        mounts = topology.local_mounts()
        for root in config.roots.values():
            if topology.different_mounts(root, config.library, mounts):
                exc = HardlinkCrossMount(root, config.library)
                return {"location": "library.link_mode", "code": exc.code, "message": str(exc)}
    return None


def configuration_error(detail):
    error = AgentError("configuration", detail["message"])
    error.location = detail["location"]
    return error


def file_error(path, exc):
    # The TOML parser may quote input in its diagnostic; expose the position independently.
    if isinstance(exc, tomllib.TOMLDecodeError):
        match = re.search(r"\(at (line \d+, column \d+|end of document)\)$", str(exc))
        location = match[1] if match else "TOML"
        reason = msg("config_invalid_toml")
    else:
        reason = str(exc) if isinstance(exc, AgentError) else msg("unreadable_config")
        key = re.match(r"[a-z][a-z0-9_]*(?:\.[a-zA-Z0-9_-]+)*", reason)
        location = getattr(exc, "location", key[0] if key else str(path))
    return {"path": str(path), "location": location, "message": reason}


@contextmanager
def setting_errors(paths, reason, code="configuration"):
    """Errors below this boundary can contain submitted paths or provider responses."""
    try:
        yield
    except SettingError:
        raise
    except Exception as exc:
        location = ", ".join(sorted(paths)) or "configuration"
        raise SettingError(exc.code if isinstance(exc, AgentError) else code, location, reason) from None


EDITABLE_WEB_KEYS = frozenset(path[1] for path, spec in CATALOG.items() if path[0] == "web" and not spec.deployment)


def deployment_settings(data):
    """Listener and other startup settings, excluding editable WebUI access settings."""
    sections = {key: data[key] for key in DEPLOYMENT if key in data}
    web = dict(sections.pop("web", {}))
    for key in EDITABLE_WEB_KEYS:
        web.pop(key, None)
    if web:
        sections["web"] = web
    return sections


def desktop_stamp(path, file):
    return {"path": str(path), "inode": file.inode, "fingerprint": list(file.fingerprint)}


class SettingsFile:
    @staticmethod
    def create_desktop_file(path):
        """Exclusively create a private empty document for a new desktop profile."""
        config = Config(path, load=False)
        filename = Path(os.path.abspath(config.filename))
        if filename.is_symlink():
            raise AgentError("unsafe_path", msg("desktop_config"))
        if filename.exists():
            return None
        store = Store(config.state)
        with store.lock("setup"):
            if filename.exists():
                return None
            # Record ownership before exposing an empty file. A crash must not turn
            # a new profile into an existing, deliberately blank configuration.
            with document.staged(filename, b"", 0o600) as temp:
                created = desktop_stamp(filename, document.Document.read(temp))
                store.remember(DESKTOP_PENDING, created)
                try:
                    rename_exclusive(temp, filename)
                except AgentError as exc:
                    if exc.code != "target_changed":
                        raise
                    store.remember_many([], forget=[DESKTOP_PENDING])
                    return None
                return created

    def desktop_defaults(self, created):
        def matches():
            current = document.Document.read(self.path)
            return not current.raw and desktop_stamp(self.path, current) == pending

        def prepare(target, parsed):
            if not matches() or target:
                raise AgentError("configuration_changed", msg("fs_reload_config"))
            target["library"] = {"link_mode": "copy", "metadata": "builtin"}

        with self.store.lock("setup"):
            pending = self.store.recall(DESKTOP_PENDING)
            if not pending or pending["path"] != str(self.path):
                return
            if created is not None and created != pending:
                raise AgentError("configuration_changed", msg("fs_reload_config"))
            if created is None and not matches():
                self.store.remember_many([], forget=[DESKTOP_PENDING])
                return
            self.write_locked(prepare, "desktop", setting_paths=("library.link_mode", "library.metadata"),
                              forget=[DESKTOP_PENDING])

    def __init__(self, service, config):
        self.config, self.store = config, service.store
        self.runtime_locked = set()
        self.plan_impact = service.pending_plan_impact
        self.check_verification_stamps = service.check_verification_stamps
        self.path = self.config.filename
        self.deployment = deployment_settings(self.config.base)
        self.stat_key = self.fingerprint = self.error = self.migration_error = None
        self.legacy = None
        self.restart_required = False

    def writable(self):
        return self.read_only_reason() is None

    def mixed_layout(self, inspected=None):
        if self.path != LEGACY_CONFIG:
            return False
        if self.store is not None:
            return bool(self.store.recall(MIGRATED))
        return inspected is not None and bool(Store.recall_existing(inspected.state, MIGRATED))

    def with_legacy(self, candidate):
        """Apply the legacy overlay only after validating the file that locates the store."""
        legacy = self.legacy
        if self.store is None and not Store.recall_existing(candidate.state, MIGRATED):
            legacy = Store.recall_existing(candidate.state, "setup:active")
        if legacy:
            candidate = self.config.candidate(candidate.effective_data(legacy))
            candidate.validate_references()
        return candidate

    def checked_config(self, data, listeners, *, check_hardlinks=True):
        """Validate the whole file before consulting any state or legacy settings."""
        error = None
        for section in ("web", "mcp", "goal_mcp"):
            if section != "web" and section not in data:
                listeners[section] = {"status": "unconfigured"}
                continue
            try:
                listener_config = self.config.candidate({section: data.get(section, {})})
                listener_config.validate_file()
                listeners[section] = listener_config.validate_listener(section)
            except INVALID as exc:
                detail = file_error(self.path, exc)
                if not detail["location"].startswith(section):
                    detail["location"] = section
                listeners[section] = {"status": "error", **detail}
                error = error or detail
        if error:
            raise configuration_error(error)
        candidate = self.config.candidate(data)
        candidate.validate_file()
        candidate.validate_references()
        if self.mixed_layout(candidate):
            return candidate, {"location": str(self.path), "message": msg("config_mixed_layout"), "mixed_layout": True}
        candidate = self.with_legacy(candidate)
        return candidate, hardlink_storage_error(candidate) if check_hardlinks else None

    def inspection_config(self, *, loaded=False, check_hardlinks=True):
        """Inspect the file or the worker's just-loaded settings without publishing a snapshot."""
        try:
            file = None if loaded else document.Document.read(self.path)
            data = self.config.base if loaded else tomllib.loads(file.raw.decode())
            parsed, problem = self.checked_config(data, {}, check_hardlinks=check_hardlinks)
        except INVALID as exc:
            raise configuration_error(file_error(self.path, exc)) from None
        if problem:
            raise configuration_error(problem)
        changed = self.restart_required if loaded else deployment_settings(data) != self.deployment
        if changed:
            raise AgentError("configuration_changed", msg("config_deployment_changed"))
        if loaded:
            return self.config
        parsed.fingerprint = file.fingerprint
        return parsed

    def require_current_mount(self):
        if self.mixed_layout():
            raise AgentError("configuration", msg("config_mixed_layout"))

    def read_only_reason(self):
        if self.mixed_layout():
            return msg("config_mixed_layout")
        if self.store is not None and (pending := self.store.recall(PRIVATE_PENDING)) and not self.matches_volume(pending):
            return msg("config_pending_volume")
        if self.restart_required:
            return msg("config_restart")
        if self.path.is_symlink():
            return msg("config_symlink")
        if self.migration_error:
            return self.migration_error
        parent = self.path.parent
        if (self.path == LEGACY_CONFIG or not parent.is_dir() or not parent.stat().st_mode & 0o222
                or not os.access(parent, os.W_OK | os.X_OK)):
            return msg("config_read_only")
        try:
            info = self.path.lstat()
            if hasattr(os, "geteuid") and (info.st_uid, info.st_gid) != (os.geteuid(), os.getegid()):
                # Capabilities, supplementary groups and NAS ownership mappings vary by mount.
                with tempfile.TemporaryFile(dir=parent) as probe:
                    document.preserve_owner(probe.fileno(), info)
        except AgentError as exc:
            return str(exc)
        except OSError:
            return msg("config_read_only")
        return None

    def state(self):
        error = ({"path": str(self.path), "location": str(self.path), "message": msg("config_mixed_layout")}
                 if self.mixed_layout() else self.error)
        reason = self.read_only_reason()
        return {"path": str(self.path), "writable": reason is None and not self.error,
                "last_load_error": error, "read_only_reason": reason, "restart_required": self.restart_required}

    def check_writable(self):
        if not self.writable():
            raise AgentError("configuration", self.read_only_reason())
        if self.error:
            reason = msg("config_fix", location=self.error["location"], reason=self.error["message"])
            raise AgentError("configuration", reason)

    def locked_paths(self, *, credential_groups=True):
        locked = self.runtime_locked | {key_parts(key) for key in self.config.web.get("locked", [])}
        if credential_groups:
            for path in tuple(locked):
                spec = lookup(path)
                if spec and spec.credential:
                    locked.update((*path[:-1], other.path[-1]) for other in CATALOG.values()
                                  if other.credential and other.path[:-1] == spec.path[:-1])
        return locked

    def authorize(self, keys, *, proposal=False, applying=False, changed=None, removing_service=False):
        operator = CALL_AUDIENCE.get() == "operator"
        locked = self.locked_paths(credential_groups=not operator)
        notices = []
        for key in keys:
            path = key_parts(key)
            spec = lookup(path)
            if spec and spec.deployment:
                raise AgentError("permission_denied", msg("config_deployment_field", field=key),
                                 details={"reason": "deployment"})
            if (proposal and path[0] == "qbittorrent" and path[-1] == "mappings"
                    and self.config.download_path_mode(path[1]) == "pathspace"):
                raise AgentError("permission_denied", msg("config_pathspace", field=key),
                                 details={"reason": "deployment"})
            if not spec:
                raise AgentError("invalid_arguments", msg("config_unknown"))
            if path in locked and (changed is None or key in changed):
                if proposal or not operator or path in self.runtime_locked:
                    raise AgentError("permission_denied", msg("config_locked", field=key),
                                     details={"reason": "locked"})
                notices.append(msg("config_locked_remote", field=key))
            if needs_confirmation([key], proposal=proposal) and (not proposal or applying) and (changed is None or key in changed):
                if not proposal and operator:
                    notices.append(msg("config_sensitive", field=key))
            tier = spec.tier_for(CALL_AUDIENCE.get())
            # An administrator may disconnect a whole service using an indirect URL.
            # Only the guarded undo of that same removal may restore the original reference.
            if removing_service and (path[-1] == "url_env" or path[:2] == ("intelligence", "backends") and path[-1] == "model_env"):
                tier = "confirm"
            if tier == "read_only" or not proposal and tier == "propose_only":
                reason = (msg("config_read_only_field", field=key) if tier == "read_only"
                          else msg("config_proposal_field", field=key))
                raise AgentError("permission_denied", reason)
        if (not proposal or applying) and needs_confirmation(keys if changed is None else changed, proposal=proposal):
            require_confirmation()
        return notices

    def parse(self, raw, *, validate=True):
        parsed = self.config.candidate(tomllib.loads(raw.decode()))
        if validate:
            parsed.validate_file()
        return parsed

    def effective(self, parsed, legacy):
        data = parsed.effective_data(legacy)
        web = data.get("web", {})
        data = {**{k: v for k, v in data.items() if k not in DEPLOYMENT}, **self.deployment}
        if access := {key: web[key] for key in EDITABLE_WEB_KEYS if key in web}:
            data["web"] = {**data.get("web", {}), **access}
        runtime = self.config.candidate(data)
        return runtime

    def install(self, config, file):
        fingerprint = file.fingerprint
        self.stat_key = (fingerprint[0], fingerprint[1], file.inode)
        config.fingerprint = fingerprint
        config.observed_execution = [config.policy_version, config.seed_nfo]
        self.config = config
        self.fingerprint, self.error = fingerprint, None

    def snapshot(self, values, fingerprint, runtime, sections):
        previous = self.store.recall(SNAPSHOT) or {}
        if previous.get("path") != str(self.path):
            previous = {}
        times = previous.get("credential_updates", {}).copy()
        for key in differences(previous.get("values", {}), values):
            if (spec := lookup(key_parts(key))) and spec.credential:
                times[key] = fingerprint[0] / 1e9
        from .proposals import recorded_endpoint, endpoint_subjects
        subjects = endpoint_subjects(values)
        # TMDB has an effective endpoint even when its URL is implicit.
        subjects.add("tmdb:default")
        return {"path": str(self.path), "hash": fingerprint[2], "sections": sections,
                "endpoints": {s: recorded_endpoint(runtime.data, s) for s in subjects},
                "execution": [runtime.policy_version, runtime.seed_nfo],
                "values": values, "credential_updates": times}

    def observe(self, base, fingerprint, runtime, db):
        from .proposals import section_fingerprints
        previous = self.store.recall(SNAPSHOT)
        snapshot = flattened(base)
        observed = self.snapshot(snapshot, fingerprint, runtime, section_fingerprints(base))
        if previous and previous["path"] == str(self.path) and previous["hash"] != fingerprint[2]:
            entry = history_entry("hand_edit", previous["values"], snapshot, previous.get("endpoints", {}), observed["endpoints"])
            if "sections" in previous:
                entry["sections"] = section_transitions(previous["sections"], observed["sections"])
            entry["interface"] = "file"
            entry["action"] = "settings_hand_edit"
            for scope, value in history_records(entry, runtime).items():
                record(db, scope, value)
            self.store._audit(db, entry["id"], "settings_hand_edit")
        record(db, SNAPSHOT, observed)

    def needs_refresh(self):
        try:
            info = self.path.stat()
        except OSError as exc:
            self.error = file_error(self.path, exc)
            return False
        if self.stat_key != (info.st_mtime_ns, info.st_size, info.st_ino) or self.error:
            return True
        if self.store.recall(PRIVATE_PENDING):
            return True
        return self.legacy is not None and (self.writable() or (self.store.recall("setup:active") or {}) != self.legacy)

    def refresh(self, *, read_only=False):
        if not self.needs_refresh():
            return
        # A warm read waits as briefly as before, so it normally sees a fresh hand edit. Only a writer
        # that keeps the lock longer (a slow verification) makes it fall back to the loaded snapshot.
        cached_read = read_only and self.fingerprint is not None
        timeout = 30 if self.fingerprint is None else 1
        try:
            with self.store.lock("setup", timeout=timeout):
                self.refresh_locked()
        except AgentError as exc:
            if not cached_read or exc.code != "busy":
                raise

    def refresh_locked(self):
        file = None
        try:
            file = document.Document.read(self.path)
            journal_resolved = self.recover_locked(file)
            migrated = self.store.recall(MIGRATED)
            if journal_resolved and self.fingerprint is None and self.path != LEGACY_CONFIG:
                self.reconcile_migration_backups(migrated)
            mixed = self.path == LEGACY_CONFIG and bool(migrated)
            parsed = self.parse(file.raw, validate=bool(migrated) and not mixed)
            self.restart_required = deployment_settings(parsed.base) != self.deployment
            active = None if migrated else self.store.recall("setup:active")
            legacy = active or {}
            if not journal_resolved:
                # Another mount owns the journal. Report the file without recording a hand edit
                # or retiring staged credentials ahead of the owner's recovery decision.
                self.install(self.effective(parsed, legacy), file)
                return
            if mixed:
                self.legacy = self.store.recall("setup:active") or {}
                runtime = self.effective(parsed, self.legacy)
                with self.store.connect() as db:
                    self.retire_staged(db, runtime.data)
                self.install(runtime, file)
                return
            self.legacy = None if migrated else legacy
            runtime = self.effective(parsed, legacy)
            if not migrated and self.writable():
                # Other processes can create the database before the first writable settings load.
                if active is not None:
                    self.migrate_locked(file, parsed, legacy)
                    if not self.migration_error:
                        return
                else:
                    parsed.validate_file()
                    runtime.validate_references()
                    self.store.remember(MIGRATED, True)
                    self.legacy = None
            elif migrated:
                runtime.validate_references()
            if self.fingerprint is None and not legacy and self.config.fingerprint == file.fingerprint:
                runtime = self.config
            with self.store.connect() as db:
                if not self.restart_required:
                    self.observe(parsed.base, file.fingerprint, runtime, db)
                self.retire_staged(db, runtime.data)
            self.install(runtime, file)
        except INVALID as exc:
            self.error = file_error(self.path, exc)

    def retire_staged(self, db, data):
        from .proposals import file_references
        db.executemany("DELETE FROM memory WHERE scope=?",
                       (("setup:staged:" + ref,) for ref in file_references(data)))

    def reconcile_migration_backups(self, migrated):
        """Fold older per-attempt backups into the failed slot, preserving the recorded success."""
        state = self.config.state
        base = state / "config.toml.v0.2.bak"
        failed = base.with_suffix(".failed.bak")
        success = migrated.get("backup") if isinstance(migrated, dict) else str(base) if migrated else None
        attempts = [path for path in state.glob("config.toml.v0.2*.bak")
                    if str(path) != success and (path in (base, failed) or
                        re.fullmatch(r"config\.toml\.v0\.2\.[0-9a-f]{32}\.bak", path.name))]
        if not attempts or attempts == [failed]:
            return
        latest = max(attempts, key=lambda path: path.stat().st_mtime_ns)
        if latest != failed:
            os.replace(latest, failed)
        for path in attempts:
            if path not in (latest, failed):
                path.unlink()
        document.sync_directory(state)

    def migrate_locked(self, file, parsed, legacy):
        backup = self.config.state / "config.toml.v0.2.bak"
        try:
            with document.staged(backup, file.raw, 0o600) as temp:
                os.replace(temp, backup)
                document.sync_directory(backup.parent)
            expected = parsed.effective_data(legacy)
            self.publish(file, parsed, explicit_layout(expected), "migration", extra={
                MIGRATED: {"backup": str(backup), "sha256": file.fingerprint[2]}, "settings:proposal_heads": dict.fromkeys(legacy, "legacy")
            }, migration_base=expected)
            self.legacy = None
        except STORAGE_ERRORS as exc:
            self.migration_error = msg("config_migration", reason=file_error(self.path, exc)["message"])
            # Recovery may still commit a migration referencing this exact backup.
            if backup.exists() and not self.store.recall(PENDING):
                os.replace(backup, backup.with_suffix(".failed.bak"))
                document.sync_directory(backup.parent)

    def finish_record(self, db, pending):
        for key, value in pending["records"].items():
            record(db, key, value)
        db.executemany("DELETE FROM memory WHERE scope=?", ((key,) for key in [PENDING, *pending["forget"]]))
        context = AUDIT_INTERFACE.set(pending["interface"])
        try:
            self.store._audit(db, pending["subject"], pending["action"],
                              confirmation_used=pending.get("confirmation_used", False))
        finally:
            AUDIT_INTERFACE.reset(context)

    def recover_locked(self, file):
        journal = self.store.recall(PRIVATE_PENDING)
        if journal and not self.matches_volume(journal):
            return False
        self.recover_settings(file)
        if journal and self.store.recall(PRIVATE_PENDING):
            # Never inspect or mutate a credential file during crash recovery.
            status = "committed" if journal.get("committed") else "abandoned"
            allocation = allocation_record(journal, status)
            self.store.remember_many([(ALLOCATION + journal["id"], allocation)], forget=[PRIVATE_PENDING])
        return True

    def matches_volume(self, journal):
        return (journal["path"] == str(self.path) and journal.get("volume") is not None
                and journal["volume"] == private_volume())

    def private_status(self):
        abandoned = {ref for _, row, _ in self.store.recall_all(ALLOCATION)
                     if row["status"] == "abandoned" and row["path"] == str(self.path) for ref in row["references"]}
        journal = self.store.recall(PRIVATE_PENDING)
        unresolved = ([entry["reference"] for entry in journal["files"]]
                      if journal and not self.matches_volume(journal) else [])
        cleanup = [row["reference"] for _, row, _ in self.store.recall_all(CLEANUP) if row["path"] == str(self.path)]
        return {"abandoned_references": sorted(abandoned), "unresolved_references": sorted(unresolved),
                "pending_backup_cleanup": sorted(set(cleanup))}

    def recover_settings(self, file):
        # SQLite and rename have distinct commit points. Finish a write interrupted between them.
        pending = self.store.recall(PENDING)
        if not pending or pending["path"] != str(self.path):
            return
        if "volume" in pending and not self.matches_volume(pending):
            return
        temp = self.path.with_name(pending["temporary"])
        applied = file.fingerprint[2] == pending["fingerprint"][2]
        document.sync_directory(self.path.parent)
        with self.store.connect() as db:
            if applied:
                self.finish_record(db, pending)
            else:
                db.execute("DELETE FROM memory WHERE scope=?", (PENDING,))
        if temp.exists() and list(document.Document.read(temp).fingerprint) == pending["fingerprint"]:
            temp.unlink()

    def impact_guard(self, file, candidate, before, values, changes, private, scope):
        # A later CLI invocation must be able to confirm the same edit.
        key = self.store.merge_memory("settings:impact-key", lambda old: old or secrets.token_hex(32))
        staged = {entry["reference"] for entry in self.store.recall(PRIVATE_PENDING)["files"]} if private else set()
        intent = {field: values.get(field) for field in changes}
        groups = {field.rsplit("_", 1)[0] for field in changes if lookup(key_parts(field)).credential}
        credentials = []
        for group in sorted(groups):
            filename, variable = secret_reference(values, group)
            if filename in staged:
                intent[group + "_file"] = {"staged": True}
            if (filename or variable) and (filename, variable) != secret_reference(before, group):
                credentials.append(group)
        digest = hmac.new(key.encode(), encode([str(self.path), file.fingerprint, scope, intent]).encode(), hashlib.sha256)

        def check(db):
            plans = self.plan_impact(db, self.config, candidate)
            if plans:
                signature = digest.copy()
                # Re-read changed credentials at publication, including restored references.
                for group in credentials:
                    signature.update(encode([group, secret(values, group)]).encode())
                signature.update(encode(plans).encode())
                token = signature.hexdigest()
                ack = PLAN_ACK.get()
                if not isinstance(ack, str) or not ack.isascii() or not hmac.compare_digest(token, ack):
                    raise PlanImpact(len(plans), token)

        return check

    def publish(self, file, parsed, target, source, *, verify=None, proposal=None, action="settings_write",
                extra=None, forget=(), migration_base=None, setting_paths=(), credential_subject=None, credential_subjects=(), confirm_write=None,
                skip_unchanged=False, removing_service=False, impact_scope=None, preserve_layout=False):
        """Caller holds setup. Prepare DB changes and the fsynced temp before replacing the file."""
        if deployment_settings(parsed.base) != deployment_settings(target):
            raise AgentError("permission_denied", msg("config_deployment"), details={"reason": "deployment"})
        if not preserve_layout and "sections" in target.get("plex", {}):
            raise SettingError("invalid_arguments", "library.libraries", LIBRARY_MESSAGES["sectionEdit"])
        # Display and planning preferences must keep legacy routing and its policy version intact.
        # During v0.2 migration the database overlay is part of the old routing policy.
        previous = parsed.base if migration_base is None else migration_base
        baseline = previous if preserve_layout else explicit_layout(previous)
        if not preserve_layout and (not skip_unchanged or target != parsed.base):
            library = target.setdefault("library", {})
            if "libraries" not in parsed.base.get("library", {}):
                legacy = {**target, "library": {k: v for k, v in library.items()
                                                 if k not in {"libraries", "defaults", "exceptions"}}}
                original = explicit_layout(legacy)["library"]
                for field in ("libraries", "defaults", "exceptions"):
                    library.setdefault(field, original[field])
            elif "libraries" not in library:
                raise SettingError("configuration", "library.libraries", msg("keep_defaults"))
            if "destinations" in target and target["destinations"] != previous.get("destinations"):
                raise SettingError("configuration", "library.exceptions", msg("use_names"))
            if "destinations" in baseline:
                if target.get("destinations") != baseline["destinations"]:
                    raise SettingError("configuration", "library.exceptions", LIBRARY_MESSAGES["legacyReadOnly"])
            else:
                target.pop("destinations", None)
        with setting_errors(setting_paths, msg("config_invalid_value")):
            self.config.candidate(target).validate_file()
            for name, settings in target.get("qbittorrent", {}).items():
                key = display(("qbittorrent", name, "mappings"))
                if key in setting_paths:
                    require_unique_mappings(settings.get("mappings", []), key)
            raw = document.render(file.raw, target)
            candidate = self.parse(raw)
        keys = list(different_paths(target, candidate.base))
        if keys:
            raise AgentError("configuration_changed", msg("config_different", fields=", ".join(keys)))
        values = flattened(candidate.base)
        before = flattened(baseline if migration_base is None else explicit_layout(parsed.base))
        changes = differences(before, values)
        if migration_base is None and candidate.base != parsed.base:
            self.authorize(changes, proposal=bool(proposal), applying=True, removing_service=removing_service)
        with setting_errors(setting_paths, msg("config_invalid_reference")):
            runtime = self.effective(candidate, {})
            runtime.validate_references()
        sensitive = confirm_write(parsed.base, runtime.data) if confirm_write else False
        if sensitive:
            require_confirmation()
        guard = None
        if migration_base is None and runtime.policy_version != self.config.policy_version:
            guard = self.impact_guard(file, runtime, before, values, changes, PRIVATE_PENDING in forget,
                                      (source, proposal, action, impact_scope))
            with self.store.connect() as db:
                guard(db)
        with setting_errors(setting_paths, msg("config_verification_failed"), "verification_failed"):
            verification = verify(runtime) if verify else None
        if skip_unchanged and not any(different_paths(parsed.base, candidate.base)):
            document.require_current(self.path, file.fingerprint)
            return None, verification
        from .proposals import recorded_endpoint, endpoint_subjects, section_fingerprints, subject_hash
        subjects = endpoint_subjects(changes)
        entry = history_entry(source, before, values, {s: recorded_endpoint(parsed.base, s) for s in subjects},
                              {s: recorded_endpoint(candidate.base, s) for s in subjects}, proposal)
        sections = section_fingerprints(candidate.base)
        entry["sections"] = section_transitions(section_fingerprints(parsed.base), sections)
        entry["action"] = action
        if credential_subjects:
            entry["credential_subjects"] = credential_subjects
        if credential_subject:
            entry["credential_subject"] = credential_subject
            entry["section_before"] = subject_hash(parsed.base, credential_subject, resolve_endpoint=False)
            entry["section_after"] = subject_hash(candidate.base, credential_subject, resolve_endpoint=False)
        confirmed = bool(source in {"web", "proposal"} and (sensitive or needs_confirmation(entry["keys"], proposal=bool(proposal))) and require_confirmation())
        if confirmed:
            entry["confirmation_used"] = True
        with document.staged(self.path, raw, 0o600) as temp:
            staged_file = document.Document.read(temp)
            fingerprint = staged_file.fingerprint
            from .proposals import file_references
            retired = ["setup:staged:" + ref for ref in file_references(runtime.data)]
            pending = {"path": str(self.path), "fingerprint": fingerprint, "previous": file.fingerprint,
                       "temporary": temp.name, "action": action, "confirmation_used": confirmed,
                       "subject": proposal or entry["id"], "interface": entry["interface"],
                       "forget": [*forget, *retired], "records": {
                           **history_records(entry, runtime), SNAPSHOT: self.snapshot(values, fingerprint, runtime, sections), **(extra or {})}}
            if PRIVATE_PENDING in forget:
                journal = self.store.recall(PRIVATE_PENDING)
                if not self.matches_volume(journal):
                    raise AgentError("configuration", msg("config_volume_changed"))
                pending["volume"] = journal["volume"]
                pending["records"][ALLOCATION + journal["id"]] = allocation_record(journal, "committed")
            self.store.remember(PENDING, pending)
            try:
                with self.store.connect() as db:
                    db.execute("BEGIN IMMEDIATE")
                    self.finish_record(db, pending)
                    if confirmed:
                        require_confirmation(db)
                    if guard:
                        guard(db)
                    if extra:
                        self.check_verification_stamps(runtime, extra)
                    document.replace_config(temp, self.path, self.config.state, file.fingerprint)
                    document.sync_directory(self.path.parent)
                    if confirmed:
                        # A slow filesystem sync can outlast the password window.
                        require_confirmation(db)
            except BaseException as exc:
                if isinstance(exc, AgentError) and temp.exists():
                    # The rename did not run. Private rollback checks the editor's live references.
                    self.store.remember_many([], forget=[PENDING])
                    raise
                if self.store.recall(PENDING) is None:
                    raise  # The SQLite commit already completed.
                current = document.Document.read(self.path).fingerprint
                if current[2] == fingerprint[2]:
                    with document.staged(self.path, file.raw, 0o600) as original:
                        if DESKTOP_PENDING in forget:
                            # Restoring the empty file gives it a new identity.
                            restored = document.Document.read(original)
                            self.store.remember(DESKTOP_PENDING, desktop_stamp(self.path, restored))
                        document.replace_config(original, self.path, self.config.state, current)
                        document.sync_directory(self.path.parent)
                elif current[2] != file.fingerprint[2]:
                    raise  # Preserve the editor’s bytes and the pending recovery record.
                self.store.remember_many([], forget=[PENDING])
                raise
        self.install(runtime, staged_file)
        return entry, verification

    def write_locked(self, prepare, source, *, stage=None, **options):
        """Reapply the caller's intent if an editor saved while the candidate was being verified."""
        for _ in range(3):
            self.refresh_locked()
            self.check_writable()
            file = document.Document.read(self.path)
            if file.fingerprint != self.fingerprint:
                continue
            parsed = self.parse(file.raw)
            if not options.get("preserve_layout") and "sections" in parsed.base.get("plex", {}):
                # Resolve the old defaults before applying an edit to the layout or the service.
                parsed = self.config.candidate(explicit_layout(parsed.base))
            target = deepcopy(parsed.base)
            verify = prepare(target, parsed)
            try:
                with stage(target) if stage else nullcontext():
                    return self.publish(file, parsed, target, source, verify=verify, **options)
            except AgentError as exc:
                if exc.code != "configuration_changed":
                    raise
            except OSError as exc:
                if exc.errno not in {errno.EBUSY, errno.EROFS, errno.EACCES, errno.EPERM}:
                    raise
                self.migration_error = msg("config_read_only")
                raise AgentError("configuration", msg("config_read_only")) from exc
        raise AgentError("configuration_changed", msg("config_repeated_changes"))
