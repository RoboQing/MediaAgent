"""Capabilities for inspecting and editing the shared settings file."""

import hashlib
import json
import os
import re
import time
from contextlib import ExitStack, contextmanager, nullcontext
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from ..capabilities import OFFSET, PAGE_100, capability
from ..i18n import msg, language
from ..config.libraries import apply_plex_choices, library_layout, plex_assignments, plex_sections_include, requires_legacy_routing, validate_layout
from ..config.catalog import SETTINGS_CATALOG, TMM_PENDING_MINUTES, LIBRARY_MESSAGES, PERMISSIONS, backend_selection, default_model_url, model_provider, display, lookup, visible_entries, key_parts, setting_label
from ..config.file_service import (CALL_AUDIENCE, HISTORY, INVALID, PLEX_PROVISIONAL, PRIVATE_PENDING, SNAPSHOT, assign,
                                   restored_sources, file_error, flattened, hardlink_storage_error, instance_guards,
                                   public_history, require_confirmation)
from ..config.proposals import (CREDENTIALS, allocate_references, can_rollback, check_reference_ownership, effective_endpoint, endpoint_subjects,
                                endpoints_match, integration_path, integration_settings, proposal_heads, provider_credentials, recorded_endpoint,
                                resolved_endpoint, subject_hash, table_paths, validate_storage_root, verify)
from ..config.preferences import DEFAULT_TEMPLATES, default_ignore_rules
from ..config.settings import DOWNLOAD_DEFAULTS, default_hosts, mapping_warnings
from ..intelligence import (CHAT_DEFAULTS, MODEL_DEFAULTS, MODEL_URLS, MODEL_PRESETS,
                            CONNECTION_MESSAGES, model_endpoint, list_models, listing_provider, test_connection)
from ..errors import AgentError, RedirectConfirmation, SettingError
from ..library.files import DEFAULT_LIBRARY_MARKER, Files, stage_library_marker, stage_library_folders
from ..paths.directories import open_directory
from ..paths.topology import absolute, remote_key
from .explanations import PAGE_MESSAGES, web_change_note
from .plex_paths import PLEX_LIBRARY_OMITTED, plex_endpoint_stamp, plex_section_choices, provisional_record
from .secrets import private_file_identity, private_entry, private_write, retry_private_cleanup
from ..integrations.scrapers.tmm import local_tmm_ready, tmm_busy_message, tmm_probe_timeout
from ..integrations.http import read_secret_file, secret


LANGUAGE_KEYS = {"library.language", "tmdb.language"}


def validate_language(key, value):
    if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[a-z]{2}(?:-[A-Z]{2})?", value)):
        raise SettingError("configuration", key, PAGE_MESSAGES["language"])


def same_library_selection(selected, library):
    path = Path(selected)
    if path == library:
        return True
    if library is None or not path.is_absolute() or ".." in path.parts:
        return False
    try:
        if path.resolve() == library.resolve():
            # Accept an equivalent spelling only if the browser could open the actual directory.
            with open_directory(path):
                return True
    except (OSError, RuntimeError, ValueError):
        pass
    return False


def history_view(entry):
    entry = public_history(entry)
    if CALL_AUDIENCE.get() not in {"operator", "web"}:
        for side in ("before", "after"):
            for key in entry["keys"] or ():
                if key.startswith("plugins."):
                    (entry.get(side) or {}).pop(key, None)
    changes = []
    for key in entry["keys"] or ():
        values = {side: entry[side][key] for side in ("before", "after") if key in (entry.get(side) or {})}
        changes.append(display_change(named_change({"key": key, **values})))
    return {**entry, "comparison": changes}


def named_change(row, *, proposal=False):
    """History records references as they were. A proposal checks current credential presence."""
    key = row["key"]
    path = key_parts(key)
    spec = lookup(path)
    name = setting_label(key) or key
    if spec and "*" in spec.path[:-1]:
        name += " · " + " · ".join(value for part, value in zip(spec.path, path) if part == "*")
    elif service := SETTINGS_CATALOG["serviceNames"].get(path[0]):
        name += " · " + service
    change = {**row, "label": name}
    if spec and spec.credential:
        change["credential"] = True
        for side in ("before", "after"):
            if side in row:
                if proposal:
                    change[side] = credential_status(path[-1], row[side], None)["status"]
                else:
                    change[side] = "missing" if not row[side] else "from_env" if key.endswith("_env") else "set"
    return change


def display_change(row):
    messages = SETTINGS_CATALOG["settingsHistory"]

    def value(side):
        if side not in row:
            return messages["unavailable"]
        raw = row[side]
        if row.get("credential") or raw is None:
            return messages["credentialStatus"][raw or "missing"]
        return raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)

    return {"key": row["key"], "label": row["label"], "before": value("before"), "after": value("after")}


def credential_status(key, reference, modified):
    field, source = key.rsplit("_", 1)
    status = "missing"
    if reference:
        try:
            if source == "file":
                value, info = read_secret_file(reference)
                modified = info.st_mtime
            else:
                value = secret({key: reference}, field)
            if value:
                status = "from_env" if source == "env" else "set"
        except (AgentError, OSError, ValueError):
            pass
    return {"status": status, "updated": modified}


def display_defaults(config, data):
    defaults = {"pricing": {"fetch": True}, "download_policy": DOWNLOAD_DEFAULTS, "tmdb": {"include_adult": False},
                "tmm": {"request_timeout": 20, "timeout": 600, "pending_wait_minutes": TMM_PENDING_MINUTES}, "plex": {},
                "path_evidence": {"mounts": []}}
    if "url_env" not in data.get("tmdb", {}):
        defaults["tmdb"]["url"] = "https://api.themoviedb.org/3"
    for section, values in defaults.items():
        data[section] = {**values, **data.get(section, {})}
    data["tmdb"].setdefault("language", config.language)
    if config.library:
        for section in ("tmm", "plex"):
            if not config.path_space.has_view(section):
                continue
            try:
                root = config.path_space.library_path(section, config.library, "", data[section].get("visible_root"))
            except AgentError:
                continue  # This service has no unambiguous view of the library.
            data[section]["visible_root"] = str(root)
    data["mount_markers"] = config.mount_markers
    data["library"].update(config.layout)
    for section in ("web", "mcp", "goal_mcp"):
        values = data.get(section, {})
        port = values.get("port", 8080 if section == "web" else 8765)
        data[section] = {"bind": "127.0.0.1", "port": port, "allowed_hosts": [] if section == "web" else default_hosts(port),
                         "allowed_origins": [], **values}
    data["qbittorrent"] = {name: {"mappings": [], **values} for name, values in data.get("qbittorrent", {}).items()}
    for section, options in (("goals", {"timeout": 420}), ("intelligence", MODEL_DEFAULTS)):
        values = data.get(section, {})
        backends = {name: {**options, **backend} for name, backend in values.get("backends", {}).items()}
        if section == "intelligence":
            routes = {task: backend_selection(values, task)["name"] for task in ("chat", "recognition", "complex_collection")}
            values = {**values, "routing": {**routes, **values.get("routing", {})},
                      "fallback": {**{name: [] for name in backends}, **values.get("fallback", {})}}
            for name, backend in backends.items():
                backend["provider"] = model_provider(values["backends"][name])
                if not backend.get("url_env"):
                    backend.setdefault("url", default_model_url(backend))
        data[section] = {**values, "backends": backends}


def tmm_source_candidates(config, value, kind=None):
    try:
        source = absolute(value)
    except AgentError:
        return []
    candidates = []
    for row in sorted(config.layout["libraries"], key=lambda row: len(Path(row["folder"]).parts), reverse=True):
        if kind and row["type"] != kind:
            continue
        folder = type(source)(row["folder"])
        if len(source.parts) > len(folder.parts):
            root = source.parents[len(folder.parts) - 1]
            if root / folder == source:
                candidates.append({"root": str(root), "library": row["name"], "source": str(source), "type": row["type"]})
    return candidates


def tmm_source_mapping(config, value):
    candidates = tmm_source_candidates(config, value)
    if candidates:
        return candidates[0]
    raise AgentError("invalid_path", SETTINGS_CATALOG["taskMessages"]["invalidSource"])


def tmm_sources_mapping(config, sources):
    if config.path_space.has_view("tmm"):
        raise AgentError("invalid_path", msg("tmm_view"))
    if isinstance(sources, str):
        return tmm_source_mapping(config, sources)
    messages = SETTINGS_CATALOG["taskMessages"]
    if not isinstance(sources, dict) or not sources or sources.keys() - {"movie", "tv"}:
        raise AgentError("invalid_path", messages["invalidSource"])
    choices = []
    for kind in ("movie", "tv"):
        path = sources.get(kind, "")
        if path == "":
            continue
        candidates = tmm_source_candidates(config, path, kind)
        if not candidates:
            raise AgentError("invalid_path", messages[kind + "SourceMismatch"])
        choices.append(candidates)
    if not choices:
        raise AgentError("invalid_path", messages["invalidSource"])
    if len(choices) == 1:
        first = choices[0][0]
        return {"root": first["root"], "mappings": [first]}
    for first in choices[0]:
        for second in choices[1]:
            if absolute(first["root"]) == absolute(second["root"]):
                return {"root": first["root"], "mappings": [first, second]}
    raise AgentError("invalid_path", messages["differentSourceRoots"].format(
        movie=choices[0][0]["root"], tv=choices[1][0]["root"]))


def tmm_path_stamp(config):
    folders = sorted([row["name"], row["type"], row["folder"]] for row in config.layout["libraries"])
    path = [str(config.library), config.data.get("tmm", {}).get("visible_root"), folders,
            config.path_space.evidence(), recorded_endpoint(config.data, "tmm:default")["fingerprint"]]
    return hashlib.sha256(json.dumps(path, sort_keys=True).encode()).hexdigest()


def verification_stamp(config, kind, name):
    subject = f"{kind}:{name}"
    settings = integration_settings(config.data, kind, name)
    parts = [subject_hash(config.data, subject)]
    if kind == "plex":
        parts.append(plex_assignments(config.layout))
    if kind == "resource_source":
        parts.append(config.catalog_plugin)
    if kind == "model" and "model_env" in settings:
        parts.append(os.environ.get(settings["model_env"]))
    for field in CREDENTIALS[kind]:
        if ref := settings.get(field + "_file"):
            try:
                parts.append(private_file_identity(ref))
            except (AgentError, OSError):
                parts.append(None)
        elif variable := settings.get(field + "_env"):
            parts.append(os.environ.get(variable))
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def verified_key(kind, name):
    return f"settings:verified:{kind}:{name}"


