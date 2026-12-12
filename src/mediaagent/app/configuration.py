"""Setup status, reviewable setup proposals and integration settings.

Relies on Service attributes: config, store, integrations and settings_file.
Provides settings(), bounds(), tmdb() and qbit() to the other services.
"""

import hashlib
import json
import os
from dataclasses import asdict
from ..intelligence import CONNECTION_MESSAGES, keyless_model, model_endpoint, usage_provider
from ..integrations.http import HTTP, secret
from ..integrations.scrapers.tmm import local_tmm_ready, tmm_language
from ..capabilities import OFFSET, PAGE_100, SETUP_KINDS, SETUP_SETTINGS, capability
from ..errors import SettingError
from ..config import AgentError
from ..config.settings import default_hosts, listener, require_bearer_token
from ..config.web_hosts import lan_host, parse_authority
from ..config.catalog import LIBRARY_MESSAGES, backend_selection, model_provider, display, key_parts, lookup
from ..config.document import Document
from ..config.file_service import (ALLOCATION, CALL_AUDIENCE, CLEANUP, INVALID, PRIVATE_PENDING, SNAPSHOT,
                                   allocation_record, flattened, record, require_confirmation)
from .chat import resolve_chat_backend
from .settings import credential_status, hardlink_storage_error, verification_stamp, verified_key, tmm_path_stamp, tmm_source_mapping, TMM_VIEW_MESSAGE
from ..config.proposals import (CREDENTIALS, integration_path, PUBLIC_OPTIONS, PROPOSAL_STATES, can_rollback, downloader_uses_login, change, file_references, get_proposal, list_proposals,
                                matching_proposals, reviewed_status, proposal_comparison, propose, propose_rotation, live_data, proposal_heads)
from ..store.store import AUDIT_INTERFACE
from . import secrets


def integration_instances(config, kind):
    if kind == "model":
        backends = config.data.get("intelligence", {}).get("backends")
        return backends if isinstance(backends, dict) else {}
    settings = config.data.get(kind, {})
    if kind == "tmdb" and not (settings.get("token_file") or settings.get("token_env")):
        return {}
    return settings if kind == "qbittorrent" else ({"default": settings} if settings else {})


def guide_versions(config, services=None):
    if services is None:
        services = [(kind, name, verification_stamp(config, kind, name))
                    for kind in CREDENTIALS if kind != "model" for name in integration_instances(config, kind)]
    inputs = {"serviceVersion": sorted(services), "automationVersion": [asdict(config.automation), config.permissions]}
    return {key: hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest() for key, value in inputs.items()}


def credential_fields(proposal):
    change = proposal["after"]
    return [(field, reference) for field in CREDENTIALS.get(change["kind"], ())
            if (reference := change["settings"].get(field + "_file"))]


def with_credentials(proposal, in_use):
    return {**proposal, "credentials": [
        {"field": field, "reference": reference, "provided": secrets.private_value_provided(reference),
         "in_use": reference in in_use}
        for field, reference in credential_fields(proposal)
        if reference in in_use or reference not in proposal.get("inherited", ())]}


