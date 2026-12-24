"""Setup status, reviewable setup proposals and integration settings.

Relies on Service attributes: config, store, integrations and settings_file.
Provides settings(), bounds(), tmdb() and qbit() to the other services.
"""

import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path
from ..i18n import msg, CatalogSection
from ..intelligence import CONNECTION_MESSAGES, keyless_model, model_endpoint, usage_provider
from ..integrations.http import HTTP, secret
from ..integrations.downloaders import download_features
from ..integrations.scrapers.tmm import local_tmm_ready, tmm_language
from ..capabilities import OFFSET, PAGE_100, SETUP_KINDS, SETUP_SETTINGS, capability
from ..errors import SettingError
from ..config import AgentError
from ..config.settings import default_hosts, listener, require_bearer_token, validate_public
from ..config.web_hosts import lan_host, parse_authority
from ..config.catalog import (LIBRARY_MESSAGES, MODEL_DEFAULTS, SETTINGS_CATALOG, SETTINGS_PAGES, SETTINGS_SECTIONS,
                              backend_selection, model_provider, display, key_parts, lookup, setting_label, setting_page)
from ..config.document import Document
from ..config.file_service import (ALLOCATION, CALL_AUDIENCE, CLEANUP, INVALID, PRIVATE_PENDING, SNAPSHOT,
                                   allocation_record, flattened, hardlink_storage_error, record, require_confirmation)
from .chat import resolve_chat_backend
from .chat_context import CHAT_TURN
from .explanations import web_change_note
from .settings import (credential_status, display_change, download_sources, named_change, verification_stamp, verified_key,
                       tmm_path_stamp, tmm_source_mapping)
from ..config.proposals import (CREDENTIALS, integration_path, integration_settings, PUBLIC_OPTIONS, PROPOSAL_STATES,
                                can_rollback, downloader_uses_login, provider_credentials, change, file_references, get_proposal, list_proposals,
                                matching_proposals, reviewed_status, proposal_comparison, propose, propose_rotation, live_data, proposal_heads, resolved_endpoint)
from ..store.store import AUDIT_INTERFACE
from . import secrets


def project(row, *keys):
    return {key: row[key] for key in keys if key in row}


def service_details(kind, settings):
    if kind == "qbittorrent":
        return {"type": settings.get("type", kind), "features": download_features(settings)}
    if kind == "plex":
        return {"type": settings.get("type", kind)}
    return {}


def integration_instances(config, kind):
    if kind == "model":
        backends = config.data.get("intelligence", {}).get("backends")
        return backends if isinstance(backends, dict) else {}
    settings = config.data.get(kind, {})
    if kind == "tmdb" and not (settings.get("token_file") or settings.get("token_env")):
        return {}
    return settings if kind == "qbittorrent" else ({"default": settings} if settings else {})


def guide_download_status(config):
    if config.mode == "consult":
        return "consult"
    clients = integration_instances(config, "qbittorrent")
    if not clients:
        return "no_client"
    if not config.roots or not any(config.download_path_mode(name) for name in clients):
        return "no_mapping"
    return "auto" if config.automation.sync_downloads else "manual"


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


REVIEW = CatalogSection("proposalReview")


def proposal_review(draft, comparison, effective):
    """Use the history presentation alongside the typed, credential-safe comparison."""
    kind, name = draft["after"]["kind"], draft["after"]["name"]
    settings = draft["after"]["settings"]
    comparison = [named_change(row, proposal=True) for row in comparison]
    keys = [row["key"] for row in comparison]
    view = [display_change(row) for row in comparison]
    for row, entry in zip(comparison, view):
        if row.get("credential") and row["before"] == row["after"] == "set":
            entry["after"] = REVIEW["replace"]
    address = None
    if kind in PUBLIC_OPTIONS:
        service = SETTINGS_CATALOG["serviceNames"][kind]
        if kind == "qbittorrent":
            service += f"（{name}）"
        address = settings.get("url_env") or settings.get("url")
        if not address and kind == "tmdb":
            address = resolved_endpoint({}, draft["key"])
        rotation = all(row.get("credential") for row in comparison) and any(row["before"] != "missing" for row in comparison)
        effect = REVIEW["rotation" if rotation else "connection"].format(service=service)
    else:
        effect = REVIEW["effects"].get(kind)
    test = REVIEW["tests"][kind]
    if kind == "storage" and settings["sources"] and effective.get("library", {}).get("link_mode") == "hardlink":
        test += REVIEW["hardlink"]
    return {"comparison": comparison, "review": {"keys": keys, "comparison": view}, "address": address,
            "effect": effect if keys else REVIEW["unchanged"], "test": test}


