"""Reviewable configuration changes and opaque credential references.

Credential values are written by app.secrets, never here.
"""

import hashlib
import json
import re
import secrets
from contextlib import ExitStack
from copy import deepcopy
import tomlkit
from pathlib import Path
from urllib.parse import urlsplit

from ..intelligence import model_endpoint, test_connection
from ..i18n import msg
from ..errors import SettingError
from ..integrations.http import HTTP, endpoint, secret, secret_directory
from ..integrations.resources import catalog_settings, resource_object
from ..integrations.scrapers.tmm import probe_tmm, tmm_probe_timeout
from .libraries import apply_plex_choices, explicit_layout, library_layout, plex_assignments, plex_sections_include
from .catalog import DEPLOYMENT, LIBRARY_MESSAGES, display, key_parts, lookup
from .file_service import CALL_AUDIENCE, MIGRATED, assign, differences, flattened, setting_errors
from .settings import PROPOSABLE_PERMISSIONS, AgentError, Automation, Config, parse_destinations, parse_permissions, require_unique_mappings, validate_public
from ..library.files import Files
from ..store.store import MemoryReader, encode
from ..paths.topology import absolute, translate


CREDENTIALS = {"qbittorrent": ("username", "password"), "tmm": ("key",), "plex": ("token",),
               "tmdb": ("token",), "resource_source": ("token",), "model": ("key",)}

PUBLIC_OPTIONS = {"qbittorrent": {"mappings", "category", "type"}, "tmm": {"visible_root"}, "plex": {"visible_root", "type"},
                  "tmdb": set()}
TMM_RETAINED = {"request_timeout", "pending_wait_minutes", "timeout", "executable"}


def provider_credentials(kind, settings):
    if kind == "qbittorrent" and settings.get("type") == "deluge":
        return ("password",)
    return CREDENTIALS.get(kind, ())


