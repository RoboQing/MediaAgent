"""Capabilities for inspecting and editing the shared settings file."""

import hashlib
import json
import os
import re
from dataclasses import asdict

from ..capabilities import OFFSET, PAGE_100, capability
from ..config.catalog import PERMISSIONS, display, lookup, visible_entries, key_parts
from ..config.file_service import (CALL_AUDIENCE, HISTORY, INVALID, MIXED_LAYOUT, PRIVATE_PENDING, SNAPSHOT, assign, file_error,
                                   flattened, instance_guards, require_confirmation, setting_errors)
from ..config.proposals import (CREDENTIALS, allocate_references, check_reference_ownership, effective_endpoint, endpoint_subjects,
                                endpoints_match, integration_path, integration_settings, resolved_endpoint, subject_hash, table_paths, validate_storage_root, verify)
from ..config.settings import DOWNLOAD_DEFAULTS, default_hosts
from ..intelligence import (CHAT_DEFAULTS, MODEL_DEFAULTS, MODEL_URLS, MODEL_PRESETS,
                            list_models, listing_provider, test_connection)
from ..errors import AgentError, RedirectConfirmation, SettingError
from .secrets import private_file_identity, private_entry, private_write, retry_private_cleanup
from ..integrations.scrapers.tmm import local_tmm_ready
from ..integrations.http import read_secret_file, secret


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
                "tmm": {"request_timeout": 20, "timeout": 600}, "plex": {},
                "path_evidence": {"mounts": []}}
    if "url_env" not in data.get("tmdb", {}):
        defaults["tmdb"]["url"] = "https://api.themoviedb.org/3"
    for section, values in defaults.items():
        data[section] = {**values, **data.get(section, {})}
    data["tmdb"]["language"] = config.language
    if config.library:
        for section in ("tmm", "plex"):
            try:
                root = config.path_space.library_path(section, config.library, "", data[section].get("visible_root"))
            except AgentError:
                continue  # This service has no unambiguous view of the library.
            data[section]["visible_root"] = str(root)
    data["mount_markers"] = config.mount_markers
    data["destinations"] = list(config.destinations)
    for section in ("web", "mcp", "goal_mcp"):
        values = data.get(section, {})
        port = values.get("port", 8080 if section == "web" else 8765)
        data[section] = {"bind": "127.0.0.1", "port": port, "allowed_hosts": default_hosts(port),
                         "allowed_origins": [], **values}
    data["qbittorrent"] = {name: {"mappings": [], **values} for name, values in data.get("qbittorrent", {}).items()}
    for section, options in (("goals", {"timeout": 420}), ("intelligence", MODEL_DEFAULTS)):
        values = data.get(section, {})
        backends = {name: {**options, **backend} for name, backend in values.get("backends", {}).items()}
        if section == "intelligence":
            routes = dict.fromkeys(("chat", "recognition", "complex_collection"), values.get("default"))
            values = {**values, "routing": {**routes, **values.get("routing", {})},
                      "fallback": {**{name: [] for name in backends}, **values.get("fallback", {})}}
            for backend in backends.values():
                if not backend.get("url_env"):
                    backend.setdefault("url", MODEL_URLS.get(backend["provider"]))
        data[section] = {**values, "backends": backends}


def verification_stamp(config, kind, name):
    subject = f"{kind}:{name}"
    settings = integration_settings(config.data, kind, name)
    parts = [subject_hash(config.data, subject)]
    if kind == "model" and "model_env" in settings:
        parts.append(os.environ.get(settings["model_env"]))
    for field in CREDENTIALS[kind]:
        if ref := settings.get(field + "_file"):
            try:
                parts.append(private_file_identity(ref))
            except (AgentError, OSError):
                parts.append(None)
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def verified_key(kind, name):
    return f"settings:verified:{kind}:{name}"


def setting_override(data, path):
    if path[0] == "mount_markers":
        root = data.get("pathspace", {}).get("roots", {}).get(path[1], {})
        if root.get("marker") is not None:
            return display(("pathspace", "roots", path[1], "marker"))
    if path[-1] == "url":
        section = data
        for part in path[:-1]:
            section = section.get(part, {})
        if "url_env" in section:
            return display((*path[:-1], "url_env")) + " (" + section["url_env"] + ")"
    return None