def download_sources(folder, roots):
    return [{"source": name, **({"subfolder": folder.relative_to(root).as_posix()} if folder != root else {})}
            for name, root in roots.items() if folder.is_relative_to(root)]


def setting_override(data, path):
    if path[0] == "mount_markers":
        root = data.get("pathspace", {}).get("roots", {}).get(path[1], {})
        if root.get("marker") is not None:
            return display(("pathspace", "roots", path[1], "marker"))
    if path[-1] == "url" or path[:2] == ("intelligence", "backends") and path[-1] == "model":
        section = data
        for part in path[:-1]:
            section = section.get(part, {})
        reference = path[-1] + "_env"
        if reference in section:
            return display((*path[:-1], reference)) + " (" + section[reference] + ")"
    return None


def verification_reason(exc, kind):
    # Only return fixed diagnostics. Adapters and HTTP responses can quote candidate values.
    if (isinstance(exc, TimeoutError) or getattr(exc, "timed_out", False) or
            kind == "tmm" and isinstance(exc, SettingError) and (exc.details or {}).get("reason") == "timeout"):
        return msg("service_timeout")
    if isinstance(exc, AgentError):
        if exc.code == "authentication" or getattr(exc, "http_status", None) in {401, 403}:
            if kind == "qbittorrent":
                return msg("qbit_auth")
            return msg("service_auth")
        if exc.code == "remote_unavailable":
            return msg("service_unreachable")
        if exc.code == "tmm_busy":
            return tmm_busy_message()
        if exc.code == "configuration" and (exc.details or {}).get("reason") == "invalid_header":
            return msg("invalid_header")
        if kind == "plex" and (exc.details or {}).get("reason") == "plex_not_found":
            return msg("plex_not_found")
    return msg("connection_failed")


@contextmanager
def settings_locks(store, wait_timeout=None, *, setup_held=False):
    deadline = time.monotonic() + wait_timeout if wait_timeout is not None else None
    with ExitStack() as locks:
        names = ("worker", "execution") if setup_held else ("setup", "worker", "execution")
        for name in names:
            # SQLite retries the exclusive lock until the timeout expires.
            timeout = 1 if deadline is None else max(0, deadline - time.monotonic())
            try:
                locks.enter_context(store.lock(name, timeout=timeout))
            except AgentError as exc:
                if deadline is not None and exc.code == "busy":
                    raise SettingError("verification_failed", "tmm", msg("lock_timeout"), details={"reason": "timeout"}) from None
                raise
        yield


LIBRARY_FIELDS = {"library.path", "mount_markers.library", "library.libraries", "library.exceptions", "preferences.categories",
                  "library.defaults.movie", "library.defaults.tv", "library.language", "tmdb.language", "library.link_mode",
                  "library.seed_nfo", "library.metadata", "recognition.verify", "anidb.enabled", "anidb.local_port"}


def _check_revert(parsed, current, changes, expected, undo_removal):
    """Check the saved section and field fingerprints against this attempt's input."""
    base = parsed.base
    if restored_sources(expected, parsed) != expected.get("correction_sources"):
        raise AgentError("configuration_changed", msg("config_correction_remapped"))
    for subject, states in expected.get("sections", {}).items():
        if subject_hash(base, subject, resolve_endpoint=False) != states["after"]["fingerprint"]:
            raise AgentError("configuration_changed", msg("service_changed"))
    if "sections" not in expected and not expected.get("section_after"):
        # Older field-level history could only say that no catalogued fields remained.
        empty = instance_guards(changes, {})
        ambiguous = {key_parts(prefix[:-1]) for prefix, digest in expected.get("instance_guards", {}).items()
                     if digest == empty.get(prefix)}
        if ambiguous.intersection(table_paths(base)):
            raise AgentError("configuration_changed", msg("service_changed"))
    if undo_removal:
        subject = expected["credential_subject"]
        guard = expected.get("section_after")
        if guard is None:
            # Older removals always deleted the section, including empty tables.
            guard = subject_hash({}, subject, resolve_endpoint=False)
        if subject_hash(base, subject, resolve_endpoint=False) != guard:
            raise AgentError("configuration_changed", msg("service_changed"))
    if (any(current.get(key) != value for key, value in expected["after"].items())
            or instance_guards(changes, current) != expected.get("instance_guards", {})):
        raise AgentError("configuration_changed", msg("app_history_mismatch"))


def _check_redirect(before, after, changes, expected, confirm_redirect, operator):
    """Require confirmation before sending a retained credential to another destination."""
    redirected = False
    destinations = set()
    for subject in endpoint_subjects(changes):
        kind, name = subject.split(":", 1)
        old = integration_settings(before, kind, name)
        new = integration_settings(after, kind, name)
        if not any(old.get(ref) and old[ref] == new.get(ref)
                   for field in CREDENTIALS[kind] for ref in (field + "_file", field + "_env")):
            continue
        if kind == "model" and not operator and any(
                old.get(k) != new.get(k) for k in ("url", "url_env", "provider", "preset")):
            redirected = True
        destination = effective_endpoint(after, subject)
        if effective_endpoint(before, subject) != destination:
            key = display((*integration_path(kind, name), "url"))
            if destination is None:
                raise SettingError("configuration", key, msg("invalid_endpoint"))
            destinations.add(resolved_endpoint(after, subject))
    if destinations:
        if expected:
            operation = {"action": "revert", "entry_id": expected["id"]}
            location = "settings_revert"
        else:
            location, value = next(iter(changes.items()))
            operation = {"action": "unset" if value is None else "set", "key": location}
        acknowledgement = {**operation, "endpoints": sorted(destinations)}
        if confirm_redirect != acknowledgement:
            raise RedirectConfirmation(location, acknowledgement)
        return True
    return redirected


def _prune_empty_tables(target, changes, changed):
    # TOML can omit implicit parents once their last backend or preference is removed.
    removing_model = any(key.startswith("intelligence.backends.") and key.endswith(".type") and changes[key] is None
                         for key in changed)
    # Undo an add (or remove an instance) without leaving empty tables.
    for path in sorted(map(key_parts, changed), key=len, reverse=True):
        model_route = removing_model and path[:2] == ("intelligence", "routing")
        if (path[0] not in CREDENTIALS and path[0] != "preferences"
                and path[:2] != ("intelligence", "backends") and not model_route):
            continue
        for depth in range(len(path) - 1, 0, -1):
            if not removing_model and path[:depth] in {("intelligence",), ("intelligence", "backends")}:
                break
            parent = target
            for part in path[:depth - 1]:
                parent = parent.get(part, {})
            if parent.get(path[depth - 1]) == {}:
                del parent[path[depth - 1]]


def _prepare_library_form(config, current, parsed, requested, changes):
    current["library.libraries"] = parsed.layout["libraries"]
    library = config.library
    selected = requested.get("library.path")
    if selected and (selected == current.get("library.path") or same_library_selection(selected, library)):
        changes.pop("library.path")
    new_library = "library.path" in changes
    existing_marker = config.mount_markers.get("library")
    marker = requested.get("mount_markers.library", existing_marker)
    if new_library or "mount_markers.library" in requested:
        marker = marker or DEFAULT_LIBRARY_MARKER
    if not new_library and "library.libraries" in requested:
        marker = existing_marker
    if marker != existing_marker:
        changes["mount_markers.library"] = marker
    else:
        changes.pop("mount_markers.library", None)


def _rename_category_libraries(parsed, changes):
    """A rename can keep references only when the same library can be identified."""
    rows = changes.get("library.libraries")
    if not parsed.categories or not isinstance(rows, list) or "preferences.categories" in changes:
        return
    old = {row["name"]: row for row in parsed.layout["libraries"]}
    by_name = {row["name"]: row for row in rows}
    renamed = {row["folder"]: row for row in rows if row["name"] not in old}
    updated = []
    for index, rule in enumerate(parsed.categories, 1):
        previous = old[rule["library"]]
        current = by_name.get(previous["name"]) or renamed.get(previous["folder"])
        if not current or current.get("type") != previous["type"]:
            raise SettingError("configuration", "preferences.categories", msg("category_in_use", index=index))
        updated.append({**rule, "library": current["name"]})
    if updated != parsed.categories:
        changes["preferences.categories"] = updated


def _prepare_removal(base, current, changes, remove, removed_hash):
    require_confirmation()
    fingerprint = subject_hash(base, ":".join(remove))
    if removed_hash is not None and removed_hash != fingerprint:
        raise AgentError("configuration_changed", msg("service_stale"))
    prefix = display(integration_path(*remove)) + "."
    changes.clear()
    changes.update({k: None for k in current if k.startswith(prefix)
                    and not (remove == ("tmm", "default") and k == "tmm.executable")})
    if not changes and not (remove == ("tmm", "default") and "tmm.executable" in current):
        raise AgentError("not_found", msg("service_missing"))
    return fingerprint