def can_discard(state, active):
    return not active and state in {"NEEDS_APPROVAL", "NEEDS_RECREATION"}


class ConfigurationService:
    """Configuration, credentials, and adapter construction."""

    def reload_setup(self, *, read_only=False):
        self.settings_file.refresh(read_only=read_only)

    @staticmethod
    def check_verification_stamps(candidate, records):
        """Only publish successful tests for the endpoints and credential files actually tested."""
        for kind in CREDENTIALS:
            for name in integration_instances(candidate, kind):
                stamp = records.get(verified_key(kind, name))
                if stamp and stamp != verification_stamp(candidate, kind, name):
                    raise SettingError("verification_failed", kind, SETTINGS_CATALOG["connectionChanged"])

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
            raise AgentError("permission_denied", msg("app_admin_required"), details={"reason": "administrator"})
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
                    if (anonymous or local_scraper or field not in provider_credentials(kind, settings)
                            or kind == "model" and field == "key" and keyless_model(settings)):
                        credentials[field] = {"status": "not_required", "updated": None}
                        continue
                    key = field + ("_file" if settings.get(field + "_file") else "_env")
                    credentials[field] = credential_status(key, settings.get(key), updated.get(display((*prefix, key))))
                public = {key: settings[key] for key in ("visible_root", "mappings", "category") if key in settings}
                if kind in {"plex", "qbittorrent"} and "type" in settings:
                    public["type"] = settings["type"]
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
                        readiness["path_managed"] = msg("tmm_view")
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
                                               **service_details(kind, settings),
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
            guide = self.get_guide_state() or {}
            versions = result["guide_versions"]
            ready = [result["chat_ready"], result["storage_ready"],
                     guide.get("serviceVersion") == versions["serviceVersion"] and not result.get("storage_error"),
                     bool(guide.get("completed") and guide.get("automationVersion") == versions["automationVersion"])]
            result["guide_ready"] = ready
            result["guide_step"] = next((i for i, done in enumerate(ready, 1) if not done), None)
            if result["guide_step"] == 4:
                result["automation_summary"] = [REVIEW["polling"][guide_download_status(self.config)],
                                                *self._policy_summary(self.config, self.preview_automation(self.config))]
        return result

    def settings_context(self, page, field=None, *, guide_status=None):
        """Read evidence for one validated topic. Never forward whole inspection or settings responses."""
        guide = page == "guide"
        context = {"topic": page}
        if guide:
            status = guide_status or self.setup_status(guide=True)
            if not status["chat_ready"]:
                raise AgentError("configuration", msg("setup_chat_model"))
            step = status["guide_step"]
            context.update(guide_ready=status["guide_ready"], guide_step=step)
            if not step:
                return context
            page = ("models", "storage", "services", "automation")[step - 1]
        else:
            context["page"] = SETTINGS_PAGES[page]
        if field:
            context["field"] = field
        backend, _ = resolve_chat_backend(self.config.data.get("intelligence", {}))
        # Reserve at least half of the model context for the request, history and tool results.
        limit = min(8000, (backend or {}).get("context_chars", MODEL_DEFAULTS["context_chars"]) // 2)
        remaining = limit - len(json.dumps(context, ensure_ascii=False)) - 100

        def sample(rows, count=10):
            if len(rows) > count:
                context["truncated"] = True
            return rows[:count]

        def add(key, value):
            # Omit whole records, never shorten an address or a path into a different value.
            nonlocal remaining
            size = len(json.dumps({key: value}, ensure_ascii=False))
            if size <= remaining:
                context[key] = value
                remaining -= size
            else:
                context["truncated"] = True

        def inspect(operation, *args, **kwargs):
            try:
                report = operation(*args, **kwargs)
            except (AgentError, OSError, ValueError) as exc:
                report = {"complete": False, "reason": "timeout" if isinstance(exc, TimeoutError) else "unavailable"}
            if report.get("complete") is False or report.get("truncated") or report.get("partial_counts"):
                context["retry"] = msg("check_incomplete")
            return report

        if not guide:
            health = self.health_report(refresh=False)
            findings = [project(row, "code", "settings", "source", "library", "instance", "remote", "evidence",
                                "affected", "impact", "fix", "complete") for row in health["findings"]
                        if (page == "overview" or row["settings"]["page"] == page)
                        and (not field or field == row["settings"]["field"])]
            findings = sample(findings, 5)
            for finding in findings:
                if "remote" in finding:
                    finding["remote"] = secrets.public_diagnostic_path(self.config.data, finding["remote"])
            add("health", {"complete": health["complete"], "findings": findings})
            if page != "overview":
                shown = self.settings_show(field)
                if page == "system" and (not field or field.startswith("plugins.")):
                    add("plugins", {"catalog_enabled": self.config.catalog_plugin is not None,
                                    "active_filters": len(self.config.enabled_filters),
                                    "installed": len(self.config.plugins.installed)})
                for key, row in shown["settings"].items():
                    if key.startswith("plugins."):
                        continue
                    if not field and setting_page(key) != page:
                        continue
                    if not field and row.get("value") is None and row.get("status", "missing") == "missing":
                        continue
                    item = {"label": setting_label(key), **project(row, "chat_value")}
                    if row["credential"]:
                        item["supplied"] = row["status"] != "missing"
                    elif not key.endswith("_env") and not row.get("override"):
                        value = row.get("effective_value", row["value"])
                        item["value"] = secrets.public_setting_value(self.config.data, key,
                                                                     sample(value, 5) if isinstance(value, list) else value)
                    if field or row["locked"] or row["deployment"]:
                        item["change"] = web_change_note(key, row, shown["file"]["writable"], self.config.data)
                    add(key, item)
        if page in {"models", "overview"} and not field:
            models = self.setup_status()
            add("chat", models["chat_backend"]["name"])
            add("models", [project(item, "name", "verified", "test_error", "credentials_ready")
                           for item in models["integrations"] if item["kind"] == "model"])
        if page == "overview":
            add("storage", self.storage_status())
            add("automation", self.verify_automation(self.config)["summary"])
        storage = page == "storage" and (not field or field in {"library.path", "library.libraries", "library.link_mode"}
                                         or field.startswith(("library.defaults.", "sources.", "pathspace.", "mount_markers.")))
        mappings = page == "services" or page == "downloader" and (not field or field.endswith(".mappings"))
        if storage or mappings:
            add("sources", {name: str(root) for name, root in self.config.roots.items()})
        # A root selected from several mounts may only be known after advancing to services.
        library = str(self.config.library) if page == "services" and self.config.library else None
        if storage:
            roots = inspect(self.browse_storage)
            library = str(self.config.library) if self.config.library else roots.get("recommended_library")
            add("storage", self.storage_status())
            add("library", {"path": str(self.config.library) if self.config.library else None,
                            "link_mode": self.config.link_mode, **self.config.layout})
            add("roots", {**project(roots, "recommended_library", "truncated", "needs_writable_mount", "reason"),
                          "folders": sample(roots.get("folders", []))})
            if guide:
                add("missing", status.get("library_error") or msg("check_library_folder"))
        if library:
            scan = inspect(self.inspect_library_folders, library)
            defaults = scan.get("defaults", {})
            suggestions = scan.get("suggestions", [])
            if len(suggestions) > 10:
                suggestions = sorted(suggestions, key=lambda r: defaults.get(r["type"]) != r["name"])
            suggestions = sample(suggestions)
            counts = scan.get("counts", {})
            add("scan", {**project(scan, "path", "truncated", "partial_counts", "reason", "defaults"), "suggestions": suggestions,
                         "counts": {r["folder"]: counts[r["folder"]] for r in suggestions if r["folder"] in counts}})
            checks = inspect(self.inspect_paths).get("link_checks") if self.config.library else scan.get("link_checks")
            add("link_checks", checks)
        if page == "automation" and field == "automation.sync_downloads":
            add("download_sync_wait", self.download_sync_wait())
            add("download_status", guide_download_status(self.config))
        if page == "automation" and field in {None, "automation.mode", "automation.execution", "automation.approval",
                                              "automation.triggers", "automation.sync_downloads"}:
            policy = self.verify_automation(self.config, trigger_limit=5)
            add("verification", policy["summary"])
            add("permissions", policy["permissions"])
            add("sync_downloads", self.config.automation.sync_downloads)
            if guide or field:
                automation = self.config.automation
                effective = {**(status["automation"] if guide else {"mode": automation.mode}),
                             "approval": automation.default_approval,
                             "execution": automation.default_execution("download_completed")}
                if field != "automation.triggers":
                    effective["triggers"] = sample(self.config.data.get("automation", {}).get("triggers", []), 5)
                add("automation", effective)
        if page == "automation" and not field:
            choices = {}
            for key, preset in SETTINGS_CATALOG["approvalPresets"].items():
                mode = preset["approval"] if preset["execution"] == "apply" else "dry_run"
                choices[key] = {"settings": preset, "label": SETTINGS_CATALOG["downloadFiles"]["modes"][mode],
                                "meaning": SETTINGS_CATALOG["approvalHelp"][mode],
                                "requires": [self.config.placement_permission] if mode != "dry_run" else []}
            add("choices", choices)
        dependencies = {"automation.sync_downloads": "qbittorrent", "library.libraries": "plex",
                        "permissions.refresh_plex": "plex", "permissions.scrape_metadata": "tmm"}
        if field:
            path = key_parts(field)
            kind = dependencies.get(field, path[0])
            if kind not in CREDENTIALS or kind == "model":
                return context
            report = inspect(self.detect_services, kinds=[kind], instance=path[1] if path[0] == "qbittorrent" else None)
        elif page in {"media", "downloader"}:
            report = inspect(self.detect_services, kinds=[k for k in SETTINGS_SECTIONS[page] if k in CREDENTIALS])
        elif page in {"services", "overview", "automation"}:
            report = inspect(self.detect_services)
        else:
            return context

        if guide and page == "services":
            integrations = {(item["kind"], item["name"]): item for item in status["integrations"]}
            add("libraries", status["libraries"])
            add("storage_error", status.get("storage_error"))
            add("offline_folders", report.get("offline_folders", []))
        for row in report.get("services", []):
            kind, name = row["kind"], row["name"]
            prefix = display(integration_path(kind, name))
            service = project(row, "kind", "name", "type", "candidate_types", "features", "configured", "status", "message", "candidates", "complete", "needs_login", "download_path")
            if row["status"] == "failed" or not row.get("complete", True):
                service["retry"] = msg("check_service_settings")
            if page in {"automation", "overview"}:
                add(prefix, service)
                continue
            connected = row["status"] == "connected"
            if guide:
                if not connected:
                    service["if_skipped"] = SETTINGS_CATALOG["skipService"][kind]
                current = integrations.get((kind, name))
                if current:
                    for key, value in project(current["settings"], "url", "mappings", "visible_root", "category").items():
                        service[key] = secrets.public_setting_value(self.config.data, prefix + "." + key, value)
                    service["credentials"] = current["credentials_ready"]
            if kind == "tmm":
                service["path_confirmed"] = self.tmm_path_confirmed()
            if kind == "qbittorrent" and connected and mappings:
                mapping = inspect(self.detect_qbit_mappings, name, setup=True)
                service["mapping"] = project(mapping, "complete", "inventory_complete", "sample_complete", "reason", "pathspace")
                if mapping.get("pathspace"):
                    service["mapping"]["change"] = SETTINGS_CATALOG["healthMessages"]["fixes"]["deployment_pathspace"]
                folders = []
                for folder in sample(mapping.get("folders", [])):
                    remote = folder.get("remote")
                    if remote and not secrets.public_diagnostic_path(self.config.data, remote):
                        service["mapping"].update(complete=False, reason="contains_secret")
                        continue
                    assessment = mapping.get("assessments", {}).get(remote, {})
                    item = project(folder, "remote", "local", "matched", "adopted", "hidden", "reason")
                    if local := item.get("local"):
                        parents = download_sources(Path(local), self.config.roots)
                        if len(parents) == 1:
                            item.update(parents[0])
                    folders.append({**item, **project(assessment, "state", "affected")})
                service["mapping"]["folders"] = folders
            if kind == "plex" and connected and field == "plex.visible_root":
                paths = inspect(self.detect_plex_paths)
                service["paths"] = project(paths, "status", "complete", "matched_files", "reason", "same_path")
                service["paths"]["visible_root"] = secrets.public_diagnostic_path(self.config.data, paths.get("visible_root"))
            if kind == "plex" and (connected or row.get("choose_libraries")) and field in {None, "library.libraries"}:
                sections = inspect(self.list_plex_sections)
                choices = project(sections, "complete", "reason", "saved", "omitted", "choices", "suggested")
                choices["sections"] = []
                for section in sample(sections.get("sections", [])):
                    paths = [path for path in section["locations"] if secrets.public_diagnostic_path(self.config.data, path)]
                    if len(paths) != len(section["locations"]):
                        choices.update(complete=False, reason="sensitive_location", suggested={})
                    choices["sections"].append({**project(section, "id", "type"), "locations": paths})
                service["section_review"] = choices
            add(prefix, service)
        return context

    def assisted_settings(self, kind, name, settings, data=None):
        """Complete a partial model edit under the same lock as proposal creation."""
        turn = CHAT_TURN.get()
        if not turn or not turn.settings:
            return settings
        context = turn.settings
        storage = {"storage", "libraries"}
        automation = {"automation", "permissions"}
        services = set(PUBLIC_OPTIONS)
        topic = context["topic"]
        if topic == "guide":
            allowed = {2: storage, 3: storage | services, 4: automation}.get(context["guide_step"], set())
        elif topic == "overview":
            allowed = storage | services | automation
        else:
            allowed = {"storage": storage, "automation": automation}.get(topic, services.intersection(SETTINGS_SECTIONS[topic]))
        if kind not in allowed and not (topic == "media" and kind == "permissions" and set(settings) == {"refresh_plex"}):
            raise AgentError("permission_denied", msg("app_unrelated_topic"))
        if settings is None:  # rotation
            return
        if not settings.keys() <= SETUP_SETTINGS["properties"].keys() or kind == "permissions" and len(settings) != 1:
            raise AgentError("invalid_arguments", msg("app_single_change"))
        if kind in automation:
            return settings
        if kind == "storage":
            sources = settings.get("sources", {})
            if not isinstance(sources, dict):
                raise AgentError("invalid_arguments", msg("app_named_folders"))
            existing = data.get("sources", {})
            for source, path in sources.items():
                if source in existing and existing[source] != path:
                    raise AgentError("invalid_arguments", msg("app_unused_source"))
                if not self.browse_storage(path)["readable"]:
                    raise AgentError("invalid_path", msg("app_readable_source"))
            if "library" in settings and not self.browse_storage(settings["library"])["writable"]:
                raise AgentError("invalid_path", msg("app_writable_library"))
            return {"library": data.get("library", {}).get("path"), **settings,
                    "sources": {**existing, **sources}}
        if kind == "libraries":
            if not self.config.library:
                raise AgentError("configuration", msg("save_library_first"))
            layout = self.config.layout
            return {**layout, **settings, "defaults": {**layout["defaults"], **settings.get("defaults", {})}}
        current = integration_settings(data, kind, name)
        if kind == "qbittorrent" and "mappings" in settings:
            validate_public(kind, settings)
            for row in settings["mappings"]:
                root = self.config.roots[row["source"]]
                self.browse_storage(str(root / row.get("subfolder", "")))
        if current and "url" not in settings and kind != "tmdb":
            settings = {**settings, "url": resolved_endpoint(data, f"{kind}:{name}")}
        return settings

    @capability('propose', audiences=('mcp', 'chat'), kind=SETUP_KINDS, settings=SETUP_SETTINGS)
    def propose_service(self, kind: str, name: str, settings: dict):
        with self.store.lock("setup"):
            data = live_data(self.store, self.config)
            settings = self.assisted_settings(kind, name, settings, data)
            turn = CHAT_TURN.get()
            return propose(self.store, self.config, data, kind, name, settings, self.guard_proposal,
                           assisted=bool(turn and turn.settings))

    @capability('propose', audiences=('mcp', 'chat'), kind={"enum": list(PUBLIC_OPTIONS)},
                description="Propose fresh credential references for an existing integration. "
                            "The operator enters new values privately and approves to test and save.")
    def propose_credential_rotation(self, kind: str, name: str):
        with self.store.lock("setup"):
            self.assisted_settings(kind, name, None)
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
        current = heads.get(draft["key"]) == proposal_id
        result = with_credentials(draft, set(file_references(effective)))
        private_fields = []
        for item in result["credentials"]:
            if state == "NEEDS_APPROVAL" and not item["in_use"]:
                try:
                    self.credential_owner(item["reference"], [proposal_id])
                except AgentError:
                    continue
                private_fields.append(item["field"])
        return {**result, "status": state, **proposal_review(draft, comparison, effective),
                "private_fields": private_fields,
                "can_rollback": can_rollback(self, draft, effective, active, heads),
                "can_discard": can_discard(state, current), "active": current}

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
        turn = CHAT_TURN.get()
        if turn and turn.settings and (field := turn.settings.get("field")):
            focus = key_parts(field)
            for key in keys:
                path = key_parts(key)
                if path != focus and not (path[:-1] == focus[:-1] and lookup(path).credential
                                          and (lookup(focus).credential or focus[-1] == "url")):
                    raise AgentError("permission_denied", msg("app_unrelated_setting"))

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
                raise AgentError("configuration", msg("app_recover_credentials"))
            self.settings_file.recover_locked(Document.read(self.settings_file.path))

    def replace_private_credential(self, reference, value):
        """Terminal-only replacement, including files referenced by the live setup."""
        with self.store.lock("setup"):
            self.recover_before_private_write()
            secrets.write_private_value(reference, value)
            self.store.remember_many([], forget=[f"setup:staged:{reference}"])
            secrets.retry_private_cleanup(self.store, self.settings_file.path)

    def credential_owner(self, reference, owners):
        """Existing files may only be corrected by the proposal that staged this exact file."""
        identity = (secrets.private_file_identity(reference)
                    if isinstance(reference, str) and secrets.PRIVATE_REFERENCE.fullmatch(reference) else None)
        if identity is None:
            if not owners:
                raise AgentError("not_found", msg("app_missing_pending_credential"))
            return owners[0], None
        marker = self.store.recall(f"setup:staged:{reference}") or {}
        if marker.get("proposal") not in owners or marker.get("file") != identity:
            raise AgentError("invalid_state", msg("app_credential_conflict"))
        return marker["proposal"], identity

    def provide_credential(self, reference, value):
        # Serialize the eligibility check and write with setup approval and rollback.
        with self.store.lock("setup"):
            self.recover_before_private_write()
            confirmed = require_confirmation()
            try:
                effective = live_data(self.store, self.config)
            except INVALID:
                raise AgentError("configuration", msg("app_repair_config")) from None
            if reference in file_references(effective):
                raise AgentError("invalid_state", msg("app_credential_in_use"))
            pending = matching_proposals(self.store, effective, "NEEDS_APPROVAL")
            owners = [proposal["id"] for proposal in pending if reference not in proposal.get("inherited", ())
                      and any(ref == reference for _, ref in credential_fields(proposal))]
            scope = f"setup:staged:{reference}"
            owner, identity = self.credential_owner(reference, owners)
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
            if not can_discard(state, heads.get(draft["key"]) == proposal_id):
                raise AgentError("invalid_state", msg("app_discard_pending"))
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

    def verify_proposed_connection(self, candidate, kind, name, verified, rollback):
        settings = integration_instances(candidate, kind).get(name, {})
        key = verified_key(kind, name)
        # Undo may restore a manual connection, remove it or leave only local TMM.
        if rollback and not (settings and (kind == "tmdb" or settings.get("url") or settings.get("url_env"))):
            verified[key] = None
            return None
        result, verified[key] = self.check_connection(candidate, kind, name, settings, proposal=True)
        return result

    def verify_automation(self, candidate, *, trigger_limit=None):
        check = self.preview_automation(candidate)
        check["triggers"] = check["triggers"][:trigger_limit]
        status = guide_download_status(candidate)
        wait = self.download_sync_wait()
        lines = [] if wait and status == "auto" else [REVIEW["polling"][status]]
        if wait:
            lines.append(wait.rstrip("。"))
        lines.extend(self._policy_summary(candidate, check))
        return {**check, "sync_downloads": status == "auto" and not wait, "download_sync_wait": wait,
                "summary": "。".join(lines) + "。"}

    @staticmethod
    def _policy_summary(candidate, check):
        modes = {**SETTINGS_CATALOG["downloadFiles"]["modes"], "disabled": REVIEW["disabled"]}
        lines = [REVIEW["default"] + " · " + modes[check["default"]["outcome"]]]
        for index, row in enumerate(check["triggers"], 1):
            lines.append(REVIEW["trigger"].format(index=index, approval=REVIEW["approval"][row["approval"] or "default"],
                                                  execution=REVIEW["execution"][row["execution"] or "default"]))
        if not candidate.permissions.get(candidate.placement_permission):
            if candidate.placement_permission == "create_links":
                lines.append(REVIEW["linksOff"])
            else:
                lines.append(REVIEW["denied"].format(action=SETTINGS_CATALOG["fieldLabels"][candidate.placement_permission]))
        for kind, permission in (("tmm", "scrape_metadata"), ("plex", "refresh_plex")):
            service = candidate.data.get(kind, {})
            if (service.get("url") or service.get("url_env") or service.get("executable")) and not check["permissions"][permission]:
                lines.append(REVIEW["denied"].format(action=SETTINGS_CATALOG["fieldLabels"][permission]))
        return lines

    @capability('mutate', confirmation="by_setting_tier")
    def approve_setup(self, proposal_id: str):
        return change(self, proposal_id)

    @capability('mutate', confirmation="by_setting_tier")
    def rollback_setup(self, proposal_id: str):
        return change(self, proposal_id, rollback=True)

    @staticmethod
    def bounds(limit, offset=0, maximum=1000):
        if type(limit) is not int or type(offset) is not int or not 1 <= limit <= maximum or offset < 0:
            raise AgentError("invalid_arguments", msg("app_page_bounds", maximum=maximum))

    def settings(self, key):
        value = self.config.data.get(key)
        if not value:
            raise AgentError("configuration", msg("app_required_config", key=key))
        return value

    def tmdb(self, required=True):
        settings = integration_instances(self.config, "tmdb").get("default")
        if settings:
            return self.integrations.metadata(settings, self.config.language)
        if required:
            raise AgentError("configuration", msg("app_required_tmdb"))
        return None

    def qbit(self, name):
        settings = self.config.data.get("qbittorrent", {}).get(name)
        if not settings:
            raise AgentError("not_found", msg("app_unknown_downloader"))
        return self.integrations.downloader(name, settings, self.config.roots, self.config.path_space)