def verification_reason(exc, kind):
    # Only return fixed diagnostics. Adapters and HTTP responses can quote candidate values.
    if isinstance(exc, AgentError):
        if exc.code == "authentication" and kind == "qbittorrent":
            return "qBittorrent 登录失败，请检查用户名、密码和 API 访问权限"
        if exc.code == "remote_unavailable":
            return "无法连接服务，请检查服务地址和网络"
        if exc.code == "remote_error" and str(exc) in {"Service returned HTTP 401", "Service returned HTTP 403"}:
            return "服务拒绝认证，请检查凭据和访问权限"
        if exc.code == "configuration" and str(exc) == "Invalid HTTP header value":
            return "凭据含有不能用于 HTTP 请求头的字符"
        if kind == "plex" and str(exc) == "Provided Plex libraries are unavailable":
            return "Plex 未返回配置的媒体库分区"
    return "服务未通过连接验证"


class SettingsCapabilities:
    @capability("read")
    def model_presets(self):
        return [asdict(preset) for preset in MODEL_PRESETS.values()]

    def model_backend(self, name):
        backend = self.config.data.get("intelligence", {}).get("backends", {}).get(name)
        if not backend or backend.get("type") != "model_api":
            raise AgentError("not_found", "找不到模型 API 后端。")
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
        self.store.remember(verified_key("model", name), stamp if result["code"] == "ok" else None)
        return result

    @capability("read", audiences=("mcp", "chat"))
    def settings_show(self, key: str | None = None):
        if self.store is None:
            return {"settings": {}, "file": self.settings_file.state()}
        config = self.config
        data = {**config.data, "automation": {**asdict(config.automation), **config.data.get("automation", {})},
                "permissions": {**dict.fromkeys(PERMISSIONS, False), **config.permissions}, "web": {"locked": [], **config.web},
                "uploads": config.uploads, "recognition": {"verify": config.verify_rules},
                "library": {**config.data.get("library", {}), "link_mode": config.link_mode,
                            "language": config.language, "seed_nfo": self.executor.seeding()},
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
            source = setting_override(config.data, key_parts(path))
            if source:
                row.update(override=source, tier="read_only", default=False)
                if spec.path[-1] == "url":
                    value = None  # An environment-provided URL may itself contain private data.
            if spec.credential:
                row.update(credential_status(spec.path[-1], value, updated.get(path)))
            else:
                row["value"] = value
            settings[path] = row
        if selected and not settings:
            raise AgentError("not_found", "Unknown setting or instance")
        state = self.settings_file.state()
        with self.store.connect() as db:
            edit = db.execute("SELECT json_extract(value, '$.time') FROM memory WHERE scope GLOB 'settings:history:*' "
                              "AND json_extract(value, '$.source')='hand_edit' ORDER BY updated DESC LIMIT 1").fetchone()
        state["last_hand_edit"] = edit[0] if edit else None
        return {"revision": config.fingerprint[2], "settings": settings, "file": state, "locked_paths": sorted(locked), **self.settings_file.private_status()}

    @capability("read", audiences=("mcp", "chat"))
    def settings_check(self):
        writer = self.settings_file
        mixed = writer.mixed_layout()
        listeners = {}
        error = None
        try:
            data = writer.config.read_base()
            for section in ("web", "mcp", "goal_mcp"):
                if section != "web" and section not in data:
                    listeners[section] = {"status": "unconfigured"}
                    continue
                try:
                    listener_config = writer.config.candidate({section: data.pop(section, {})})
                    listener_config.validate_file()
                    listeners[section] = listener_config.validate_listener(section)
                except INVALID as exc:
                    detail = file_error(writer.path, exc)
                    if not detail["location"].startswith(section):
                        detail["location"] = section
                    listeners[section] = {"status": "error", **detail}
                    error = error or detail
            candidate = writer.config.candidate(data)
            mixed = writer.mixed_layout(candidate)
            candidate.validate_file()
            candidate.validate_references()
        except INVALID as exc:
            error = file_error(writer.path, exc)
        state = writer.state()
        if mixed:
            state["read_only_reason"] = MIXED_LAYOUT
            error = {"path": str(writer.path), "location": str(writer.path), "message": MIXED_LAYOUT}
        if error:
            state.update(last_load_error=error, writable=False)
        return {"valid": error is None, "error": error, "file": state, "listeners": listeners}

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
                raise AgentError("invalid_arguments", "请选择设置范围。")
            args.append(json.dumps([display(key_parts(p)) for p in prefixes]))
            query += """
                AND EXISTS (SELECT 1 FROM json_each(memory.value, '$.keys') k, json_each(?) p
                            WHERE k.value=p.value OR substr(k.value, 1, length(p.value)+1)=p.value||'.')
            """
        with self.store.connect() as db:
            rows = db.execute(query + " ORDER BY at DESC, identity DESC LIMIT ? OFFSET ?", [*args, limit, offset])
            return [json.loads(row[0]) for row in rows]

    @staticmethod
    def credential_fields(kind, requested=None):
        available = CREDENTIALS.get(kind)
        if not available:
            raise AgentError("invalid_arguments", "Unknown credential integration")
        if requested is None:
            return available
        if not requested or set(requested) - set(available) or len(set(requested)) != len(requested):
            raise AgentError("invalid_arguments", "Invalid credential fields")
        return requested

    @staticmethod
    def provider_settings(preset=None, provider=None, url=None):
        if preset is not None and (not isinstance(preset, str) or preset not in MODEL_PRESETS):
            raise AgentError("invalid_arguments", "未知模型预设。")
        selected = MODEL_PRESETS.get(preset)
        if selected and provider is not None and provider != selected.provider:
            raise AgentError("invalid_arguments", "接口与预设不匹配。")
        interface = selected.provider if selected else provider
        if not isinstance(interface, str) or interface not in MODEL_URLS:
            raise AgentError("invalid_arguments", "请选择模型接口。")
        address = url if url is not None else selected.url if selected else MODEL_URLS[interface]
        if not isinstance(address, str) or not address:
            raise AgentError("invalid_arguments", "请填写模型服务地址。")
        return {"type": "model_api", "provider": interface, "url": address, **({"preset": preset} if preset else {})}

    def preview_requires_key(self, **options):
        return listing_provider(self.provider_settings(**options)) not in {"zhipu", "openrouter"}

    def preview_backend_models(self, *, preset=None, provider=None, url=None, key=""):
        require_confirmation()
        settings = self.provider_settings(preset, provider, url)
        if not isinstance(key, str) or len(key.encode()) > 8192:
            raise AgentError("invalid_arguments", "无效的模型凭据。")
        return list_models(settings, key)

    def preview_backend_test(self, model, *, preset=None, url=None, key=""):
        require_confirmation()
        settings = self.provider_settings(preset=preset, url=url)
        if not isinstance(model, str) or not model.strip() or not isinstance(key, str) or len(key.encode()) > 8192:
            raise AgentError("invalid_arguments", "请检查模型名称和凭据。")
        return test_connection({**settings, "model": model}, key)

    def add_backend(self, name, *, model, key="", preset=None, provider=None, url=None, limits=None):
        require_confirmation()
        settings = self.provider_settings(preset, provider, url)
        if not isinstance(model, str) or not model.strip():
            raise AgentError("invalid_arguments", "请填写模型名称。")
        if limits is not None and (not isinstance(limits, dict) or set(limits) - (MODEL_DEFAULTS.keys() - {"provider"})):
            raise AgentError("invalid_arguments", "未知模型限制。")
        if not isinstance(key, str) or not key and settings["provider"] != "ollama":
            raise AgentError("invalid_arguments", "请填写模型密钥。")
        return self.write_credentials("model", name, {"key": key} if key else {},
                                      new_section={**settings, "model": model, **(limits or {})})

    def add_service(self, kind, name, settings, values):
        require_confirmation()
        if (not isinstance(kind, str) or kind not in CREDENTIALS or kind == "model"
                or not isinstance(name, str) or not isinstance(settings, dict)):
            raise AgentError("invalid_arguments", "请选择支持的服务。")
        if kind == "resource_source" and values == {"token": ""}:
            values = {}
        anonymous = kind == "resource_source" and values == {}
        if not isinstance(values, dict) or not anonymous and set(values) != set(CREDENTIALS[kind]):
            raise AgentError("invalid_arguments", "请填写此服务的全部凭据。")
        public = {}
        prefix = integration_path(kind, name)
        for field, value in settings.items():
            parts = key_parts(field)
            spec = lookup((*prefix, *parts))
            if (not spec or spec.credential or spec.tier == "read_only" or field.endswith("_env")
                    or value is None):
                raise AgentError("invalid_arguments", "未知的公开服务设置。")
            public[field] = value
        if not public.get("url"):
            raise SettingError("invalid_arguments", display((*prefix, "url")), "请填写服务地址。")
        return self.write_credentials(kind, name, values, new_section=public)

    @capability("read")
    def test_service(self, kind: str, name: str = "default"):
        if kind not in CREDENTIALS or kind == "model":
            raise AgentError("invalid_arguments", "请选择支持的服务。")
        settings = integration_settings(self.config.data, kind, name)
        if not settings:
            raise AgentError("not_found", "服务尚未配置。")
        stamp = verification_stamp(self.config, kind, name)
        if kind == "tmm" and settings.get("executable") and not (settings.get("url") or settings.get("url_env")):
            if not local_tmm_ready(settings):
                raise SettingError("verification_failed", "tmm.executable", "找不到 TMM 程序或没有执行权限。")
            return {"status": "local"}
        try:
            verify(self.config, {"kind": kind, "name": name, "settings": settings}, self.integrations)
        except Exception as exc:
            self.store.remember(verified_key(kind, name), None)
            raise SettingError("verification_failed", kind, verification_reason(exc, kind)) from None
        self.store.remember(verified_key(kind, name), stamp)
        return {"status": "verified"}

    def change_credentials(self, kind, name, values):
        return self.write_credentials(kind, name, values)

    def write_credentials(self, kind, name, values, *, new_section=None):
        writer = self.settings_file
        with self.store.lock("setup"), self.store.lock("worker"), self.store.lock("execution"):
            require_confirmation()
            fields = [] if new_section and not values else self.credential_fields(kind, list(values))
            if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", name) or (
                    kind not in {"qbittorrent", "model"} and name != "default"):
                raise AgentError("invalid_arguments", "实例名需为 1 至 32 个字母、数字、下划线或短横线，单实例服务使用 default。")
            if any(not isinstance(value, str) for value in values.values()):
                raise AgentError("invalid_arguments", "Expected credential text")
            writer.refresh_locked()
            writer.check_writable()
            effective = writer.config.data
            section = integration_settings(effective, kind, name)
            if new_section and (section or kind == "qbittorrent" and name in effective.get(kind, {})):
                raise AgentError("invalid_state", "服务或模型后端名称已存在。")
            if not section and not new_section and not (kind == "tmdb" and kind in effective):
                raise AgentError("not_found", "Unknown integration")
            if kind not in {"tmdb", "model"} and not new_section and not (section.get("url") or section.get("url_env")):
                raise AgentError("configuration", "An HTTP service endpoint is required")
            subject = f"{kind}:{name}"
            original = subject_hash(effective, subject)
            refs = allocate_references(self.store, effective, kind, name, fields) if fields else {}
            prefix = integration_path(kind, name)
            changes = {display((*prefix, *key_parts(key))): ref for key, ref in {**(new_section or {}), **refs}.items()}
            for field in fields:
                if field + "_env" in section:
                    changes[display((*prefix, field + "_env"))] = None
            operator = CALL_AUDIENCE.get() == "operator"
            writer.authorize(changes)

            verified = {}

            def prepare(target, parsed):
                if subject_hash(parsed.base, subject) != original:
                    raise AgentError("configuration_changed", "Integration changed during credential verification")
                for key, value in changes.items():
                    assign(target, key, value)

                def check(candidate):
                    settings = integration_settings(candidate.data, kind, name)
                    try:
                        change = {"kind": kind, "name": name, "settings": settings}
                        check_reference_ownership(parsed.base, change, owned=refs)
                        stamp = verification_stamp(candidate, kind, name)
                        result = verify(candidate, change, self.integrations)
                        verified[verified_key(kind, name)] = stamp
                        return result
                    except SettingError:
                        raise
                    except Exception as exc:
                        raise SettingError("verification_failed", kind, verification_reason(exc, kind)) from None

                return check

            def stage():
                entries = [private_entry(refs[field + "_file"]) for field in fields]
                return private_write(self.store, writer.path, entries, [values[field] for field in fields])

            entry, checked = writer.write_locked(prepare, "cli" if operator else "web", stage=stage if fields else None,
                                                 setting_paths=changes, credential_subject=subject, extra=verified,
                                                 forget=[PRIVATE_PENDING] if fields else (),
                                                 confirm_write=lambda before, after: True)
            retry_private_cleanup(self.store, writer.path)
            return {"id": entry["id"], "keys": entry["keys"], "verification": checked}

    def save_settings(self, changes, expected=None, *, confirm_redirect=None, remove=None, storage_batch=False):
        writer = self.settings_file
        operator = CALL_AUDIENCE.get() == "operator"
        notices = []
        verified = {}
        removed_hash = None
        undo_removal = bool(expected and expected.get("credential_subject") and expected["after"]
                            and all(v is None for v in expected["after"].values()))

        def prepare(target, parsed):
            nonlocal removed_hash
            current = flattened(parsed.base)
            if remove:
                require_confirmation()
                fingerprint = subject_hash(parsed.base, ":".join(remove))
                if removed_hash is not None and removed_hash != fingerprint:
                    raise AgentError("configuration_changed", "服务设置已更改，请刷新后重试。")
                removed_hash = fingerprint
                prefix = display(integration_path(*remove)) + "."
                changes.clear()
                changes.update({k: None for k in current if k.startswith(prefix)})
                if not changes:
                    raise AgentError("not_found", "服务尚未配置。")
            for subject, states in (expected or {}).get("sections", {}).items():
                if subject_hash(parsed.base, subject, resolve_endpoint=False) != states["after"]["fingerprint"]:
                    raise AgentError("configuration_changed", "服务段已更改，无法撤回。")
            if expected and "sections" not in expected and not expected.get("section_after"):
                # Older field-level history could only say that no catalogued fields remained.
                empty = instance_guards(changes, {})
                ambiguous = {key_parts(prefix[:-1]) for prefix, digest in expected.get("instance_guards", {}).items()
                             if digest == empty.get(prefix)}
                if ambiguous.intersection(table_paths(parsed.base)):
                    raise AgentError("configuration_changed", "服务段已更改，无法撤回。")
            if undo_removal:
                subject = expected["credential_subject"]
                guard = expected.get("section_after")
                if guard is None:
                    # Older removals always deleted the section, including empty tables.
                    guard = subject_hash({}, subject, resolve_endpoint=False)
                if subject_hash(parsed.base, subject, resolve_endpoint=False) != guard:
                    raise AgentError("configuration_changed", "服务段已更改，无法撤回。")
            if expected and (any(current.get(key) != value for key, value in expected["after"].items())
                             or instance_guards(changes, current) != expected.get("instance_guards", {})):
                raise AgentError("configuration_changed", "The current values differ from the history entry")
            for key, value in changes.items():
                assign(target, key, value)
            if expected:
                guards = expected.get("endpoints", {})
                if endpoint_subjects(changes) - guards.keys() or not endpoints_match(parsed.base, target, guards):
                    raise AgentError("configuration_changed", "The service endpoint differs from the history entry")
            if not operator:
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
                        if subject != owner and not remove:
                            raise AgentError("permission_denied", "Use verified credential replacement for this integration")
            changed = {k for k, v in changes.items() if current.get(k) != v}
            notices[:] = writer.authorize(changes, changed=changed, removing_service=bool(remove) or undo_removal)
            for key in changes:
                source = setting_override({**target, "pathspace": writer.config.data.get("pathspace", {})}, key_parts(key))
                if source and not remove and not undo_removal:
                    raise SettingError("permission_denied", key, "此设置由 " + source + " 提供。")
            if not expected:
                for key in changed:
                    path = key_parts(key)
                    if changes[key] is not None and (path[0] == "sources" or path == ("library", "path")):
                        try:
                            validate_storage_root(path, changes[key])
                        except SettingError as exc:
                            raise SettingError(exc.code, key, "请提供有效的源标识和绝对目录路径。") from None
            # Undo an add (or remove an instance) without leaving empty tables.
            for path in sorted(map(key_parts, changed), key=len, reverse=True):
                if path[0] not in CREDENTIALS and path[:2] != ("intelligence", "backends"):
                    continue
                for depth in range(len(path) - 1, 0, -1):
                    if path[:depth] in {("intelligence",), ("intelligence", "backends")}:
                        break
                    parent = target
                    for part in path[:depth - 1]:
                        parent = parent.get(part, {})
                    if parent.get(path[depth - 1]) == {}:
                        del parent[path[depth - 1]]
            if remove and integration_settings(target, *remove):
                raise AgentError("permission_denied", "服务包含未受设置目录管理的字段，无法整体移除。")
            checks = changes.keys() if storage_batch else changed
            return lambda candidate: self.verify_settings(candidate, checks, parsed.base,
                                                         expected.get("bindings", {}) if expected else None, verified)

        def redirect_requires_confirmation(before, after):
            redirected = False
            destinations = set()
            for subject in endpoint_subjects(changes):
                kind, name = subject.split(":", 1)
                old = integration_settings(before, kind, name)
                new = integration_settings(after, kind, name)
                if not any(old.get(ref) and old[ref] == new.get(ref)
                           for field in CREDENTIALS[kind] for ref in (field + "_file", field + "_env")):
                    continue
                if not operator and kind == "model" and any(old.get(k) != new.get(k) for k in ("url", "url_env", "provider")):
                    redirected = True
                destination = effective_endpoint(after, subject)
                if effective_endpoint(before, subject) != destination:
                    key = display((*integration_path(kind, name), "url"))
                    if destination is None:
                        raise SettingError("configuration", key, "无法解析服务端点。")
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

        with self.store.lock("setup"), self.store.lock("worker"), self.store.lock("execution"):
            entry, verification = writer.write_locked(prepare, "cli" if operator else "web", setting_paths=changes,
                                          skip_unchanged=storage_batch,
                                          extra=verified, credential_subject=":".join(remove) if remove else (expected or {}).get("credential_subject"),
                                          confirm_write=lambda before, after: redirect_requires_confirmation(before, after) or storage_batch or bool(remove) or undo_removal)
        return {"id": entry["id"] if entry else None, "keys": entry["keys"] if entry else [], "notices": notices,
                **({"verification": verification} if storage_batch else {})}

    def verify_settings(self, config, changes, previous=None, bindings=None, verified=None):
        subjects = set()
        for key in changes:
            path = key_parts(key)
            kind = path[0]
            if path[:2] == ("intelligence", "backends") and path[-1] in {
                    "url", "url_env", "model", "model_env", "provider", "key_env", "key_file"}:
                backend = integration_settings(config.data, "model", path[2])
                if backend.get("key_file") or backend.get("key_env") or backend.get("provider") == "ollama":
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
                raise SettingError("configuration", endpoint_keys[0], "请保留 HTTP 服务地址，或移除整个服务。")
            if kind == "storage":
                for key in changes:
                    path = key_parts(key)
                    if path[0] == "mount_markers" and path[1] in config.mount_markers and path[1] not in config.path_space.roots:
                        raise SettingError("configuration", key, "挂载标记需要对应一个已配置的根目录。")
            try:
                stamp = verification_stamp(config, kind, name) if kind in CREDENTIALS else None
                results[kind + ":" + name] = verify(config, change, self.integrations, require_credentials=bool(endpoint_keys))
                if verified is not None and stamp:
                    verified[verified_key(kind, name)] = stamp
            except SettingError as exc:
                if kind == "storage":
                    raise SettingError(exc.code, exc.location, "存储核验失败，请检查目录权限和挂载标记。") from None
                raise
            except Exception as exc:
                keys = endpoint_keys or sorted(changes)
                reason = "存储目录或挂载标记不可用。" if kind == "storage" else verification_reason(exc, kind)
                raise SettingError("verification_failed", ", ".join(keys), reason) from None

        return results

    @capability("mutate", confirmation="by_setting_tier")
    def settings_update(self, key: str, value=None, unset: bool = False, confirm_redirect: dict | None = None):
        if (value is None) != unset:
            raise AgentError("invalid_arguments", "Supply a TOML value or request unset")
        if key == "storage" and not unset:
            if not isinstance(value, dict) or not value:
                raise AgentError("invalid_arguments", "请提供需要核验的存储路径和标记。")
            changes = {}
            for field, item in value.items():
                path = key_parts(field)
                if len(path) != 2 or not (path == ("library", "path") or path[0] in {"sources", "mount_markers"}):
                    raise AgentError("invalid_arguments", "存储表单只接受下载源、媒体库路径和挂载标记。")
                if display(path) in changes or item is not None and not isinstance(item, str):
                    raise AgentError("invalid_arguments", "无效的存储字段。")
                changes[display(path)] = item
            return self.save_settings(changes, storage_batch=True)
        path = key_parts(key)
        if unset and ((len(path) == 2 and path[0] == "qbittorrent") or
                      (len(path) == 1 and path[0] in {"tmm", "plex", "tmdb", "resource_source"})):
            return self.save_settings({}, remove=(path[0], path[1] if len(path) == 2 else "default"))
        return self.save_settings({display(path): value}, confirm_redirect=confirm_redirect)

    @capability("mutate", confirmation="by_setting_tier")
    def settings_revert(self, entry_id: str, confirm_redirect: dict | None = None):
        entry = self.store.recall(HISTORY + entry_id)
        if not entry:
            raise AgentError("not_found", "Unknown or legacy settings entry")
        return self.save_settings(entry["before"], expected=entry, confirm_redirect=confirm_redirect)