class ConfigurationService:
    """Configuration, credentials, and adapter construction."""

    def reload_setup(self, *, read_only=False):
        self.settings_file.refresh(read_only=read_only)

    def tmm_path_confirmed(self):
        mark = self.store.recall("settings:tmm-path") or {}
        return bool(mark.get("nfo_verified")
                    and mark.get("stamp") == tmm_path_stamp(self.config))

    def tmm_scraper(self, settings):
        return self.integrations.scraper({**settings, "folder_scope": self.tmm_path_confirmed()}, self.config.path_space)

    def tmm_scrape_test_stamp(self):
        path_stamp = tmm_path_stamp(self.config)
        mark = self.store.recall("settings:tmm-path") or {}
        sources = mark.get("source") if mark.get("stamp") == path_stamp else None
        return hashlib.sha256(json.dumps([path_stamp, sources, self.tmm_path_confirmed()], sort_keys=True).encode()).hexdigest()

    @capability('read', audiences=('mcp', 'chat'))
    def setup_status(self, guide: bool = False, scrape_test: bool = False):
        if guide and CALL_AUDIENCE.get() not in {"operator", "web"}:
            raise AgentError("permission_denied", "Administrator access required")
        _, chat_error = resolve_chat_backend(self.config.data.get("intelligence", {}))
        ai_configured = chat_error is None or any(self.router.available(task) for task in ("recognition", "complex_collection"))
        result = {"revision": self.config.fingerprint[2], "file": self.settings_file.state(), **self.settings_file.private_status(),
                  "ai_configured": ai_configured, "chat_backend": backend_selection(self.config.data.get("intelligence", {}), "chat"),
                  "storage_configured": bool(self.config.roots and self.config.library), "integrations": [],
                  "download_sync_wait": self.download_sync_wait(),
                  "automation": asdict(self.config.automation), "libraries": self.config.layout, "destinations": list(self.config.destinations),
                  "permissions": self.config.permissions,
                  "metadata_language": {"library": self.config.language,
                                        "tmm_scraper_language": tmm_language(self.config.language)},
                  "recognition_verify": self.config.verify_rules}
        updated = (self.store.recall(SNAPSHOT) or {}).get("credential_updates", {})
        for kind, fields in CREDENTIALS.items():
            for name, settings in integration_instances(self.config, kind).items():
                credentials = {}
                prefix = integration_path(kind, name)
                anonymous = kind == "resource_source" and not (settings.get("token_file") or settings.get("token_env"))
                anonymous |= kind == "qbittorrent" and not downloader_uses_login(settings)
                local_scraper = kind == "tmm" and settings.get("executable") and not (settings.get("url") or settings.get("url_env"))
                for field in fields:
                    if anonymous or local_scraper or kind == "model" and field == "key" and keyless_model(settings):
                        credentials[field] = {"status": "not_required", "updated": None}
                        continue
                    key = field + ("_file" if settings.get(field + "_file") else "_env")
                    credentials[field] = credential_status(key, settings.get(key), updated.get(display((*prefix, key))))
                public = {key: settings[key] for key in ("visible_root", "mappings", "category") if key in settings}
                if "url_env" in settings:
                    public["url_env"] = settings["url_env"]
                elif "url" in settings:
                    try:
                        public["url"] = HTTP(settings["url"]).url
                    except AgentError:
                        pass
                readiness = {}
                if kind == "plex" and (mark := self.provisional_plex_path()):
                    readiness["provisional"] = {k: mark[k] for k in ("library", "visible_root", "detected", "note", "endpoint") if k in mark}
                    readiness["provisional"]["revision"] = self.config.fingerprint[2]
                    if "detected" in mark:
                        readiness["provisional"]["warning"] = LIBRARY_MESSAGES["acceptedPlexMismatch"].format(path=mark["detected"])
                if kind == "tmm":
                    if self.config.library:
                        readiness["library_path"] = str(self.config.library)
                    if self.config.path_space.has_view("tmm"):
                        readiness["path_managed"] = TMM_VIEW_MESSAGE
                    readiness["path_confirmed"] = self.tmm_path_confirmed()
                    mark = self.store.recall("settings:tmm-path") or {}
                    if mark.get("stamp") == tmm_path_stamp(self.config):
                        readiness["cleanup_paths"] = [path for path in mark.get("cleanup_paths", []) if os.path.lexists(path)]
                        source = mark.get("source")
                        if isinstance(source, str):
                            mapping = tmm_source_mapping(self.config, source)
                            readiness["data_sources"] = {mapping["type"]: source}
                        else:
                            readiness["data_sources"] = source
                        readiness["data_source"] = next((path for path in (readiness["data_sources"] or {}).values()
                                                         if path), None)
                if scrape_test and kind == "tmm":
                    readiness["test_scrape_stamp"] = self.tmm_scrape_test_stamp()
                    if local_scraper:
                        readiness["test_scrape"] = "unsupported"
                    else:
                        try:
                            ready = next(self._organized_videos(), None) is not None
                            readiness["test_scrape"] = "ready" if ready else "no_items"
                        except (AgentError, OSError):
                            readiness["test_scrape"] = "storage_unavailable"
                model_form = kind == "model" and CALL_AUDIENCE.get() in {"web", "operator"}
                if model_form:
                    public["provider"] = settings.get("preset") or model_provider(settings)
                    if settings.get("key_file"):
                        public["key_source"] = "file"
                    elif settings.get("key_env"):
                        public["key_source"] = "env"
                        public["key_env"] = settings["key_env"]
                    try:
                        url = HTTP(model_endpoint(settings)).url
                    except (AgentError, ValueError):
                        url = ""
                    if "url_env" in settings:
                        public["url_env_set"] = bool(os.environ.get(settings["url_env"]))
                    else:
                        public["url"] = url
                    try:
                        public["model"] = secret(settings, "model") if "model_env" in settings else settings.get("model", "")
                    except AgentError:
                        public["model"] = ""
                    if url and public["model"]:
                        provider = usage_provider(model_provider(settings), url)
                        public["price_key"] = provider + "/" + public["model"]
                        if name == result["chat_backend"]["name"]:
                            readiness["price_available"] = self.model_has_prices(provider, public["model"])
                if guide or model_form:
                    stamp = verification_stamp(self.config, kind, name)
                    last_test = self.store.recall(verified_key(kind, name))
                    if model_form and isinstance(last_test, dict) and last_test.get("stamp") == stamp:
                        readiness["test_error"] = CONNECTION_MESSAGES.get(last_test.get("code"))
                    readiness.update({"verification_stamp": stamp, "verified": (local_tmm_ready(settings) if local_scraper
                                else last_test == stamp)})
                result["integrations"].append({"kind": kind, "name": name, "credentials": credentials,
                                               "credentials_ready": {k: v["status"] != "missing" for k, v in credentials.items()},
                                               "settings": public, **readiness})
        if guide:
            result["chat_ready"] = any(item["kind"] == "model" and item["name"] == result["chat_backend"]["name"]
                                       and item["verified"] and item["credentials_ready"]["key"]
                                       for item in result["integrations"])
            services = [(item["kind"], item["name"], item["verification_stamp"])
                        for item in result["integrations"] if item["kind"] != "model"]
            result["guide_versions"] = guide_versions(self.config, services)
            result["storage_ready"] = False
            if self.config.library:
                try:
                    self.files.verify_library()
                    result["storage_ready"] = bool(self.config.mount_markers.get("library") or
                        self.store.recall(verified_key("storage", "library")) == str(self.config.library))
                except SettingError as exc:
                    result["library_error"] = str(exc).removeprefix(exc.location + ": ")
            result["download_roots_ready"] = False
            if self.config.roots:
                try:
                    self.files.verify_sources()
                    result["download_roots_ready"] = True
                except AgentError:
                    pass
                if problem := hardlink_storage_error(self.config):
                    result["storage_error"] = problem
        return result

    @capability('propose', audiences=('mcp', 'chat'), kind=SETUP_KINDS, settings=SETUP_SETTINGS)
    def propose_service(self, kind: str, name: str, settings: dict):
        with self.store.lock("setup"):
            return propose(self.store, self.config, kind, name, settings, self.guard_proposal)

    @capability('propose', audiences=('mcp', 'chat'), kind={"enum": list(PUBLIC_OPTIONS)},
                description="Propose fresh credential references for an existing integration. "
                            "The operator enters all new values privately and approves after verification.")
    def propose_credential_rotation(self, kind: str, name: str):
        with self.store.lock("setup"):
            return propose_rotation(self.store, self.config, kind, name, self.guard_proposal)

    @capability('read', audiences=('mcp', 'chat', 'goal'))
    def get_setup_proposal(self, proposal_id: str):
        effective = self.proposal_snapshot()
        draft = get_proposal(self.store, proposal_id)
        heads = self.store.recall("settings:proposal_heads") or {}
        active = proposal_heads(self.store, heads)
        state = reviewed_status(self.store, proposal_id, draft, active, effective, heads)
        comparison = self.store.recall("setup:comparison:" + proposal_id)
        if comparison is None:
            # Older proposals have no saved diff. Reconstruct applied keys from the undo record when available.
            undo = self.store.recall("settings:undo:" + proposal_id)
            if undo and state == "APPLIED":
                values = flattened(effective)
                comparison = [{"key": key, "before": previous, "after": values.get(key)}
                              for key, previous in undo["values"].items()]
            else:
                comparison = proposal_comparison(effective, draft)
        for row in comparison:
            key = key_parts(row["key"])
            if (spec := lookup(key)) and spec.credential:
                row["credential"] = True
                for side in ("before", "after"):
                    row[side] = credential_status(key[-1], row[side], None)["status"]
        return with_credentials({**draft, "status": state, "comparison": comparison,
                                 "can_rollback": can_rollback(self, draft, effective, active, heads),
                                 "active": heads.get(draft["key"]) == proposal_id}, set(file_references(effective)))

    @capability('read', audiences=('mcp',), status={"enum": list(PROPOSAL_STATES)}, limit=PAGE_100, offset=OFFSET,
                description="List setup proposals, newest first, with their review status, including configuration drift")
    def list_setup_proposals(self, status: str | None = None, limit: int = 100, offset: int = 0):
        """List setup proposals, newest first, with their review status, including configuration drift."""
        self.bounds(limit, offset, 100)
        effective = self.proposal_snapshot()
        in_use = set(file_references(effective))
        heads = self.store.recall("settings:proposal_heads") or {}
        current = proposal_heads(self.store, heads)
        return [with_credentials({**item, "can_rollback": can_rollback(self, item, effective, current, heads)}, in_use)
                for item in list_proposals(self.store, effective, status, limit, offset)]

    def guard_proposal(self, keys):
        self.settings_file.authorize(keys, proposal=True)

    def proposal_snapshot(self):
        # Inspect the file even when an editor preserved its size and timestamps.
        try:
            with self.store.lock("setup", timeout=0):
                return live_data(self.store, self.config)
        except INVALID:
            return self.config.data

    def recover_before_private_write(self):
        self.settings_file.require_current_mount()
        journal = self.store.recall(PRIVATE_PENDING)
        if journal:
            if not self.settings_file.matches_volume(journal):
                raise AgentError("configuration", "Recover credentials on the original private volume")
            self.settings_file.recover_locked(Document.read(self.settings_file.path))

    def replace_private_credential(self, reference, value):
        """Terminal-only replacement, including files referenced by the live setup."""
        with self.store.lock("setup"):
            self.recover_before_private_write()
            secrets.write_private_value(reference, value)
            self.store.remember_many([], forget=[f"setup:staged:{reference}"])
            secrets.retry_private_cleanup(self.store, self.settings_file.path)

    def provide_credential(self, reference, value):
        # Serialize the eligibility check and write with setup approval and rollback.
        with self.store.lock("setup"):
            self.recover_before_private_write()
            confirmed = require_confirmation()
            try:
                effective = live_data(self.store, self.config)
            except INVALID:
                raise AgentError("configuration", "Fix the configuration file before providing credentials") from None
            if reference in file_references(effective):
                raise AgentError("invalid_state", "Credential is in use. Propose a credential change instead.")
            pending = matching_proposals(self.store, effective, "NEEDS_APPROVAL")
            owners = [proposal["id"] for proposal in pending if reference not in proposal.get("inherited", ())
                      and any(ref == reference for _, ref in credential_fields(proposal))]
            scope = f"setup:staged:{reference}"
            identity = (secrets.private_file_identity(reference)
                        if isinstance(reference, str) and secrets.PRIVATE_REFERENCE.fullmatch(reference) else None)
            if identity is not None:
                marker = self.store.recall(scope) or {}
                if marker.get("proposal") not in owners or marker.get("file") != identity:
                    raise AgentError("invalid_state", "Credential file already exists. Propose a credential change.")
                owner = marker["proposal"]
            elif owners:
                owner = owners[0]
            else:
                raise AgentError("not_found", "Unknown pending credential")
            if CALL_AUDIENCE.get() != "operator":
                draft = get_proposal(self.store, owner)
                after = draft["after"]
                prefix = (after["kind"], after["name"]) if after["kind"] == "qbittorrent" else (after["kind"],)
                self.guard_proposal([display((*prefix, field + "_file")) for field, ref in credential_fields(draft)
                                     if ref == reference])
            entry = secrets.private_entry(reference, identity, owner)
            context = AUDIT_INTERFACE.set("web" if CALL_AUDIENCE.get() == "web" else "cli")
            try:
                with secrets.private_write(self.store, self.settings_file.path, [entry], [value]) as (journal, written):
                    with self.store.connect() as db:
                        db.execute("BEGIN IMMEDIATE")
                        record(db, scope, {"proposal": owner, "file": written[0]})
                        self.store._audit(db, reference, "credential_provided", confirmation_used=confirmed)
                        record(db, ALLOCATION + journal["id"], allocation_record(journal, "committed"))
                        if identity is not None:
                            saved = journal["files"][0]
                            record(db, CLEANUP + saved["id"], {**saved, "volume": journal["volume"], "path": journal["path"]})
                        db.execute("DELETE FROM memory WHERE scope=?", (PRIVATE_PENDING,))
                        if confirmed:
                            require_confirmation(db)
            finally:
                AUDIT_INTERFACE.reset(context)
            secrets.retry_private_cleanup(self.store, self.settings_file.path)
        return {"reference": reference, "provided": True}

    @capability("mutate")
    def discard_setup(self, proposal_id: str):
        with self.store.lock("setup"):
            draft = get_proposal(self.store, proposal_id)
            heads = self.store.recall("settings:proposal_heads") or {}
            current = proposal_heads(self.store, heads)
            state = reviewed_status(self.store, proposal_id, draft, current, live_data(self.store, self.config), heads)
            if heads.get(draft["key"]) == proposal_id or state not in {"NEEDS_APPROVAL", "NEEDS_RECREATION"}:
                raise AgentError("invalid_state", "Only waiting setup proposals can be discarded")
            with self.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                markers = db.execute("""DELETE FROM memory WHERE scope GLOB 'setup:staged:*'
                                        AND json_extract(value, '$.proposal')=? RETURNING scope""", (proposal_id,))
                abandoned = [row[0].removeprefix("setup:staged:") for row in markers]
                if abandoned:
                    record(db, ALLOCATION + "discard:" + proposal_id,
                           {"status": "abandoned", "path": str(self.settings_file.path), "references": abandoned})
                db.execute("UPDATE memory SET value=json_set(value, '$.discarded', json('true')) WHERE scope=?",
                           ("setup:draft:" + proposal_id,))
                self.store._audit(db, proposal_id, "discard_setup")
            return {"id": proposal_id, "status": "DISCARDED"}

    @capability('mutate', confirmation="by_setting_tier")
    def approve_setup(self, proposal_id: str):
        return change(self, proposal_id)

    @capability('mutate', confirmation="by_setting_tier")
    def rollback_setup(self, proposal_id: str):
        return change(self, proposal_id, rollback=True)

    @staticmethod
    def bounds(limit, offset=0, maximum=1000):
        if type(limit) is not int or type(offset) is not int or not 1 <= limit <= maximum or offset < 0:
            raise AgentError("invalid_arguments", f"Expected 1 <= limit <= {maximum} and nonnegative offset")

    def settings(self, key):
        value = self.config.data.get(key)
        if not value:
            raise AgentError("configuration", f"Configure {key} to use this capability")
        return value

    def tmdb(self, required=True):
        settings = integration_instances(self.config, "tmdb").get("default")
        if settings:
            return self.integrations.metadata(settings, self.config.language)
        if required:
            raise AgentError("configuration", "Configure tmdb to use this capability")
        return None

    def qbit(self, name):
        settings = self.config.data.get("qbittorrent", {}).get(name)
        if not settings:
            raise AgentError("not_found", "Unknown qBittorrent instance")
        return self.integrations.downloader(name, settings, self.config.roots, self.config.path_space)