class SettingsCapabilities:
    @capability("read", audiences=("mcp", "chat"))
    def list_libraries(self):
        return {**self.config.layout, "revision": self.config.fingerprint[2]}

    @capability("mutate", confirmation="by_setting_tier")
    def change_library(self, action: str, name: str, value: str = "", kind: str = "", folder: str = ""):
        layout = deepcopy(self.config.layout)
        revision = self.config.fingerprint[2]
        rows = layout["libraries"]
        row = next((row for row in rows if row["name"] == name), None)
        if action == "add":
            rows.append({"type": kind, "name": name, "folder": folder or name})
        elif not row:
            raise AgentError("not_found", LIBRARY_MESSAGES["notFound"])
        elif action == "remove":
            rows.remove(row)
        elif action == "rename":
            row["name"] = value
            if layout["defaults"][row["type"]] == name:
                layout["defaults"][row["type"]] = value
            for rule in layout["exceptions"]:
                if rule["library"] == name:
                    rule["library"] = value
        elif action == "set-folder":
            row["folder"] = value
        elif action == "set-default":
            layout["defaults"][row["type"]] = name
        else:
            raise AgentError("invalid_arguments", msg("library_action"))
        validate_layout(layout)
        changes = {"library.libraries": rows, "library.exceptions": layout["exceptions"],
                   **{"library.defaults." + k: v for k, v in layout["defaults"].items()}}
        return self.save_settings(changes, expected_revision=revision,
                                  storage_batch=action in {"add", "set-folder"} and self.config.library is not None)

    @capability("read")
    def model_presets(self):
        return [{**asdict(preset), "display_name": msg("preset_" + preset.id)}
                for preset in MODEL_PRESETS.values()]

    def model_backend(self, name):
        backend = self.config.data.get("intelligence", {}).get("backends", {}).get(name)
        if not backend or backend.get("type") != "model_api":
            raise AgentError("not_found", msg("model_missing"))
        return backend

    @capability("read")
    def list_backend_models(self, name: str):
        settings = self.model_backend(name)
        return list_models(settings)

    @capability("read")
    def test_backend(self, name: str):
        config = self.config
        stamp = verification_stamp(config, "model", name)
        result = test_connection(self.model_backend(name))
        self.store.remember(verified_key("model", name), stamp if result["code"] == "ok" else
                            {"stamp": stamp, "code": result["code"]})
        return result

    @capability("read", remotes={"maxItems": 32})
    def qbit_mapping_keys(self, remotes: list[str]):
        """Return the runtime identity of each draft prefix, or None for an unfinished path."""
        if not isinstance(remotes, list) or len(remotes) > 32 or any(not isinstance(item, str) for item in remotes):
            raise AgentError("invalid_arguments", msg("remote_limit"))
        keys = {}
        for value in remotes:
            try:
                keys[value] = remote_key(absolute(value))
            except AgentError:
                keys[value] = None
        return keys

    @capability("read", audiences=("mcp", "chat"))
    def settings_show(self, key: str | None = None):
        if self.store is None:
            return {"settings": {}, "file": self.settings_file.state()}
        config = self.config
        data = {**config.data, "ui": {"language": config.ui_language},
                "plugins": {"catalog": config.plugins.catalog, "filters": config.plugins.filters,
                            "installed": config.plugins.installed},
                "preferences": {"ignore": config.ignore_rules, "corrections": config.corrections,
                                "categories": config.categories, **config.naming},
                "automation": {**asdict(config.automation), **config.data.get("automation", {})},
                "permissions": {**dict.fromkeys(PERMISSIONS, False), **config.permissions}, "web": {"locked": [], **config.web},
                "uploads": config.uploads, "recognition": {"verify": config.verify_rules},
                "library": {**config.data.get("library", {}), "link_mode": config.link_mode,
                            "language": config.language, "metadata": config.metadata_mode, "seed_nfo": config.seed_nfo},
                "state": {"path": str(config.state)}}
        if config.library:
            data["library"]["path"] = str(config.library)
        data["sources"] = {k: str(v) for k, v in config.roots.items()}
        data["automation"].update(approval=config.automation.default_approval,
                                  execution=config.automation.default_execution("manual"))
        display_defaults(config, data)
        explicit = flattened(config.data)
        selected = display(key_parts(key)) if key is not None else None
        locked = {display(path) for path in self.settings_file.locked_paths()}
        settings = {}
        updated = (self.store.recall(SNAPSHOT) or {}).get("credential_updates", {})
        for path, (spec, value) in visible_entries(data, missing=True):
            if selected is not None and selected != path:
                continue
            row = {"tier": spec.tier_for(CALL_AUDIENCE.get()), "deployment": spec.deployment, "locked": path in locked,
                   "restart": spec.restart, "credential": spec.credential, "type": "number" if spec.kind is float else spec.kind.__name__}
            if value is None and spec.path in {("pathspace", "roots", "*", "path"),
                                                     ("pathspace", "storages", "*", "views", "*", "path")}:
                value = "."
            row["default"] = path not in explicit and value is not None
            if row["default"] and spec.path[:2] == ("intelligence", "backends") and spec.path[-1] in CHAT_DEFAULTS:
                row["chat_value"] = CHAT_DEFAULTS[spec.path[-1]]
            parts = key_parts(path)
            if CALL_AUDIENCE.get() == "web":
                row["table"] = spec.owning_table(parts)
            source = setting_override(config.data, parts)
            if source:
                row.update(override=source, tier="read_only", default=False)
                if spec.path[-1] == "url":
                    value = None  # An environment-provided URL may itself contain private data.
            if parts[0] == "plugins" and CALL_AUDIENCE.get() not in {"operator", "web"}:
                # Never forward manifest text or author-defined identifiers to model tools.
                row["enabled" if parts[1] == "catalog" else "count"] = (
                    value != "off" if parts[1] == "catalog" else len(value))
                value = None
            if path == "preferences.ignore":
                row["default_value"] = default_ignore_rules()
            if path in {"preferences.corrections", "preferences.categories"}:
                row["default_value"] = []
            if parts[0] == "preferences" and parts[-1] in DEFAULT_TEMPLATES:
                row["default_value"] = DEFAULT_TEMPLATES[parts[-1]]
            if path == "tmdb.language":
                row["effective_value"] = config.language
            if spec.credential:
                row.update(credential_status(spec.path[-1], value, updated.get(path)))
                if value and CALL_AUDIENCE.get() == "web":
                    # Compare references even when both resolve to the same status.
                    row["reference_id"] = hashlib.sha256(value.encode()).hexdigest()
            else:
                row["value"] = value
            if spec.path == ("qbittorrent", "*", "mappings"):
                row["warnings"] = mapping_warnings(value or [])
                row["remote_keys"] = self.qbit_mapping_keys([mapping["remote"] for mapping in value or []])
            settings[path] = row
        if selected and not settings:
            raise AgentError("not_found", msg("app_unknown_setting"))
        state = self.settings_file.state()
        with self.store.connect() as db:
            edit = db.execute("SELECT json_extract(value, '$.time') FROM memory WHERE scope GLOB 'settings:history:*' "
                              "AND json_extract(value, '$.source')='hand_edit' ORDER BY updated DESC LIMIT 1").fetchone()
        state["last_hand_edit"] = edit[0] if edit else None
        chat = CALL_AUDIENCE.get() == "chat"
        if chat and selected and (label := setting_label(selected)):
            row = settings[selected]
            row.update(label=label, change=web_change_note(selected, row, state["writable"], config.data))
        return {"language": language(), "legacy_routing": requires_legacy_routing(config.data),
                "chat_backend": backend_selection(config.data.get("intelligence", {}), "chat"),
                "revision": config.fingerprint[2], "settings": settings, "file": state, "locked_paths": sorted(locked),
                **({"ai_change": msg("ai_proposal")} if chat else {}), **self.settings_file.private_status()}

    @capability("read", audiences=("mcp", "chat"))
    def settings_check(self):
        writer = self.settings_file
        listeners = {}
        warnings = []
        try:
            data = writer.config.read_base()
            candidate, error = writer.checked_config(data, listeners)
            legacy = data.get("plex", {}).get("sections", {})
            for row in candidate.layout["libraries"]:
                kind = row["type"]
                if (kind in legacy and row["name"] == candidate.layout["defaults"][kind]
                        and row["plex_section"] != str(legacy[kind])):
                    warnings.append(msg("legacy_section", kind=kind, previous=legacy[kind], name=row['name'], current=row['plex_section']))
            for name, settings in data.get("qbittorrent", {}).items():
                key = display(("qbittorrent", name, "mappings"))
                warnings.extend(f"{key}：{message}" for message in mapping_warnings(settings.get("mappings", [])))
        except INVALID as exc:
            error = file_error(writer.path, exc)
        state = writer.state()
        if error:
            error = {"path": str(writer.path), **error}
            if error.pop("mixed_layout", False):
                state["read_only_reason"] = error["message"]
            # Keep the link mode editable when the mounts cannot create hardlinks.
            if error.get("code") != "hardlink_cross_mount":
                state.update(last_load_error=error, writable=False)
        return {"valid": error is None, "error": error, "file": state, "listeners": listeners, "warnings": warnings}

    @capability("read", audiences=("mcp", "chat"), limit=PAGE_100, offset=OFFSET)
    def settings_history(self, limit: int = 100, offset: int = 0, prefixes: list[str] | None = None):
        self.bounds(limit, offset, maximum=100)
        query = """SELECT value, json_extract(value, '$.time') AS at, scope AS identity FROM memory
                   WHERE scope GLOB 'settings:history:*'"""
        args = []
        if prefixes is None:
            query += """
                UNION ALL
                SELECT json_object('id', 'legacy-' || id, 'time', at, 'interface', interface, 'source', 'legacy',
                                   'action', subject, 'keys', NULL, 'before', NULL, 'after', NULL,
                                   'detail', 'v0.2 record, details unknown'), at, 'legacy-' || id
                FROM audit WHERE action='invoked' AND subject IN ('approve_setup', 'rollback_setup')
            """
        else:
            if not 1 <= len(prefixes) <= 32:
                raise AgentError("invalid_arguments", msg("settings_scope"))
            args.append(json.dumps([display(key_parts(p)) for p in prefixes]))
            query += """
                AND EXISTS (SELECT 1 FROM json_each(memory.value, '$.keys') k, json_each(?) p
                            WHERE k.value=p.value OR substr(k.value, 1, length(p.value)+1)=p.value||'.')
            """
        with self.store.connect() as db:
            rows = db.execute(query + " ORDER BY at DESC, identity DESC LIMIT ? OFFSET ?", [*args, limit, offset])
            entries = [history_view(json.loads(row[0])) for row in rows]

        approvals = [row for row in entries if row.get("proposal_id") and row.get("action") != "rollback_setup"]
        if approvals:
            effective = self.proposal_snapshot()
            heads = self.store.recall("settings:proposal_heads") or {}
            current = proposal_heads(self.store, heads)
            for row in approvals:
                identifier = row["proposal_id"]
                draft = self.store.recall("setup:draft:" + identifier)
                row["can_rollback"] = bool(draft) and can_rollback(self, {"id": identifier, **draft}, effective, current, heads)
        return entries

    def credential_fields(self, kind, requested=None, *, settings=None, name=None):
        if settings is None and name and kind in CREDENTIALS:
            settings = integration_settings(self.config.data, kind, name)
        available = provider_credentials(kind, settings or {})
        if not available:
            raise AgentError("invalid_arguments", msg("app_credential_integration"))
        if requested is None:
            return available
        if not requested or set(requested) - set(available) or len(set(requested)) != len(requested):
            raise AgentError("invalid_arguments", msg("app_credential_fields"))
        return requested

    @staticmethod
    def provider_settings(preset=None, provider=None, url=None):
        if preset is not None and (not isinstance(preset, str) or preset not in MODEL_PRESETS):
            raise AgentError("invalid_arguments", msg("unknown_preset"))
        selected = MODEL_PRESETS.get(preset)
        if selected and provider is not None and provider != selected.provider:
            raise AgentError("invalid_arguments", msg("preset_mismatch"))
        interface = selected.provider if selected else provider
        if not isinstance(interface, str) or interface not in MODEL_URLS:
            raise AgentError("invalid_arguments", msg("choose_api"))
        address = url if url is not None else selected.url if selected else MODEL_URLS[interface]
        if not isinstance(address, str) or not address:
            raise AgentError("invalid_arguments", msg("model_url"))
        return {"type": "model_api", "provider": interface, "url": address, **({"preset": preset} if preset else {})}

    def preview_requires_key(self, **options):
        return listing_provider(self.provider_settings(**options)) not in {"zhipu", "openrouter"}

    def preview_backend_models(self, *, preset=None, provider=None, url=None, key="", name=None,
                               expected_revision=None, confirm_redirect=None):
        require_confirmation()
        if not isinstance(key, str) or len(key.encode()) > 8192:
            raise AgentError("invalid_arguments", msg("model_credentials"))
        if name is not None:
            self.reload_setup(read_only=True)
            config = self.config
            if config.fingerprint[2] != expected_revision:
                raise AgentError("configuration_changed", msg("reload_settings"))
            if not isinstance(name, str):
                raise AgentError("invalid_arguments", msg("model_fields"))
            saved = integration_settings(config.data, "model", name)
            if not saved:
                raise AgentError("not_found", msg("model_missing"))
            if preset is None and provider is None and url is None:
                return list_models(saved, key or None)
            candidate = {**saved, **self.provider_settings(preset, provider, url)}
            prefix = integration_path("model", name)
            changed = ["preset"] if candidate.get("preset") != saved.get("preset") else []
            if model_provider(candidate) != model_provider(saved):
                changed.append("provider")
            if model_endpoint(candidate) != model_endpoint(saved):
                changed.append("url")
            self.settings_file.authorize([display((*prefix, field)) for field in changed])
            self.confirm_model_destination(name, saved, candidate, confirm_redirect, action="list")
            return list_models(candidate)
        return list_models(self.provider_settings(preset, provider, url), key)

    @staticmethod
    def confirm_model_destination(name, old, new, confirmation, *, action="set"):
        if not (old.get("key_file") or old.get("key_env")):
            return
        destination = model_endpoint(new)
        if model_endpoint(old).rstrip("/") == destination.rstrip("/"):
            return
        path = display((*integration_path("model", name), "url"))
        ack = {"action": action, "key": path, "endpoints": [destination]}
        if confirmation != ack:
            raise RedirectConfirmation(path, ack)

    def preview_backend_test(self, model, *, preset=None, url=None, key=""):
        require_confirmation()
        settings = self.provider_settings(preset=preset, url=url)
        if not isinstance(model, str) or not model.strip() or not isinstance(key, str) or len(key.encode()) > 8192:
            raise AgentError("invalid_arguments", msg("model_name_key"))
        return test_connection({**settings, "model": model}, key)

    def add_backend(self, name, *, model, key="", preset=None, provider=None, url=None, limits=None, expected_revision=None, use_for_chat=False):
        require_confirmation()
        settings = self.provider_settings(preset, provider, url)
        if type(use_for_chat) != bool or use_for_chat and not isinstance(expected_revision, str):
            raise AgentError("invalid_arguments", msg("reload_model"))
        if not isinstance(model, str) or not model.strip():
            raise AgentError("invalid_arguments", msg("model_name"))
        if limits is not None and (not isinstance(limits, dict) or set(limits) - (MODEL_DEFAULTS.keys() - {"provider"})):
            raise AgentError("invalid_arguments", msg("model_limit"))
        if not isinstance(key, str) or not key and settings["provider"] != "ollama":
            raise AgentError("invalid_arguments", msg("model_key"))
        return self.write_credentials("model", name, {"key": key} if key else {},
                                      new_section={**settings, "model": model, **(limits or {})},
                                      expected_revision=expected_revision, use_for_chat=use_for_chat)

    def use_chat_backend(self, name, settings, expected_revision, key="", confirm_redirect=None):
        """Verify the edited fields and select this backend in the same settings transaction."""
        if not isinstance(expected_revision, str) or not isinstance(settings, dict) or (
                settings.keys() - {"model", "url", "preset"} or
                any(not isinstance(v, str) or not v.strip() for v in settings.values())):
            raise AgentError("invalid_arguments", msg("model_reload"))
        if not isinstance(key, str) or len(key.encode()) > 8192:
            raise AgentError("invalid_arguments", msg("model_credentials"))
        return self.write_credentials("model", name, {"key": key} if key else {}, model_edits=settings,
                                      expected_revision=expected_revision, confirm_redirect=confirm_redirect, use_for_chat=True)

    def add_service(self, kind, name, settings, values, *, expected_revision=None):
        require_confirmation()
        if (not isinstance(kind, str) or kind not in CREDENTIALS or kind == "model"
                or not isinstance(name, str) or not isinstance(settings, dict)):
            raise AgentError("invalid_arguments", msg("choose_service"))
        if kind == "resource_source" and values == {"token": ""}:
            values = {}
        anonymous = kind in {"resource_source", "qbittorrent"} and values == {} and settings.get("type") != "deluge"
        if not isinstance(values, dict) or not anonymous and set(values) != set(provider_credentials(kind, settings)):
            raise AgentError("invalid_arguments", PAGE_MESSAGES["all_credentials"])
        public = {}
        prefix = integration_path(kind, name)
        for field, value in settings.items():
            parts = key_parts(field)
            spec = lookup((*prefix, *parts))
            if (not spec or spec.credential or spec.tier == "read_only" or field.endswith("_env")
                    or value is None):
                raise AgentError("invalid_arguments", msg("public_setting"))
            public[field] = value
        if not public.get("url"):
            raise SettingError("invalid_arguments", display((*prefix, "url")), msg("service_url"))
        return self.write_credentials(kind, name, values, new_section=public, expected_revision=expected_revision)

    def save_service_card(self, kind, name, settings, values, expected_revision, confirm_redirect=None):
        require_confirmation()
        if (not isinstance(expected_revision, str) or not isinstance(kind, str) or kind not in CREDENTIALS
                or kind == "model" or not isinstance(name, str) or not isinstance(settings, dict)
                or not isinstance(values, dict)):
            raise AgentError("invalid_arguments", msg("reopen_service"))
        self.reload_setup(read_only=True)
        if self.config.fingerprint[2] != expected_revision:
            raise AgentError("configuration_changed", PAGE_MESSAGES["revision"])
        current = integration_settings(self.config.data, kind, name)
        if not current:
            return self.add_service(kind, name, settings, values, expected_revision=expected_revision)
        prefix = integration_path(kind, name)
        edits = {}
        for key, value in settings.items():
            spec = lookup((*prefix, key))
            if (not spec or spec.credential or spec.tier == "read_only" or key.endswith("_env")
                    or value is None or key == "url" and current.get("url_env")):
                raise AgentError("invalid_arguments", msg("service_fields"))
            if current.get(key) != value:
                edits[key] = value
        if values:
            if edits.keys() & {"url", "type"} and set(values) != set(provider_credentials(kind, {**current, **edits})):
                raise AgentError("invalid_arguments", msg("new_url_credentials"))
            return self.write_credentials(kind, name, values, edits=edits, expected_revision=expected_revision)
        if edits:
            return self.save_settings({display((*prefix, key)): value for key, value in edits.items()},
                                      expected_revision=expected_revision, confirm_redirect=confirm_redirect,
                                      test_subject=(kind, name))
        with self.store.lock("setup"):
            self.settings_file.refresh_locked()
            if self.settings_file.fingerprint[2] != expected_revision:
                raise AgentError("configuration_changed", PAGE_MESSAGES["revision"])
            self.test_service(kind, name)
        return {"revision": expected_revision}

    @capability("read")
    def test_service(self, kind: str, name: str = "default"):
        if kind not in CREDENTIALS or kind == "model":
            raise AgentError("invalid_arguments", msg("choose_service"))
        settings = integration_settings(self.config.data, kind, name)
        if not settings:
            raise AgentError("not_found", msg("service_missing"))
        if kind == "tmm" and settings.get("executable") and not (settings.get("url") or settings.get("url_env")):
            if not local_tmm_ready(settings):
                raise SettingError("verification_failed", "tmm.executable", msg("tmm_executable"))
            return {"status": "local"}
        try:
            _, stamp = self.check_connection(self.config, kind, name, settings)
        except AgentError:
            self.store.remember(verified_key(kind, name), None)
            raise
        self.store.remember(verified_key(kind, name), stamp)
        return {"status": "verified"}

    def check_connection(self, candidate, kind, name, settings, *, proposal=False):
        stamp = verification_stamp(candidate, kind, name)
        try:
            result = verify(candidate, {"kind": kind, "name": name, "settings": settings}, self.integrations)
        except Exception as exc:
            code = exc.code if proposal and isinstance(exc, AgentError) else "verification_failed"
            if isinstance(exc, SettingError) and kind == "tmm":
                raise
            # HTTP 401 is reserved for an expired administrator session.
            if code == "authentication" and CALL_AUDIENCE.get() == "web":
                code = "verification_failed"
            raise SettingError(code, kind, verification_reason(exc, kind)) from None
        return result, stamp

    def change_credentials(self, kind, name, values, *, expected_revision=None):
        return self.write_credentials(kind, name, values, expected_revision=expected_revision)

    def write_credentials(self, kind, name, values, *, new_section=None, edits=None, model_edits=None, use_for_chat=False,
                          expected_revision=None, confirm_redirect=None):
        writer = self.settings_file
        wait_timeout = min(3, tmm_probe_timeout(new_section)) if new_section and kind == "tmm" else None
        with settings_locks(self.store, wait_timeout):
            require_confirmation()
            fields = [] if not values and (new_section or model_edits is not None) else self.credential_fields(kind, list(values))
            needs_identifier = bool(fields) or model_edits is None
            if not isinstance(name, str) or (needs_identifier and not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", name)) or (
                    kind not in {"qbittorrent", "model"} and name != "default"):
                raise AgentError("invalid_arguments", msg("instance_name"))
            if any(not isinstance(value, str) for value in values.values()):
                raise AgentError("invalid_arguments", msg("app_credential_text"))
            writer.refresh_locked()
            writer.check_writable()
            if expected_revision is not None and writer.fingerprint[2] != expected_revision:
                raise AgentError("configuration_changed", PAGE_MESSAGES["revision"])
            effective = writer.config.data
            section = integration_settings(effective, kind, name)
            language_only = kind == "tmdb" and section.keys() == {"language"}
            if new_section and not language_only and (section or kind == "qbittorrent" and name in effective.get(kind, {})):
                raise AgentError("invalid_state", msg("instance_exists"))
            if not section and not new_section and not (kind == "tmdb" and kind in effective):
                raise AgentError("not_found", msg("app_integration"))
            if kind not in {"tmdb", "model"} and not new_section and not (section.get("url") or section.get("url_env")):
                raise AgentError("configuration", msg("app_http_endpoint"))
            updates = dict(new_section or edits or {})
            if set(fields) - set(provider_credentials(kind, {**section, **updates})):
                raise AgentError("invalid_arguments", msg("app_credential_fields"))
            if kind == "qbittorrent" and updates.get("type") == "deluge":
                for key in ("username_env", "username_file"):
                    if key in section:
                        updates[key] = None
            if model_edits is not None:
                if "key" in values and section.get("key_env") and not section.get("key_file"):
                    raise AgentError("permission_denied", msg("environment_key"))
                updates.update(model_edits)
                for field in ("url", "model"):
                    if field in updates and setting_override(effective, (*integration_path(kind, name), field)):
                        raise AgentError("permission_denied", msg("environment_field"))
                if "preset" in updates:
                    preset = MODEL_PRESETS.get(updates["preset"])
                    if preset is None:
                        raise AgentError("invalid_arguments", msg("unknown_preset"))
                    updates["provider"] = preset.provider
                elif "url" in updates and "provider" not in section and model_provider(section) != "openai":
                    updates["provider"] = model_provider(section)
            subject = f"{kind}:{name}"
            original = subject_hash(effective, subject)
            refs = allocate_references(self.store, effective, kind, name, fields) if fields else {}
            prefix = integration_path(kind, name)
            changes = {display((*prefix, *key_parts(key))): ref for key, ref in {**updates, **refs}.items()}
            for field in fields:
                if model_edits is None and field + "_env" in section:
                    changes[display((*prefix, field + "_env"))] = None
            operator = CALL_AUDIENCE.get() == "operator"
            if use_for_chat and effective.get("intelligence", {}).get("routing", {}).get("chat") != name:
                changes["intelligence.routing.chat"] = name
            writer.authorize(changes)
            backend_changes = changes.copy()

            verified = {}
            notices = []
            plex_verification = None

            def prepare(target, parsed):
                if expected_revision is not None and writer.fingerprint[2] != expected_revision:
                    raise AgentError("configuration_changed", PAGE_MESSAGES["revision"])
                if subject_hash(parsed.base, subject) != original:
                    raise AgentError("configuration_changed", msg("app_service_changed"))
                changes.clear()
                changes.update(backend_changes)
                if new_section and kind == "model":
                    intelligence = writer.config.data.get("intelligence", {})
                    backends = intelligence.get("backends", {})
                    routes = intelligence.get("routing", {})
                    if len(backends) == 1 and not intelligence.get("default") and any(
                            task not in routes for task in ("chat", "recognition", "complex_collection")):
                        writer.authorize(["intelligence.default"])
                        changes["intelligence.default"] = next(iter(backends))
                    elif not backends and not use_for_chat:
                        for route in ("intelligence.routing.chat", "intelligence.default"):
                            try:
                                writer.authorize([route])
                            except AgentError as exc:
                                if exc.code != "permission_denied":
                                    raise
                            else:
                                changes[route] = name
                for key, value in changes.items():
                    assign(target, key, value)

                if model_edits is not None and not fields:
                    self.confirm_model_destination(name, section, integration_settings(target, kind, name), confirm_redirect)

                def check(candidate):
                    settings = integration_settings(candidate.data, kind, name)
                    try:
                        change = {"kind": kind, "name": name, "settings": settings}
                        check_reference_ownership(parsed.base, change, owned=refs)
                        stamp = verification_stamp(candidate, kind, name)
                        result = plex_verification or verify(candidate, change, self.integrations)
                        verified[verified_key(kind, name)] = stamp
                        return result
                    except SettingError as exc:
                        if model_edits is not None and not fields and settings == section and exc.code in CONNECTION_MESSAGES:
                            self.store.remember(verified_key(kind, name), {"stamp": stamp, "code": exc.code})
                        raise
                    except Exception as exc:
                        raise SettingError("verification_failed", kind, verification_reason(exc, kind)) from None

                return check

            @contextmanager
            def stage(target):
                nonlocal plex_verification
                entries = [private_entry(refs[field + "_file"]) for field in fields]
                with private_write(self.store, writer.path, entries, [values[field] for field in fields]):
                    if new_section and kind == "plex":
                        # Reconcile while the new token is staged, before publication computes the diff.
                        check_reference_ownership(effective, {"kind": kind, "name": name, "settings": target[kind]}, owned=refs)
                        notices.clear()
                        plex_verification = self.reconcile_new_plex(target, notices)
                    yield

            entry, checked = writer.write_locked(prepare, "cli" if operator else "web", stage=stage if fields else None,
                                                 skip_unchanged=model_edits is not None, setting_paths=changes,
                                                 credential_subject=subject, extra=verified,
                                                 forget=[PRIVATE_PENDING] if fields else (),
                                                 confirm_write=lambda before, after: True)
            if entry is None:
                self.store.remember_many(verified.items())
            retry_private_cleanup(self.store, writer.path)
            result = {"id": entry["id"] if entry else None, "keys": entry["keys"] if entry else [],
                      "verification": checked, "revision": writer.fingerprint[2]}
            if notices:
                result["notices"] = notices
            if use_for_chat and CALL_AUDIENCE.get() == "web":
                result.update(effective=self.settings_show(), status=self.setup_status())
            return result

    @capability("read")
    def inspect_tmm_source(self, path: str, tv_path: str | None = None):
        try:
            mapping = tmm_sources_mapping(self.config, path if tv_path is None else {"movie": path, "tv": tv_path})
        except AgentError as exc:
            return {"error": str(exc)}
        return {**mapping, "input": path, "tv_input": tv_path, "revision": self.config.fingerprint[2]}

    @capability("mutate", confirmation="by_setting_tier")
    def confirm_tmm_path(self, movie: str | None = None, tv: str | None = None, clear: bool = False,
                         expected_revision: str | None = None):
        if CALL_AUDIENCE.get() == "web" and expected_revision is None:
            raise AgentError("invalid_arguments", PAGE_MESSAGES["revision"])
        revision = expected_revision or self.config.fingerprint[2]
        if movie or tv:
            if clear:
                raise AgentError("invalid_arguments", PAGE_MESSAGES["fields"])
            return self.save_settings_page("media", {}, revision, tmm_source={"movie": movie or "", "tv": tv or ""})
        changes = {"tmm.visible_root": None} if clear and not self.config.path_space.has_view("tmm") else {}
        return self.save_settings(changes, expected_revision=revision, tmm_view_action="clear" if clear else "verify")

    def save_settings_page(self, page, changes, expected_revision, credentials=None, confirm_redirect=None,
                           plex_review=None, mapping_reviews=None, tmm_source=None):
        """Publish a web page including verified credential replacements in one transaction."""
        groups = {"downloader": {"qbittorrent", "download_policy", "resource_source"},
                  "media": {"plex", "tmdb", "tmm"}, "models": {"intelligence", "pricing"}, "system": {"uploads"},
                  "account": {"web"}}
        if (not isinstance(page, str) or page not in groups or not isinstance(changes, dict)
                or not isinstance(expected_revision, str) or credentials is not None and not isinstance(credentials, list)):
            raise AgentError("invalid_arguments", PAGE_MESSAGES["reopen"])
        changes = changes.copy()
        for key in changes:
            path = key_parts(key)
            spec = lookup(path)
            if key in LANGUAGE_KEYS:
                validate_language(key, changes[key])
            if (not spec or spec.credential or spec.deployment or key != display(path) or path[-1].endswith("_env")
                    or page == "account" and key not in {"web.allowed_hosts", "web.https_reverse_proxy"}
                    or path[0] not in groups[page] and not (page == "media" and key in {"permissions.refresh_plex", "library.metadata"})):
                raise AgentError("invalid_arguments", PAGE_MESSAGES["fields"])
        with settings_locks(self.store, 3):
            writer = self.settings_file
            writer.refresh_locked()
            if expected_revision != writer.fingerprint[2]:
                raise AgentError("configuration_changed", PAGE_MESSAGES["revision"])
            if tmm_source is not None:
                if page != "media" or "tmm.visible_root" in changes:
                    raise AgentError("invalid_arguments", PAGE_MESSAGES["fields"])
                changes["tmm.visible_root"] = tmm_sources_mapping(writer.config, tmm_source)["root"]
            if plex_review is not None and (not isinstance(plex_review, dict) or page != "media"):
                raise AgentError("invalid_arguments", PAGE_MESSAGES["plex_libraries"])
            if plex_review is not None and (
                    plex_review.get("endpoint") != plex_endpoint_stamp(writer.config)
                    or "plex.url" in changes or "plex.type" in changes or any(isinstance(item, dict) and item.get("kind") == "plex"
                                                    for item in credentials or ())):
                raise AgentError("configuration_changed", PAGE_MESSAGES["plex_connection"])
            if mapping_reviews is not None:
                if page != "downloader" or not isinstance(mapping_reviews, dict):
                    raise AgentError("invalid_arguments", PAGE_MESSAGES["fields"])
                for name, stamp in mapping_reviews.items():
                    prefix = ("qbittorrent", name)
                    if (name not in writer.config.data.get("qbittorrent", {})
                            or display((*prefix, "mappings")) not in changes
                            or stamp != subject_hash(writer.config.data, f"qbittorrent:{name}")
                            or display((*prefix, "url")) in changes or display((*prefix, "type")) in changes
                            or any(isinstance(item, dict) and item.get("kind") == "qbittorrent"
                                   and item.get("name") == name for item in credentials or ())):
                        raise AgentError("configuration_changed", PAGE_MESSAGES["downloader_connection"])
            entries, values, bindings, owners = [], [], {}, set()
            for item in credentials or ():
                require_confirmation()
                if not isinstance(item, dict) or item.keys() != {"kind", "name", "values"}:
                    raise AgentError("invalid_arguments", PAGE_MESSAGES["credentials"])
                kind, name, fields = item["kind"], item["name"], item["values"]
                if (not isinstance(kind, str) or kind not in CREDENTIALS
                        or not (kind in groups[page] or kind == "model" and page == "models")
                        or not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", name)
                        or kind not in {"qbittorrent", "model"} and name != "default" or (kind, name) in owners
                        or not isinstance(fields, dict) or not fields or fields.keys() - set(CREDENTIALS[kind])
                        or any(not isinstance(v, str) or not v or len(v.encode()) > 8192 for v in fields.values())):
                    raise AgentError("invalid_arguments", PAGE_MESSAGES["credential_owner"])
                owners.add((kind, name))
                prefix = integration_path(kind, name)
                section = integration_settings(writer.config.data, kind, name)
                provider = changes.get(display((*prefix, "type")), section.get("type", kind))
                needed = set(provider_credentials(kind, {"type": provider}))
                if fields.keys() - needed or (not section or provider != section.get("type", kind)) and fields.keys() != needed:
                    raise AgentError("invalid_arguments", PAGE_MESSAGES["all_credentials"])
                address = display((*prefix, "url"))
                if kind == "model" and not section:
                    raise AgentError("not_found", PAGE_MESSAGES["model"])
                if kind not in {"tmdb", "model"} and not (changes.get(address, section.get("url")) or section.get("url_env")):
                    raise SettingError("configuration", address, PAGE_MESSAGES["address"])
                refs = allocate_references(self.store, writer.config.data, kind, name, fields)
                for field, value in fields.items():
                    if section.get(field + "_env") and not section.get(field + "_file"):
                        env_key = display((*prefix, field + "_env"))
                        changes[env_key] = None
                        bindings[env_key] = {}
                    key = display((*prefix, field + "_file"))
                    ref = refs[field + "_file"]
                    changes[key] = ref
                    bindings[key] = {"reference": ref, "owners": [display(prefix)]}
                    entries.append(private_entry(ref))
                    values.append(value)
            review = {"tmm_source": tmm_source} if tmm_source is not None else {}
            if plex_review is not None:
                review["plex_endpoint"] = plex_review["endpoint"]
                plex_review = {k: v for k, v in plex_review.items() if k != "endpoint"}
                if plex_review.keys() - {"reviewed_sections"} == {"sections", "reviewed_path", "accept_suggestion"}:
                    selected, plex_options = self.plex_library_update(**plex_review)
                    review.update(plex_options)
                elif plex_review.keys() == {"apply_detected", "reviewed_path"} and plex_review["apply_detected"] is True:
                    path = plex_review["reviewed_path"]
                    if not isinstance(path, str) or not path:
                        raise AgentError("invalid_arguments", PAGE_MESSAGES["detect_path"])
                    library = writer.config.library
                    selected = {"plex.visible_root": None if library and path == str(library.resolve()) else path}
                    review["reviewed_detection"] = path
                else:
                    raise AgentError("invalid_arguments", PAGE_MESSAGES["review_path"])
                if selected.keys() & changes.keys():
                    raise AgentError("invalid_arguments", PAGE_MESSAGES["manual_path"])
                changes.update(selected)
            if not changes and not review:
                raise AgentError("invalid_arguments", PAGE_MESSAGES["empty"])
            result = self.save_settings(changes, expected_revision=expected_revision, confirm_redirect=confirm_redirect,
                                        locks_held=True, private_bindings=bindings, **review,
                                        private_stage=lambda _: private_write(self.store, writer.path, entries, values))
            result["effective"] = self.settings_show()
            if page in {"models", "downloader"}:
                result["status"] = self.setup_status()
            return result

    def check_library_storage(self, candidate, verified, staged=None, *, sources=False, previous=()):
        if sources:
            Files(candidate).verify_roots()
            if problem := hardlink_storage_error(candidate):
                raise SettingError(problem["code"], problem["location"], problem["message"])
        else:
            Files(candidate).verify_library()
        if staged is not None:
            existing = {row["folder"] for row in previous}
            try:
                staged.enter_context(stage_library_folders(candidate.library, candidate.layout["libraries"], retained=existing))
            except NotADirectoryError:
                raise SettingError("unsafe_path", "library.libraries", LIBRARY_MESSAGES["realFolder"]) from None
        verified[verified_key("storage", "library")] = str(candidate.library) if candidate.library else None
        return "local_roots_accessible"

    def check_library_choices(self, candidate, choices, endpoint, verified, *, checked=(), restoring=False):
        if not choices and endpoint is None:
            return
        required = {identity for name, identity in plex_assignments(candidate.layout).items() if name in choices}
        if required and "plex:default" not in checked:
            settings = candidate.data.get("plex")
            if not settings or not plex_sections_include(
                    self.integrations.media_server(settings, candidate.path_space).libraries(), required):
                raise SettingError("invalid_arguments", "library.libraries", LIBRARY_MESSAGES["sectionChanged"])
        current = plex_endpoint_stamp(candidate)
        if endpoint is not None and endpoint != current:
            raise AgentError("configuration_changed", PAGE_MESSAGES["plex_connection"])
        for name, key in choices.items():
            verified[PLEX_LIBRARY_OMITTED + name] = current if key is None and not restoring else None

    def reconcile_new_plex(self, target, notices):
        candidate = self.settings_file.config.candidate(target)
        choices = plex_assignments(candidate.layout)
        if not choices:
            return None
        candidate.validate_file()
        settings = candidate.data["plex"]
        change = {"kind": "plex", "name": "default", "settings": settings}
        details = {}
        try:
            result = verify(candidate, change, self.integrations, retained_sections=choices, details=details)
        except Exception as exc:
            raise SettingError("verification_failed", "plex", verification_reason(exc, "plex")) from None
        unavailable = set(details.get("unavailable_retained", []))
        for row in target["library"]["libraries"]:
            if row["name"] in unavailable:
                section = row.pop("plex_section")
                notices.append(msg("section_cleared", name=row['name'], section=section))
        return result

    def _prepare_plex_choices(self, changes, parsed, plex_choices, plex_endpoint, reviewed_detection):
        writer = self.settings_file
        choices = {}
        if plex_choices or "library.libraries" in changes:
            choices = apply_plex_choices(changes, parsed.layout["libraries"], plex_choices or {})
        if choices:
            writer.authorize(["library.libraries"])
            if writer.config.data.get("plex") and not plex_endpoint:
                raise AgentError("configuration_changed", PAGE_MESSAGES["plex_connection"])
        if plex_endpoint is not None and plex_endpoint != plex_endpoint_stamp(writer.config):
            raise AgentError("configuration_changed", PAGE_MESSAGES["plex_connection"])
        if reviewed_detection is not None:
            mark = self.provisional_plex_path(writer.config)
            if not mark or mark.get("detected") != reviewed_detection:
                raise AgentError("configuration_changed", msg("plex_review_changed"))
        return choices

    def _check_credential_edits(self, changes, expected, private_bindings):
        subject = expected.get("credential_subject") if expected else None
        if expected and expected.get("source") == "proposal" and expected.get("proposal_id"):
            draft = self.store.recall("setup:draft:" + expected["proposal_id"])
            subject = draft["key"] if draft else None
        for key in changes:
            path = key_parts(key)
            spec = lookup(path)
            if spec and spec.credential:
                name = path[1] if path[0] == "qbittorrent" else "default"
                owner = f"model:{path[2]}" if path[:2] == ("intelligence", "backends") else f"{path[0]}:{name}"
                if (subject != owner and key not in (private_bindings or {})
                        and owner not in (expected or {}).get("credential_subjects", ())):
                    raise AgentError("permission_denied", msg("app_verify_credentials"))

    def _apply_settings_edits(self, parsed, target, current, changes, expected, remove, undo_removal,
                              private_bindings, check_tmm):
        writer = self.settings_file
        removing = bool(remove) or undo_removal
        if expected:
            _check_revert(parsed, current, changes, expected, undo_removal)
        for key, value in changes.items():
            assign(target, key, value)
        if expected:
            guards = expected.get("endpoints", {})
            if endpoint_subjects(changes) - guards.keys() or not endpoints_match(parsed.base, target, guards):
                raise AgentError("configuration_changed", msg("app_endpoint_mismatch"))
        if CALL_AUDIENCE.get() != "operator" and not remove:
            self._check_credential_edits(changes, expected, private_bindings)
        changed = {k for k, v in changes.items() if current.get(k) != v}
        notices = writer.authorize(changes, changed=changed, removing_service=removing)
        if check_tmm:
            writer.authorize(["tmm.visible_root"])
        effective = {**target, "pathspace": writer.config.data.get("pathspace", {})}
        for key in changes:
            source = setting_override(effective, key_parts(key))
            if source and not removing:
                raise SettingError("permission_denied", key, msg("setting_provider", source=source))
        if not expected:
            for key in changed:
                path = key_parts(key)
                if changes[key] is not None and (path[0] == "sources" or path == ("library", "path")):
                    try:
                        validate_storage_root(path, changes[key], existing_sources=parsed.base.get("sources", {}))
                    except SettingError as exc:
                        raise SettingError(exc.code, key, msg("source_path")) from None
        _prune_empty_tables(target, changes, changed)
        remaining = integration_settings(target, *remove) if remove else {}
        local_tmm = remove == ("tmm", "default") and set(remaining) == {"executable"}
        if remaining and not local_tmm:
            raise AgentError("permission_denied", msg("unmanaged_settings"))
        if "library.libraries" in changes or "library.path" in changes:
            self.recheck_library_sections(parsed, target)
        return changed, notices, local_tmm

    def _verify_tmm_path(self, candidate, sources, notices):
        if sources:
            mapping = tmm_sources_mapping(candidate, sources)
            mappings = mapping.get("mappings", [mapping])
        else:
            root = candidate.data.get("tmm", {}).get("visible_root")
            if not root and not candidate.path_space.has_view("tmm"):
                raise SettingError("invalid_path", "tmm.visible_root", SETTINGS_CATALOG["taskMessages"]["invalidSource"])
            mappings = [{"library": row["name"], "type": row["type"], "source": str(
                candidate.path_space.library_path("tmm", candidate.library, row["folder"], root))}
                for row in candidate.layout["libraries"]]
            sources = {row["type"]: row["source"] for row in mappings}
        evidence = self.verify_tmm_sources(candidate, mappings)
        if evidence["marker_used"]:
            notices.append(SETTINGS_CATALOG["taskMessages"]["markerEntry"])
        notices.extend(evidence.get("cleanup_notices", []))
        if evidence["cleanup_paths"]:
            notices.append(SETTINGS_CATALOG["taskMessages"]["markerCleanup"].format(
                paths="、".join(evidence["cleanup_paths"])))
        return {"stamp": tmm_path_stamp(candidate), "source": sources, "nfo_verified": True, **evidence}

    def _verify_library_form(self, candidate, changes, choices, plex_endpoint, verified, staged):
        existing_marker = self.settings_file.config.mount_markers.get("library")
        marker = changes.get("mount_markers.library", existing_marker)
        self.check_library_choices(candidate, choices, plex_endpoint, verified)
        if "library.path" in changes or marker and not existing_marker:
            staged.enter_context(stage_library_marker(candidate.library, marker))
        elif existing_marker and marker != existing_marker:
            Files(self.settings_file.config).root("library")
        folders = staged if "library.libraries" in changes else None
        return {"storage:default": self.check_library_storage(candidate, verified, folders)}

    def _verify_source_folder(self, candidate, source_folder, changes, checks, parsed, verified, staged):
        name, path = source_folder
        listing = self.browse_storage(str(path))
        if changes.get(display(("mount_markers", name))):
            staged.enter_context(stage_library_marker(path, DEFAULT_LIBRARY_MARKER, source=True))
        if not listing["readable"]:
            raise AgentError("storage_unavailable", msg("read_folder"))
        Files(candidate).verify_source(name)
        return self.verify_settings(candidate, [key for key in checks if key_parts(key)[0] == "qbittorrent"],
                                    parsed.base, verified=verified)

    def save_settings(self, changes, expected=None, *, confirm_redirect=None, remove=None, storage_batch=False,
                      expected_revision=None, source_folder=None, test_subject=None, guide_records=None,
                      plex_suggestion=None, plex_choices=None, plex_endpoint=None, reviewed_detection=None, locks_held=False,
                      private_bindings=None, private_stage=None, tmm_source=None, tmm_view_action=None):
        writer = self.settings_file
        operator = CALL_AUDIENCE.get() == "operator"
        notices = []
        verified = {}
        removed_hash = None
        undo_removal = bool(expected and expected.get("credential_subject") and expected["after"]
                            and all(v is None for v in expected["after"].values()))

        staged = ExitStack()
        library_form = (storage_batch and not source_folder and changes.keys() <= LIBRARY_FIELDS
                        and ("library.path" not in changes or bool(changes["library.path"])))
        impact_scope = {"source": "guide" if guide_records else (expected or {}).get("id")}
        requested = changes
        changes = {}
        plex_verification = None

        @contextmanager
        def stage_page(target):
            nonlocal plex_verification
            with private_stage(target):
                if "plex.token_file" in (private_bindings or {}) and not writer.config.data.get("plex"):
                    change = {"kind": "plex", "name": "default", "settings": target["plex"]}
                    check_reference_ownership(writer.config.data, change, bindings=private_bindings)
                    plex_verification = self.reconcile_new_plex(target, notices)
                yield

        def prepare(target, parsed):
            nonlocal removed_hash, notices
            if expected_revision is not None and writer.fingerprint[2] != expected_revision:
                raise AgentError("configuration_changed", PAGE_MESSAGES["revision"])
            # write_locked retries on concurrent edits. Rebuild each attempt from the original request.
            verified.clear()
            changes.clear()
            changes.update(requested)
            choices = self._prepare_plex_choices(changes, parsed, plex_choices, plex_endpoint, reviewed_detection)
            if not expected:
                _rename_category_libraries(parsed, changes)
            impact_scope["plex_choices"] = choices
            current = flattened(parsed.base)
            if library_form:
                _prepare_library_form(writer.config, current, parsed, requested, changes)
            if remove:
                removed_hash = _prepare_removal(parsed.base, current, changes, remove, removed_hash)
            changed, notices, local_tmm = self._apply_settings_edits(
                parsed, target, current, changes, expected, remove, undo_removal, private_bindings,
                tmm_view_action or tmm_source)
            checks = changes.keys() if storage_batch else changed
            if local_tmm:
                checks = set()  # Removing HTTP leaves the installation-managed local program in place.

            def verify_candidate(candidate):
                if library_form:
                    return self._verify_library_form(candidate, changes, choices, plex_endpoint, verified, staged)
                if source_folder:
                    return self._verify_source_folder(candidate, source_folder, changes, checks, parsed, verified, staged)
                bindings = expected.get("bindings", {}) if expected else private_bindings
                result = self.verify_settings(candidate, checks, parsed.base, bindings, verified, test_subject,
                                              plex_verification=plex_verification, plex_choices=choices)
                self.check_library_choices(candidate, choices, plex_endpoint, verified, checked=result, restoring=bool(expected))
                if plex_suggestion:
                    verified[PLEX_PROVISIONAL] = provisional_record(candidate, plex_suggestion)
                elif "plex.visible_root" in changes:
                    verified[PLEX_PROVISIONAL] = None
                if "tmm.visible_root" in changes or tmm_view_action:
                    verified["settings:tmm-path"] = None
                    if tmm_source or tmm_view_action == "verify":
                        verified["settings:tmm-path"] = self._verify_tmm_path(candidate, tmm_source, notices)
                if guide_records:
                    verified.update(guide_records(candidate))
                return result

            return verify_candidate

        def confirm_write(before, after):
            redirected = _check_redirect(before, after, changes, expected, confirm_redirect, operator)
            return redirected or storage_batch or removing

        removing = bool(remove) or undo_removal
        forget = [PRIVATE_PENDING] if private_bindings else []
        if guide_records or (CALL_AUDIENCE.get() in {"operator", "web"} and expected is None
                             and requested.get("automation.sync_downloads") is True):
            forget.append("download-sync:fresh-setup")
        # Guide completion holds setup while checking the reviewed fingerprints.
        locks = nullcontext() if locks_held else settings_locks(self.store, setup_held=bool(guide_records))
        preferences_only = bool(requested) and all(
            key == "ui.language" or key.startswith(("preferences.", "plugins.")) for key in requested)
        with locks:
            entry, verification = writer.write_locked(
                prepare, "cli" if operator else "web", setting_paths=changes, preserve_layout=preferences_only,
                stage=stage_page if private_bindings else lambda _: staged,
                credential_subjects=sorted(endpoint_subjects(private_bindings or {})),
                credential_subject=":".join(remove) if remove else (expected or {}).get("credential_subject"),
                skip_unchanged=preferences_only or storage_batch or plex_choices is not None or remove == ("tmm", "default"),
                extra=verified, forget=forget, impact_scope=impact_scope, removing_service=removing,
                confirm_write=confirm_write)
            if entry is None and (plex_choices is not None or library_form):
                self.store.remember_many(verified.items())
            if library_form and entry is None:
                self.store.audit("storage:default", "library_verified")
            revision = writer.fingerprint[2]
            if private_bindings:
                retry_private_cleanup(self.store, writer.path)
        return {"id": entry["id"] if entry else None, "keys": entry["keys"] if entry else [], "notices": notices, "revision": revision,
                **({"tmm_verification": verified["settings:tmm-path"]} if verified.get("settings:tmm-path") else {}),
                **({"verification": verification} if storage_batch else {})}

    def verify_settings(self, config, changes, previous=None, bindings=None, verified=None, test_subject=None,
                        *, plex_verification=None, plex_choices=()):
        subjects = {test_subject} if test_subject else set()
        for key in changes:
            path = key_parts(key)
            kind = path[0]
            if path[:2] == ("intelligence", "backends") and path[-1] in {
                    "url", "url_env", "model", "model_env", "provider", "preset", "key_env", "key_file"}:
                backend = integration_settings(config.data, "model", path[2])
                if backend.get("key_file") or backend.get("key_env") or model_provider(backend) == "ollama":
                    subjects.add(("model", path[2]))
            elif kind in {"sources", "mount_markers"} or path == ("library", "path"):
                subjects.add(("storage", "default"))
            elif kind in CREDENTIALS and (kind not in {"tmdb", "resource_source"} or
                                          path[-1] in {"url", "url_env", "token_env", "token_file"}):
                subjects.add((kind, path[1] if kind == "qbittorrent" else "default"))
        results = {}
        for kind, name in sorted(subjects):
            settings = integration_settings(config.data, kind, name)
            change = {"kind": kind, "name": name, "settings": settings}
            check_reference_ownership(previous or {}, change, bindings=bindings)
            if kind in CREDENTIALS and not settings:
                continue
            if (kind == "tmm" and not ("url" in settings or "url_env" in settings)
                    and not any(key in changes for key in ("tmm.url", "tmm.url_env"))):
                continue
            endpoint_keys = [key for key in changes if key_parts(key)[:-1] == integration_path(kind, name)
                             and key_parts(key)[-1] in {"url", "url_env"}]
            if kind == "tmm" and endpoint_keys and not (settings.get("url") or settings.get("url_env")):
                raise SettingError("configuration", endpoint_keys[0], msg("keep_url"))
            if kind == "storage":
                for key in changes:
                    path = key_parts(key)
                    if path[0] == "mount_markers" and path[1] in config.mount_markers and path[1] not in config.path_space.roots:
                        raise SettingError("configuration", key, msg("marker_root"))
            try:
                stamp = verification_stamp(config, kind, name) if kind in CREDENTIALS else None
                retained = {}
                if kind == "plex" and changes and not any(key.startswith("plex.") and key != "plex.visible_root" for key in changes):
                    retained = {library: identity for library, identity in plex_assignments(library_layout(previous or {})).items()
                                if library not in plex_choices}
                details = {}
                verify_login = bool(endpoint_keys) or any(key_parts(k)[:-1] == integration_path(kind, name)
                                                          for k in bindings or {})
                checked = plex_verification if kind == "plex" else None
                results[kind + ":" + name] = checked or verify(
                    config, change, self.integrations, require_credentials=verify_login,
                    retained_sections=retained, details=details)
                if verified is not None and stamp and not details.get("unavailable_retained"):
                    verified[verified_key(kind, name)] = stamp
            except SettingError:
                raise
            except Exception as exc:
                keys = endpoint_keys or sorted(changes)
                reason = msg("marker_unavailable") if kind == "storage" else verification_reason(exc, kind)
                raise SettingError("verification_failed", ", ".join(keys), reason) from None

        return results

    def save_automation(self, changes, revision, *, guide_records=None):
        if not isinstance(changes, dict) or not revision:
            raise AgentError("invalid_arguments", msg("automation_revision"))
        for key in changes:
            if key == "preferences.ignore" and guide_records is None:
                continue
            path = key_parts(key)
            if len(path) != 2 or path[0] not in {"automation", "permissions"} or display(path) != key or not lookup(path):
                raise AgentError("invalid_arguments", msg("automation_fields"))
        result = self.save_settings(changes, expected_revision=revision, guide_records=guide_records)
        if CALL_AUDIENCE.get() == "web" and not guide_records:
            result["effective"] = self.settings_show()
        return result

    @capability("mutate", confirmation="by_setting_tier")
    def adopt_download_folder(self, path: str, instance: str | None = None, remote: str | None = None,
                             expected_revision: str | None = None):
        """Adopt a browsable folder and, when requested, its downloader path in one verified edit."""
        if not isinstance(path, str) or not path or bool(instance) != bool(remote):
            raise AgentError("invalid_arguments", msg("choose_mapping"))
        revision = expected_revision if expected_revision is not None else self.config.fingerprint[2]
        if CALL_AUDIENCE.get() == "web" and expected_revision is None:
            raise AgentError("invalid_arguments", msg("settings_revision"))
        listing = self.browse_storage(path)
        folder = Path(path)
        library = self.config.library
        if library and (folder.is_relative_to(library) or library.is_relative_to(folder)):
            raise AgentError("invalid_path", msg("download_outside"))
        roots = self.config.roots
        parents = download_sources(folder, roots)
        if len(parents) > 1 or any(root != folder and root.is_relative_to(folder) for root in roots.values()):
            raise AgentError("invalid_path", msg("source_overlap"))
        changes = {}
        if parents:
            name = parents[0]["source"]
        else:
            name = "downloads"
            index = 1
            while name in roots:
                index += 1
                name = f"downloads-{index}"
            changes[display(("sources", name))] = str(folder)
            if listing["writable"] or (folder / DEFAULT_LIBRARY_MARKER).exists():
                changes[display(("mount_markers", name))] = DEFAULT_LIBRARY_MARKER
        if instance:
            settings = integration_settings(self.config.data, "qbittorrent", instance)
            if not settings:
                raise AgentError("not_found", msg("connect_qbit"))
            save = absolute(remote)
            source = roots.get(name, folder)
            mappings = settings.get("mappings", [])
            route = "qbit." + instance
            try:
                mapped_name, relative = self.config.path_space.download_folder(
                    route, str(save), {**roots, name: source}, mappings)
            except AgentError as exc:
                if exc.code != "unmapped_download" or self.config.path_space.has_view(route):
                    raise AgentError("invalid_path", msg("path_mismatch")) from None
                mapping = {"remote": str(save), **(parents[0] if parents else {"source": name})}
                changes[display(("qbittorrent", instance, "mappings"))] = [*mappings, mapping]
            else:
                if mapped_name != name or source / relative != folder:
                    raise AgentError("invalid_path", msg("mapped_elsewhere"))
        return self.save_settings(changes, expected_revision=revision, storage_batch=True, source_folder=(name, folder))

    @capability("mutate", confirmation="by_setting_tier")
    def save_plex_libraries(self, sections: dict, expected_revision: str, reviewed_path: str | None = None,
                            accept_suggestion: bool = False, apply_detected: bool = False, reviewed_sections: dict | None = None,
                            endpoint: str | None = None):
        """Save the selected libraries or an explicitly reviewed global path."""
        if self.config.fingerprint[2] != expected_revision:
            raise AgentError("configuration_changed", msg("settings_stale"))
        if not sections and endpoint != plex_endpoint_stamp(self.config):
            raise AgentError("configuration_changed", PAGE_MESSAGES["plex_connection"])
        if apply_detected:
            sections = plex_section_choices(sections, self.config.layout["libraries"])
            if sections or accept_suggestion or not reviewed_path:
                raise AgentError("invalid_arguments", msg("separate_plex"))
            library = self.config.library
            root = None if library and reviewed_path == str(library.resolve()) else reviewed_path
            return self.save_settings({"plex.visible_root": root}, expected_revision=expected_revision,
                                      reviewed_detection=reviewed_path, plex_endpoint=endpoint)
        changes, review = self.plex_library_update(sections, reviewed_path, accept_suggestion, reviewed_sections)
        return self.save_settings(changes, expected_revision=expected_revision, plex_endpoint=endpoint, **review)

    def plex_library_update(self, sections, reviewed_path, accept_suggestion, reviewed_sections=None):
        sections = plex_section_choices(sections, self.config.layout["libraries"])
        if sections and accept_suggestion:
            raise AgentError("invalid_arguments", msg("save_library_selection"))
        if sections:
            return {}, {"plex_choices": sections}
        report = self.detect_plex_paths()
        detected_path = report["visible_root"] if report.get("status") == "matched" else ""
        suggestion = report.get("suggestion") if accept_suggestion else None
        if accept_suggestion and (not suggestion or reviewed_path != suggestion["visible_root"]
                                  or reviewed_sections != report["reviewed_sections"]):
            raise AgentError("configuration_changed", SETTINGS_CATALOG["taskMessages"]["plexSuggestionChanged"])
        if not accept_suggestion and reviewed_path != detected_path:
            raise AgentError("configuration_changed", msg("plex_folder_changed"))
        changes = {}
        if suggestion:
            changes["plex.visible_root"] = suggestion["visible_root"]
        elif report["status"] == "matched" and not self.provisional_plex_path():
            changes["plex.visible_root"] = None if report["same_path"] else report["visible_root"]
        if not changes:
            raise AgentError("invalid_arguments", msg("select_destination"))
        return changes, {"plex_suggestion": suggestion, "plex_choices": sections,
                         "test_subject": ("plex", "default")}

    @capability("mutate", confirmation="by_setting_tier")
    def settings_update(self, key: str, value=None, unset: bool = False, confirm_redirect: dict | None = None,
                        expected_revision: str | None = None, plex_endpoint: str | None = None):
        if (value is None) != unset:
            raise AgentError("invalid_arguments", msg("app_toml_value"))
        if key == "automation" and not unset:
            return self.save_automation(value, expected_revision)
        if key == "libraries" and not unset:
            if not expected_revision or not isinstance(value, dict) or not value or value.keys() - LIBRARY_FIELDS:
                raise AgentError("invalid_arguments", msg("library_revision"))
            for field in value.keys() & LANGUAGE_KEYS:
                validate_language(field, value[field])
            return self.save_settings(value, storage_batch=value.keys() != {"preferences.categories"},
                                      expected_revision=expected_revision, plex_endpoint=plex_endpoint)
        if key == "storage" and not unset:
            if not isinstance(value, dict):
                raise AgentError("invalid_arguments", PAGE_MESSAGES["storage_form"])
            changes = {}
            for field, item in value.items():
                path = key_parts(field)
                if field in LANGUAGE_KEYS:
                    validate_language(field, item)
                elif len(path) != 2 or not (path == ("library", "path") or path[0] in {"sources", "mount_markers"}):
                    raise AgentError("invalid_arguments", PAGE_MESSAGES["storage_keys"])
                if display(path) in changes or item is not None and not isinstance(item, str):
                    raise AgentError("invalid_arguments", PAGE_MESSAGES["storage_value"])
                changes[display(path)] = item
            verify_storage = not changes or bool(changes.keys() - LANGUAGE_KEYS)
            result = self.save_settings(changes, storage_batch=verify_storage, expected_revision=expected_revision)
            if CALL_AUDIENCE.get() == "web" and changes.keys() & LANGUAGE_KEYS:
                result["effective"] = self.settings_show()
            return result
        path = key_parts(key)
        if path[0] == "plugins":
            raise AgentError("permission_denied", msg("plugin_editor"))
        if path == ("preferences", "corrections") and CALL_AUDIENCE.get() != "operator":
            raise AgentError("permission_denied", msg("config_correction_review"))
        if unset and len(path) == 3 and path[:2] == ("intelligence", "backends"):
            return self.save_settings({}, remove=("model", path[2]), expected_revision=expected_revision)
        if unset and ((len(path) == 2 and path[0] == "qbittorrent") or
                      (len(path) == 1 and path[0] in {"tmm", "plex", "tmdb", "resource_source"})):
            return self.save_settings({}, remove=(path[0], path[1] if len(path) == 2 else "default"),
                                      expected_revision=expected_revision)
        return self.save_settings({display(path): value}, confirm_redirect=confirm_redirect,
                                  expected_revision=expected_revision, plex_endpoint=plex_endpoint)

    @capability("mutate", confirmation="by_setting_tier")
    def settings_revert(self, entry_id: str, confirm_redirect: dict | None = None, expected_revision: str | None = None):
        entry = self.store.recall(HISTORY + entry_id)
        if not entry:
            raise AgentError("not_found", msg("app_setting_entry"))
        for side, values in (self.store.recall("settings:undo_urls:" + entry_id) or {}).items():
            entry[side].update(values)
        return self.save_settings(entry["before"], expected=entry, plex_endpoint=entry.get("plex_endpoint"),
                                  confirm_redirect=confirm_redirect, expected_revision=expected_revision)