def validate_storage_root(path, value, *, existing_sources=()):
    if path == ("library", "path"):
        reason = msg("config_library_root")
    else:
        key = path[1]
        # The loader accepts quoted TOML keys. Only new sources need a new identifier.
        if (not isinstance(key, str) or key in {"library", "uploads"}
                or key not in existing_sources and not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", key)):
            raise SettingError("invalid_arguments", "sources", msg("config_source_name"))
        reason = msg("config_source_root")
    with setting_errors([display(path)], reason, "invalid_path"):
        absolute(value)


def normalize(kind, name, settings, *, rotation=False, existing=None):
    if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", name) or not isinstance(settings, dict):
        raise AgentError("invalid_arguments", msg("config_service_input"))
    if kind == "libraries":
        if set(settings) != {"libraries", "defaults", "exceptions"}:
            raise SettingError("invalid_arguments", "library", LIBRARY_MESSAGES["requiredLayout"])
        return library_layout({"library": settings})
    if kind == "storage":
        if set(settings) != {"sources", "library"} or not isinstance(settings["sources"], dict):
            raise SettingError("invalid_arguments", "sources, library.path", msg("config_storage_input"))
        existing = existing or {}
        sources = existing.get("sources", {})
        for key, value in settings["sources"].items():
            if key not in sources or sources[key] != value:
                validate_storage_root(("sources", key), value, existing_sources=sources)
        if not settings["library"] or settings["library"] != existing.get("library", {}).get("path"):
            validate_storage_root(("library", "path"), settings["library"])
        return settings
    if kind == "mounts":
        if set(settings) != {"mounts"}:
            raise SettingError("invalid_arguments", "path_evidence.mounts", msg("config_mount_rows"))
        with setting_errors(["path_evidence.mounts"], msg("config_mounts"), "invalid_arguments"):
            translate(Path.cwd(), settings["mounts"])
        return settings
    # Policy sections share the configuration file's validation.
    if kind in {"automation", "permissions"}:
        if kind == "permissions" and not settings:
            raise SettingError("invalid_arguments", kind, msg("config_permission_required"))
        for field, value in settings.items():
            try:
                if kind == "permissions":
                    parse_permissions({field: value}, PROPOSABLE_PERMISSIONS)
                else:
                    Automation.parse({field: value})
            except AgentError as exc:
                location = display((kind, field)) if isinstance(field, str) else kind
                raise SettingError(exc.code, location, str(exc)) from None
        return settings
    if kind == "destinations":
        if set(settings) != {"rules"}:
            raise SettingError("invalid_arguments", "destinations", msg("config_destination_rules"))
        with setting_errors(["destinations"], msg("config_invalid_rules"), "invalid_arguments"):
            parse_destinations(settings["rules"])
        return settings
    allowed = {"url"} | PUBLIC_OPTIONS.get(kind, set())
    if rotation:  # Preserve supported file configuration, including indirect endpoints.
        allowed.add("url_env")
        if kind == "tmm":
            allowed.update(TMM_RETAINED)
    if kind not in PUBLIC_OPTIONS:
        raise AgentError("invalid_arguments", msg("config_public_settings"))
    section = display((kind, name)) if kind == "qbittorrent" else kind
    for field in settings:
        if field not in allowed:
            location = section + "." + display((field,)) if isinstance(field, str) else section
            raise SettingError("invalid_arguments", location, msg("config_public_field"))
    location = section + ".url"
    if "url" in settings:
        if not isinstance(settings["url"], str):
            raise SettingError("invalid_arguments", location, msg("config_http_url"))
        with setting_errors([location], msg("config_service_url"), "invalid_arguments"):
            endpoint_key(settings["url"])
            settings = {**settings, "url": HTTP(settings["url"]).url}
    elif kind != "tmdb" and not (rotation and isinstance(settings.get("url_env"), str) and settings["url_env"]):
        raise SettingError("invalid_arguments", location, msg("config_http_url"))
    validate_public(kind, settings, section)
    if kind == "qbittorrent" and "mappings" in settings and not rotation:
        require_unique_mappings(settings["mappings"], section + ".mappings")
    return settings


def file_references(data):
    if isinstance(data, dict):
        for key, value in data.items():
            if key.endswith("_file") and isinstance(value, str):
                yield value
            else:
                yield from file_references(value)
    elif isinstance(data, list):
        for item in data:
            yield from file_references(item)


def reference_exists(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def stage_credentials(store, effective, kind, name, integration, previous, settings, fields, *, rotation=False):
    # Called under the setup lock. A repeated ordinary request can return its existing draft,
    # including any values already entered. Each distinct draft owns its newly allocated files.
    request = None
    if not rotation:
        request = hashlib.sha256(encode([kind, name, previous, settings, fields,
                                         subject_hash(effective, f"{kind}:{integration}")]).encode()).hexdigest()
    active = set(file_references(effective))
    for scope, draft, _ in store.recall_all("setup:draft:"):
        if request and draft.get("request") == request and not draft.get("discarded"):
            staged = draft["after"]["settings"]
            if active.isdisjoint(staged[f"{field}_file"] for field in fields):
                return {"id": scope.removeprefix("setup:draft:"), "status": "NEEDS_APPROVAL", **draft}
    refs = allocate_references(store, effective, kind, name, fields)
    return record_proposal(store, effective, kind, integration, previous, {**settings, **refs}, request=request, allocated=refs,
                           inherited=list(file_references(settings)))


def allocate_references(store, effective, kind, name, fields):
    reserved = set(file_references(effective))
    for _, draft, _ in store.recall_all("setup:draft:"):
        reserved.update(file_references(draft))
    directory = secret_directory()
    while True:
        nonce = secrets.token_hex(6)
        refs = {f"{field}_file": f"{kind}_{name}_{nonce}_{field}" for field in fields}
        if reserved.isdisjoint(refs.values()) and not any(reference_exists(directory / ref) for ref in refs.values()):
            return refs


def allocated_to(kind, name, key, ref):
    field = key.removesuffix("_file")
    if field not in CREDENTIALS.get(kind, ()) or not isinstance(ref, str):
        return False
    instance = re.escape(name) if kind in {"qbittorrent", "model"} else r"[a-zA-Z0-9_-]{1,32}"
    return bool(re.fullmatch(rf"{kind}_{instance}_[0-9a-f]{{12}}_{field}", ref))


def integration_path(kind, name):
    if kind == "model":
        return ("intelligence", "backends", name)
    return (kind, name) if kind == "qbittorrent" else (kind,)


def integration_settings(effective, kind, name):
    section = effective
    for part in integration_path(kind, name):
        section = section.get(part, {})
    return section


def endpoint_key(url):
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment):
        raise ValueError(msg("config_service_url"))
    port = parts.port
    if port is None:
        port = 443 if parts.scheme == "https" else 80
    return parts.scheme, parts.hostname, port, parts.path.rstrip("/")


def proposal_heads(store, heads=None):
    """The head of each review chain is an ID. Its values never configure the application."""
    if not store.recall(MIGRATED):
        return store.recall("setup:active") or {}
    if heads is None:
        heads = store.recall("settings:proposal_heads") or {}
    current = {}
    for key, identifier in heads.items():
        if identifier == "legacy":
            current[key] = store.recall("setup:active")[key]
        elif isinstance(identifier, list):
            proposal_id, side = identifier
            current[key] = get_proposal(store, proposal_id)[side]
        elif identifier:
            current[key] = get_proposal(store, identifier)["after"]
    return current


def live_data(store, config):
    legacy = {} if store.recall(MIGRATED) else store.recall("setup:active") or {}
    data = config.effective_data(legacy, from_disk=True)
    return explicit_layout(data) if "sections" in data.get("plex", {}) else data


def proposal_paths(kind, integration, settings):
    if kind == "storage":
        return ["library.path", *(display(("sources", k)) for k in settings["sources"])]
    if kind == "libraries":
        return ["library.libraries", "library.defaults.movie", "library.defaults.tv", "library.exceptions"]
    if kind == "mounts":
        return ["path_evidence.mounts"]
    if kind == "destinations":
        return ["destinations"]
    section = (kind, integration) if kind == "qbittorrent" else (kind,)
    return [display((*section, key, child)) if isinstance(value, dict) else display((*section, key))
            for key, value in settings.items() for child in (value if isinstance(value, dict) else [None])]


def propose(store, config, effective, kind, name, settings, guard, *, assisted=False):
    if not isinstance(kind, str):
        raise AgentError("invalid_arguments", msg("config_service_kind"))
    if kind in DEPLOYMENT:
        raise AgentError("permission_denied", msg("config_deployment"), details={"reason": "deployment"})
    settings = normalize(kind, name, settings, existing=effective)
    current = proposal_heads(store)
    integration = name if kind == "qbittorrent" else "default"
    key = f"{kind}:{integration}"
    previous = current.get(key)

    def guard_change(proposed):
        change = {"kind": kind, "name": integration, "settings": proposed}
        target = config.overlay(deepcopy(effective), {key: change})
        before = explicit_layout(effective) if kind == "libraries" else effective
        guard(differences(flattened(before), flattened(target)))
        config.candidate(target).validate_references()

    if kind in PUBLIC_OPTIONS:
        configured = integration_settings(effective, kind, integration)
        if kind == "tmm" and "executable" in configured:
            settings = {**settings, "executable": configured["executable"]}
        if "type" in configured:
            settings.setdefault("type", configured["type"])
        same_provider = settings.get("type", kind) == configured.get("type", kind)
        same_endpoint = same_provider and ("url" not in settings or
                                            effective_endpoint(effective, key) == list(endpoint_key(settings["url"])))
        if same_endpoint or assisted:
            options = PUBLIC_OPTIONS[kind] | (TMM_RETAINED if kind == "tmm" else set())
            settings = {**{k: configured[k] for k in options if k in configured}, **settings}
        if same_endpoint:
            if "url_env" in configured or "url" in configured:
                settings.pop("url", None)
                settings.update({k: configured[k] for k in ("url", "url_env") if k in configured})
            for field in provider_credentials(kind, settings):
                for source in ("file", "env"):
                    ref = f"{field}_{source}"
                    if configured.get(ref):
                        settings[ref] = configured[ref]
                        break
        anonymous = kind == "qbittorrent" and same_endpoint and not downloader_uses_login(configured)
        missing = [field for field in provider_credentials(kind, settings)
                   if not anonymous and not (settings.get(f"{field}_file") or settings.get(f"{field}_env"))]
        guard_change({**settings, **{f"{field}_file": "" for field in missing}})
        if missing:
            return stage_credentials(store, effective, kind, name, integration, previous, settings, missing)
        return record_proposal(store, effective, kind, integration, previous, settings, inherited=list(file_references(settings)))
    guard_change(settings)
    if previous and kind in {"automation", "permissions"}:
        fields = list(settings)
        settings = {**previous["settings"], **settings}
        return record_proposal(store, effective, kind, integration, previous, settings, fields=fields)
    return record_proposal(store, effective, kind, integration, previous, settings)


def propose_rotation(store, config, kind, name, guard):
    if not isinstance(kind, str) or kind not in PUBLIC_OPTIONS or not isinstance(name, str):
        raise AgentError("invalid_arguments", msg("config_credential_kind"))
    integration = name if kind == "qbittorrent" else "default"
    previous = proposal_heads(store).get(f"{kind}:{integration}")
    effective = live_data(store, config)
    settings = integration_settings(effective, kind, integration)
    if not settings:
        raise AgentError("not_found", msg("config_unknown_service"))
    credential_keys = {f"{field}_{source}" for field in CREDENTIALS[kind] for source in ("env", "file")}
    if kind == "tmdb":
        public = {key: settings[key] for key in ("url", "url_env") if key in settings}
    else:
        public = {key: value for key, value in settings.items() if key not in credential_keys}
    guard(proposal_paths(kind, integration, {key: "" for key in credential_keys
                                              if key in settings or key.endswith("_file")}))
    normalize(kind, name, public, rotation=True)
    return stage_credentials(store, effective, kind, name, integration, previous, public, provider_credentials(kind, settings),
                             rotation=True)


def record_proposal(store, effective, kind, integration, previous, settings, *, request=None, inherited=(), fields=None,
                    allocated=None):
    key = f"{kind}:{integration}"
    change = {"kind": kind, "name": integration, "settings": settings}
    draft = {"key": key, "before": previous, "after": change, "subject_hash": subject_hash(effective, key)}
    if kind == "libraries" and plex_assignments(settings) != plex_assignments(library_layout(effective)):
        draft["plex_endpoint"] = plex_connection_stamp(effective)
    if fields is not None:
        draft["fields"] = fields
    if allocated:
        draft["allocated"] = allocated
    if inherited:
        draft["inherited"] = inherited
    if request:
        draft["request"] = request
    identifier = hashlib.sha256(encode(draft).encode()).hexdigest()[:32]
    while (existing := store.recall(f"setup:draft:{identifier}")) and existing.get("discarded"):
        identifier = hashlib.sha256(identifier.encode()).hexdigest()[:32]
    if not existing:
        comparison = proposal_comparison(effective, draft)
        store.remember_many([(f"setup:draft:{identifier}", draft), (f"setup:comparison:{identifier}", comparison)])
        status = "NEEDS_APPROVAL"
    else:
        heads = store.recall("settings:proposal_heads") or {}
        status = reviewed_status(store, identifier, draft, proposal_heads(store, heads), effective, heads)
    return {"id": identifier, "status": status, **draft}


def proposed_change(draft):
    after = draft["after"]
    if "fields" in draft:
        return {**after, "settings": {key: after["settings"][key] for key in draft["fields"]}}
    return after


def proposal_comparison(effective, draft):
    before = flattened(effective)
    after = flattened(Config.overlay(deepcopy(effective), {draft["key"]: proposed_change(draft)}))
    return [{"key": key, "before": before.get(key), "after": after.get(key)} for key in differences(before, after)]


def reference_owners(values, key, ref):
    source = key.rsplit("_", 1)[1]
    return {display(path[:-1]) for setting, value in values.items()
            if value == ref and (path := key_parts(setting))[-1].endswith("_" + source)
            and lookup(path).credential}


def reference_bindings(values, keys):
    bindings = {}
    for key in keys:
        ref = values.get(key)
        if ref and (spec := lookup(key_parts(key))) and spec.credential:
            bindings[key] = {"reference": ref, "owners": sorted(reference_owners(values, key, ref))}
    return bindings


def check_reference_ownership(current, change, *, owned=None, bindings=None):
    kind = change["kind"]
    prefix = integration_path(kind, change["name"])
    previous = integration_settings(current, kind, change["name"])
    settings = change["settings"]
    if (kind in {"qbittorrent", "plex"} and settings
            and previous.get("type", kind) != settings.get("type", kind)):
        # Credentials and library IDs are scoped to a server, even at the same URL.
        if kind == "plex" and plex_assignments(library_layout(current)):
            raise AgentError("invalid_arguments", msg("config_switch_sections"))
        if any(previous.get(k) and previous[k] == settings.get(k)
               for field in CREDENTIALS[kind] for k in (field + "_file", field + "_env")):
            raise AgentError("permission_denied", msg("config_switch_service"))
    if owned is None and bindings is None and CALL_AUDIENCE.get() == "operator":
        return
    for field in CREDENTIALS.get(kind, ()):
        for source in ("file", "env"):
            key = f"{field}_{source}"
            ref = change["settings"].get(key)
            if not ref or ref == previous.get(key):
                continue
            path = display((*prefix, key))
            if bindings is None:
                original = (owned or {}).get(key)
                owners = {display(prefix)}
            else:
                binding = bindings.get(path, {})
                original = binding.get("reference")
                owners = set(binding.get("owners", ()))
            if (ref != original or display(prefix) not in owners
                    or not reference_owners(flattened(current), path, ref) <= owners):
                raise AgentError("permission_denied", msg("config_credential_owner"))


def downloader_uses_login(settings):
    return settings.get("type") == "deluge" or any(
        settings.get(field + suffix) for field in CREDENTIALS["qbittorrent"] for suffix in ("_env", "_file"))


def verify(config, change, integrations, *, require_credentials=True, details=None, retained_sections=None):
    """Check a proposed change against the candidate configuration.

    External clients come from the injected integrations, and their replies are untrusted.
    """
    kind, settings = change["kind"], change["settings"]
    if kind == "resource_source":
        settings = catalog_settings(settings, config.catalog_plugin)
    if kind == "model":
        result = test_connection(settings)
        if result["code"] != "ok":
            raise SettingError(result["code"], display(integration_path(kind, change["name"])), result["message"])
        return result
    for field in provider_credentials(kind, settings):
        if kind == "qbittorrent" and not downloader_uses_login(settings):
            continue
        if kind == "resource_source" and not (settings.get("token_file") or settings.get("token_env")):
            continue
        if require_credentials and not secret(settings, field):
            raise AgentError("configuration", msg("config_private_field", field=field))
    if kind == "tmdb":
        response = integrations.metadata(settings, config.language).get("/configuration")
        if not isinstance(response, dict) or not isinstance(response.get("images"), dict):
            raise AgentError("verification_failed", msg("config_tmdb_response"))
        return "verified_configuration"
    if kind == "resource_source":
        response = integrations.resources(settings).search("", 1)
        if not isinstance(resource_object(response).get("items"), list):
            raise AgentError("verification_failed", msg("config_catalog_response"))
        return "verified_resource_catalog"
    if kind == "qbittorrent":
        downloader = integrations.downloader(change["name"], settings, config.roots, config.path_space)
        version = downloader.api_version()  # untrusted: only a dotted number counts as access
        if not isinstance(version, str) or not re.fullmatch(r"\d+(?:\.\d+)+", version, re.ASCII):
            raise AgentError("authentication", msg("config_qbit_access"))
        return "authenticated_api"
    if kind == "tmm":
        scraper = integrations.scraper(settings, config.path_space)
        probe_tmm(scraper, tmm_probe_timeout(settings))
        return "authenticated_api_remote_path_unverified"
    if kind == "plex":
        validate_public(kind, settings)
        server = integrations.media_server(settings, config.path_space)
        sections = server.libraries()  # untrusted
        choices = plex_assignments(config.layout)
        # A previously selected section can disappear from this token's view during an unrelated edit.
        retained = retained_sections or {}
        required = {section for name, section in choices.items() if retained.get(name) != section}
        if not plex_sections_include(sections, required, settings.get("type", "plex")):
            raise AgentError("configuration", msg("config_plex_libraries"),
                             details={"reason": "plex_not_found"})
        if details is not None:
            # A manual choice may use a section of another content type; match the number only.
            numbers = {key for _, key in sections}
            missing = [name for name, (_, section) in choices.items() if section not in numbers]
            if missing:
                # Clear a stored choice only when the server listed every section.
                listing = server.libraries(details=True)
                if isinstance(listing, dict) and listing.get("complete") is True:
                    details["unavailable_retained"] = missing
            details["libraries"] = sum(kind in {"movie", "show"} for kind, _ in sections)
        return "authenticated_sections_remote_path_unverified"
    if kind == "storage":
        Files(config).verify_roots()
        return "local_roots_accessible"
    if kind in {"permissions", "destinations"}:
        return "policy_validated"
    return "mount_evidence_recorded"


def get_proposal(store, identifier):
    if not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{32}", identifier):
        raise AgentError("invalid_arguments", msg("config_proposal_id"))
    draft = store.recall(f"setup:draft:{identifier}")
    if not draft:
        raise AgentError("not_found", msg("config_unknown_proposal"))
    return {"id": identifier, **draft}


PROPOSAL_STATES = ("NEEDS_APPROVAL", "APPLIED", "SUPERSEDED", "NEEDS_RECREATION", "DISCARDED")


def proposal_status(identifier, draft, current, heads):
    if draft.get("discarded"):
        return "DISCARDED"
    active = current.get(draft["key"])
    if heads.get(draft["key"]) == identifier:
        return "APPLIED"
    return "NEEDS_APPROVAL" if active == draft["before"] else "SUPERSEDED"


def reviewed_status(store, identifier, draft, current, effective, heads):
    state = proposal_status(identifier, draft, current, heads)
    if "subject_hash" not in draft or state in {"SUPERSEDED", "DISCARDED"}:
        return state
    if state == "APPLIED":
        undo = store.recall("settings:undo:" + identifier)
        if undo and not rollback_matches(effective, draft, undo):
            return "NEEDS_RECREATION"
    elif not subject_matches(effective, draft["key"], draft):
        return "NEEDS_RECREATION"
    return state


def pending_proposals(db, effective, limit=None, offset=0):
    """Page the same indexed predecessor matches and drifted active heads used by the badge."""
    reader = MemoryReader(db)
    ids = reader.recall("settings:proposal_heads") or {}
    legacy = reader.recall("setup:active") or {}
    heads = {} if reader.recall(MIGRATED) else dict(legacy)
    stale, applied = [], []
    # Only the active chain heads need drift checks. Retrieve them and their undo records together.
    records = db.execute("""
        SELECT h.key, h.type, d.scope, d.value, u.value AS undo
        FROM json_each(?) h
        JOIN memory d ON d.scope='setup:draft:' || CASE WHEN h.type='array'
             THEN json_extract(h.value,'$[0]') ELSE h.value END
        LEFT JOIN memory u ON u.scope='settings:undo:' || h.value
        """, (encode(ids),))
    for row in records:
        key = row["key"]
        draft = json.loads(row["value"])
        if row["type"] == "array":
            prior = draft[ids[key][1]]
            if prior is not None:
                heads[key] = prior
        else:
            heads[key] = draft["after"]
            applied.append(row["scope"])
            if row["undo"] and "subject_hash" in draft and not rollback_matches(effective, draft, json.loads(row["undo"])):
                stale.append(row["scope"])
    heads.update({key: legacy[key] for key, head in ids.items() if head == "legacy"})

    # Seek past subjects with an active head in the NULL-predecessor index. Thousands of superseded
    # drafts for a single subject then cost the same as one. Subject keys start with an ASCII kind.
    keys = ["", *sorted(heads), chr(0x10ffff)]
    params = {"gaps": encode(list(zip(keys, keys[1:]))), "heads": encode(heads),
              "stale": encode(stale), "applied": encode(applied), "limit": limit, "offset": offset}
    candidates = """
        WITH candidates AS (
            SELECT m.scope, m.updated FROM json_each(:gaps) gap CROSS JOIN memory m
            WHERE m.scope GLOB 'setup:draft:*' AND json_extract(m.value,'$.discarded') IS NULL
              AND json_extract(m.value,'$.before') IS NULL
              AND json_extract(m.value,'$.key') > json_extract(gap.value,'$[0]')
              AND json_extract(m.value,'$.key') < json_extract(gap.value,'$[1]')
            UNION ALL
            SELECT m.scope, m.updated FROM json_each(:heads) h CROSS JOIN memory m
            WHERE m.scope GLOB 'setup:draft:*' AND json_extract(m.value,'$.discarded') IS NULL
              AND json_extract(m.value,'$.before')=h.value AND json_extract(m.value,'$.key')=h.key
              AND m.scope NOT IN (SELECT value FROM json_each(:applied))
            UNION ALL
            SELECT m.scope, m.updated FROM json_each(:stale) h JOIN memory m ON m.scope=h.value
        ) """
    count = db.execute(candidates + "SELECT count(*) FROM candidates", params).fetchone()[0]
    if limit is None:
        return count
    page = db.execute(candidates + """SELECT scope, updated FROM candidates
                      ORDER BY updated DESC, scope LIMIT :limit OFFSET :offset""", params)
    rows = []
    for scope, created in page:
        draft = reader.recall(scope)
        state = "NEEDS_RECREATION" if (scope in stale or "subject_hash" in draft and
                not subject_matches(effective, draft["key"], draft)) else "NEEDS_APPROVAL"
        rows.append({"id": scope.removeprefix("setup:draft:"), "key": draft["key"], "status": state, "created": created})
    return {"total": count, "rows": rows}


def matching_proposals(store, effective, status=None):
    """Setup proposals, newest first, checked against the active IDs and configuration."""
    if status is not None and status not in PROPOSAL_STATES:
        raise AgentError("invalid_arguments", msg("config_proposal_status"))
    heads = store.recall("settings:proposal_heads") or {}
    current = proposal_heads(store, heads)
    for scope, draft, created in store.recall_all("setup:draft:"):
        identifier = scope.removeprefix("setup:draft:")
        state = reviewed_status(store, identifier, draft, current, effective, heads)
        if status in (None, state):
            yield {"id": identifier, "status": state, "created": created, **draft}


def list_proposals(store, effective, status=None, limit=100, offset=0):
    return list(matching_proposals(store, effective, status))[offset:offset + limit]


def table_paths(data, path=()):
    for key, value in data.items():
        if isinstance(value, dict):
            child = (*path, key)
            yield child
            yield from table_paths(value, child)


def endpoint_subjects(keys):
    subjects = set()
    for key in keys:
        path = key_parts(key)
        if path[:2] == ("intelligence", "backends") and path[-1] in {
                "provider", "preset", "url", "url_env", "model", "model_env", "key_file", "key_env"}:
            subjects.add(f"model:{path[2]}")
        elif path[0] in CREDENTIALS and (path[-1] in {"url", "url_env", "type"} or (spec := lookup(path)) and spec.credential):
            subjects.add(f"{path[0]}:{path[1] if path[0] == 'qbittorrent' else 'default'}")
    return subjects


def resolved_endpoint(data, subject):
    kind, name = subject.split(":", 1)
    section = integration_settings(data, kind, name)
    if kind == "model":
        return model_endpoint(section)
    default = "https://api.themoviedb.org/3" if kind == "tmdb" else None
    return endpoint(section, default)


def plex_connection_stamp(data):
    try:
        fingerprint = hashlib.sha256(secret(data.get("plex", {}), "token").encode()).hexdigest()
    except AgentError:
        fingerprint = None
    connection = [effective_endpoint(data, "plex:default"), fingerprint]
    server_type = data.get("plex", {}).get("type", "plex")
    if server_type != "plex":
        connection.append(server_type)
    return hashlib.sha256(encode(connection).encode()).hexdigest()


def effective_endpoint(data, subject):
    if subject.startswith("model:") and not integration_settings(data, *subject.split(":", 1)):
        return None
    try:
        return list(endpoint_key(resolved_endpoint(data, subject)))
    except (AgentError, ValueError):
        return None


def endpoint_origin(key):
    if key is None:
        return None
    scheme, host, port, _ = key
    if ":" in host:
        host = f"[{host}]"
    suffix = "" if port == (443 if scheme == "https" else 80) else f":{port}"
    return f"{scheme}://{host}{suffix}"


def endpoint_record(key, url_env=None):
    return {"display": url_env or endpoint_origin(key),
            "fingerprint": hashlib.sha256(encode(key).encode()).hexdigest()}


def recorded_endpoint(data, subject):
    section = integration_settings(data, *subject.split(":", 1))
    return endpoint_record(effective_endpoint(data, subject), section.get("url_env"))


def endpoints_match(current, restored, guards):
    for subject, sides in guards.items():
        for side, data in (("after", current), ("before", restored)):
            stored = sides[side]
            key = effective_endpoint(data, subject)
            # Older history and proposal undo records contain the normalized URL tuple.
            if isinstance(stored, dict):
                if stored["fingerprint"] != endpoint_record(key)["fingerprint"]:
                    return False
            elif stored != key:
                return False
    return True


def section_fingerprints(data):
    subjects = {f"{kind}:default" for kind in CREDENTIALS if kind not in {"model", "qbittorrent"} and kind in data}
    subjects.update("qbittorrent:" + name for name in data.get("qbittorrent", {}))
    subjects.update("model:" + name for name in data.get("intelligence", {}).get("backends", {}))
    return {subject: subject_hash(data, subject, resolve_endpoint=False) for subject in subjects}


def subject_hash(data, subject, *, resolve_endpoint=True):
    kind, name = subject.split(":", 1)
    if kind == "storage":
        normalized = explicit_layout(data)
        section = {k: normalized[k] for k in ("sources", "library") if k in normalized}
    elif kind == "qbittorrent":
        section = data.get(kind, {}).get(name)
    elif kind == "plex" and kind in data:
        section = {k: v for k, v in data[kind].items() if k != "sections"}
    elif kind == "libraries":
        section = {**library_layout(data), "path": data.get("library", {}).get("path", "")}
        if "pathspace" in data:
            space = data["pathspace"]
            root = space["roots"]["library"]
            section["pathspace"] = [space["storages"][root["storage"]]["local"], root.get("path", ".")]
    elif kind == "model":
        section = data.get("intelligence", {}).get("backends", {}).get(name)
    else:
        section = data.get("path_evidence" if kind == "mounts" else kind)
    endpoint = encode(effective_endpoint(data, subject)) if resolve_endpoint and kind in CREDENTIALS and section is not None else ""
    return section_hash(section, endpoint)


def section_hash(section, endpoint=""):
    raw = tomlkit.dumps({} if section is None else {"subject": section}, sort_keys=True)
    return hashlib.sha256((raw + endpoint).encode()).hexdigest()


def subject_matches(data, subject, expected, *, resolve_endpoint=True):
    return subject_hash(data, subject, resolve_endpoint=resolve_endpoint) == expected["subject_hash"]


def undo_patch(before, after, subject, *, resolve_endpoint=True):
    old, new = flattened(before), flattened(after)
    keys = differences(old, new)
    return {"subject_hash": subject_hash(after, subject, resolve_endpoint=resolve_endpoint),
            "bindings": reference_bindings(old, keys),
            "endpoints": {s: {"before": recorded_endpoint(before, s), "after": recorded_endpoint(after, s)}
                          for s in endpoint_subjects(keys)},
            "values": {k: old.get(k) for k in keys},
            "tables": sorted(set(table_paths(after)) - set(table_paths(before)), key=len, reverse=True)}


def restore(target, undo):
    for key, value in undo["values"].items():
        assign(target, key, value)
    for path in undo["tables"]:
        table = target
        for part in path[:-1]:
            table = table.get(part, {})
        if table.get(path[-1]) == {}:
            del table[path[-1]]


def rollback_matches(effective, draft, undo):
    subject = draft["key"]
    fingerprinted = "subject_hash" in draft
    kind, name = subject.split(":", 1)
    if not subject_matches(effective, subject, undo, resolve_endpoint=fingerprinted):
        # Older layout undo records covered the layout alone. Only approval can create folders.
        return kind == "libraries" and undo["subject_hash"] == section_hash(library_layout(effective))
    if fingerprinted and kind in CREDENTIALS:
        # The applied section can point at a literal URL while the section that
        # rollback would restore obtains its endpoint from the environment.
        restored = deepcopy(effective)
        restore(restored, undo)
        if "endpoints" in undo and not endpoints_match(effective, restored, undo["endpoints"]):
            return False
        if "url_env" in integration_settings(restored, kind, name):
            return subject_matches(restored, subject, draft)
    return True


def rollback_head(draft, current, heads):
    subject = draft["key"]
    head = heads.get(subject)
    return (not draft.get("discarded") and current.get(subject) == draft["after"] and
            (head == draft["id"] or head == "legacy" and "subject_hash" not in draft))


def restore_proposal(store, draft, config, effective, target):
    identifier, subject = draft["id"], draft["key"]
    replacement, expected = draft["before"], draft["after"]
    undo = store.recall("settings:undo:" + identifier)
    if undo is None:
        backup = config.candidate(config.read_backup(store.recall(MIGRATED)))
        old = backup.effective_data({subject: replacement} if replacement else {})
        undo = undo_patch(old, backup.effective_data({subject: expected}), subject, resolve_endpoint=False)
        # The migration backup postdates approval and cannot establish the original owners.
        undo["bindings"] = {}
    if not rollback_matches(target, draft, undo):
        raise AgentError("configuration_changed", msg("config_changed_subject"))
    restore(target, undo)
    kind, name = subject.split(":", 1)
    if kind in CREDENTIALS:
        restored = {"kind": kind, "name": name, "settings": integration_settings(target, kind, name)}
        check_reference_ownership(effective, restored, bindings=undo.get("bindings", {}))


def can_rollback(service, draft, effective, current, heads):
    if not rollback_head(draft, current, heads):
        return False
    try:
        service.settings_file.check_writable()
        restored = deepcopy(effective)
        restore_proposal(service.store, draft, service.config, effective, restored)
        paths = differences(flattened(effective), flattened(restored))
        service.settings_file.authorize(paths, proposal=True, applying=True)
    except AgentError as exc:
        # An eligible action can open the transport's password confirmation dialog.
        return exc.code == "confirmation_required"
    except (OSError, ValueError, KeyError):
        return False
    return True


def change(service, identifier, rollback=False):
    store, writer = service.store, service.settings_file
    with store.lock("setup"), store.lock("worker"), store.lock("execution"):
        writer.check_writable()
        draft = get_proposal(store, identifier)
        if draft.get("discarded"):
            raise AgentError("invalid_state", msg("config_discarded"))
        current = proposal_heads(store)
        subject = draft["key"]
        expected, replacement = ((draft["after"], draft["before"]) if rollback else (draft["before"], draft["after"]))
        if current.get(subject) != expected:
            raise AgentError("configuration_changed", msg("config_proposal_changed"))
        heads = store.recall("settings:proposal_heads") or {}
        if rollback:
            # Migrated v0.2 records carry only a value. Newer chains identify the approved draft.
            if not rollback_head(draft, current, heads):
                raise AgentError("configuration_changed", msg("config_proposal_expired"))
            prior_head = store.recall("settings:prior:" + identifier)
            if prior_head:
                heads[subject] = prior_head
            elif replacement:
                heads[subject] = [identifier, "before"]
            else:
                heads.pop(subject, None)
        else:
            if heads.get(subject) == identifier:
                raise AgentError("invalid_state", msg("config_proposal_applied"))
            heads[subject] = identifier
        if replacement is None:
            current.pop(subject, None)
        else:
            current[subject] = replacement
        extra = {"settings:proposal_heads": heads}
        if not rollback:
            extra["settings:prior:" + identifier] = (store.recall("settings:proposal_heads") or {}).get(subject)
        expired = []
        for scope, marker, _ in store.recall_all("setup:staged:"):
            owner = store.recall(f"setup:draft:{marker['proposal']}")
            if owner is None or (owner["key"] == subject and
                                 (owner["before"] != expected or proposal_status(marker["proposal"], owner, current, heads) != "NEEDS_APPROVAL")):
                expired.append(scope)

        def prepare(target, parsed):
            if rollback:
                restore_proposal(store, draft, parsed, parsed.base, target)
            else:
                if "subject_hash" in draft and not subject_matches(parsed.base, subject, draft):
                    raise AgentError("configuration_changed", msg("config_proposal_changed"))
                applied = proposed_change(draft)
                target.update(parsed.effective_data({subject: applied}))
                before = explicit_layout(parsed.base) if applied["kind"] == "libraries" else parsed.base
                if applied["kind"] == "libraries" and "destinations" not in before:
                    target.pop("destinations", None)
                extra["settings:undo:" + identifier] = undo_patch(before, target, subject, resolve_endpoint="subject_hash" in draft)
            paths[:] = differences(flattened(parsed.base), flattened(target))
            writer.authorize(paths, proposal=True, applying=True)
            if not paths:
                after = draft["after"]
                paths.extend(proposal_paths(after["kind"], after["name"], after["settings"]))
            kind, name = draft["after"]["kind"], draft["after"]["name"]
            if not rollback:
                # Only the proposal allocator creates new file references. Environment references
                # and inherited files must still belong to the live section.
                owned = draft.get("allocated")
                if owned is None:
                    # Earlier drafts recorded only the generated names and inherited files.
                    owned = {key: ref for key, ref in replacement["settings"].items()
                             if key.endswith("_file") and ref not in draft.get("inherited", ())
                             and allocated_to(kind, name, key, ref)}
                check_reference_ownership(parsed.base, replacement, owned=owned)

            def check(candidate):
                if kind in {"libraries", "storage"} and not rollback:
                    # Recheck after confirmation, without silently clearing a reviewed Plex selection.
                    reviewed = {**candidate.data, "library": dict(candidate.data["library"])}
                    service.recheck_library_sections(parsed, reviewed)
                    if reviewed["library"]["libraries"] != candidate.data["library"]["libraries"]:
                        raise SettingError("invalid_arguments", "library.libraries", LIBRARY_MESSAGES["sectionChanged"])
                if kind == "libraries":
                    choices = apply_plex_choices({"library.libraries": candidate.layout["libraries"]},
                                                 parsed.layout["libraries"], {})
                    service.check_library_choices(candidate, choices, draft.get("plex_endpoint"), extra, restoring=rollback)
                    if not rollback:
                        service.check_library_storage(candidate, extra, staged, previous=parsed.layout["libraries"])
                    return "policy_validated"
                if kind == "storage":
                    return service.check_library_storage(candidate, extra, sources=True)
                if kind in CREDENTIALS:
                    return service.verify_proposed_connection(candidate, kind, name, extra, rollback)
                if replacement is None:
                    return None
                if kind == "automation":
                    return service.verify_automation(candidate)
                return verify(candidate, replacement, service.integrations)

            return check

        paths = []
        staged = ExitStack()
        _, checked = writer.write_locked(prepare, "proposal", proposal=identifier, extra=extra, forget=expired,
                                         stage=lambda _: staged,
                                         setting_paths=paths,
                                         action="rollback_setup" if rollback else "approve_setup")
        return {"id": identifier, "status": "ROLLED_BACK" if rollback else "APPLIED",
                "verification": checked or "rolled_back"}
