"""Configuration file loading and validation: modes, policies, automation rules and integration settings."""

import hashlib
import ipaddress
import json
import re
import ssl
import tomllib
from copy import copy, deepcopy
from dataclasses import dataclass, fields
from pathlib import Path
from typing import NotRequired, TypedDict

from .libraries import library_layout, requires_legacy_routing, routing_rules
from .web_hosts import parse_authority
from .document import Document
from .catalog import PERMISSIONS, VALIDATION_MESSAGES, display, key_parts, lookup, validate_catalog, validate_types, entries
from .catalog import MODEL_DEFAULTS, MODEL_PRESETS, MODEL_URLS, SETTINGS_CATALOG, backend_selection
from ..errors import AgentError, SettingError
from ..integrations.http import HTTP, secret, secret_path
from ..paths.topology import absolute
from ..paths.validation import relative
from ..paths.pathspace import LocalRoot, PathSpace


MODES = ("consult", "plan", "managed", "autonomous")
APPROVALS = ("manual", "auto")
EXECUTIONS = ("apply", "dry_run")
EVENTS = ("manual", "download_added", "download_completed", "file_changed", "scheduled", "goal")
# Permissions an operator may grant through a reviewed setup proposal. Migration and download
# submission stay in the configuration file.
PROPOSABLE_PERMISSIONS = ("create_links", "copy_subtitles", "scrape_metadata", "refresh_plex", "auto_execute_tasks")


def checked(location, parse, *args):
    try:
        return parse(*args)
    except SettingError:
        raise
    except (AgentError, ValueError, TypeError) as exc:
        message = str(exc) if isinstance(exc, AgentError) else "Invalid configuration value"
        error = AgentError("configuration", message)
        error.location = location
        raise error from exc


def invalid(message):
    return AgentError("invalid_arguments", message)


def choice(settings, field, allowed, default=None):
    value = settings.get(field, default)
    if value is not None and value not in allowed:
        raise invalid(f"Unknown {field}")
    return value


def strings(value, field, limit=64):
    if not isinstance(value, list) or len(value) > limit or not all(isinstance(item, str) for item in value):
        raise invalid(f"{field} must be a list of at most {limit} strings")
    return tuple(value)


def parse_uploads(settings):
    defaults = {"max_file_bytes": 64 * 1024**2, "max_total_bytes": 1024**3, "retention_days": 30}
    if not isinstance(settings, dict) or set(settings) - defaults.keys():
        raise invalid("Unknown uploads option")
    for field, value in settings.items():
        if type(value) is not int or value <= 0:
            raise invalid(f"uploads.{field} must be a positive integer")
    return {**defaults, **settings}


LOOPBACK = frozenset({"127.0.0.1", "::1"})


def require_bearer_token(token, name):
    """Reject a configured bearer token that is short, non-ASCII or contains whitespace."""
    if len(token) < 32 or not token.isascii() or any(char.isspace() for char in token):
        raise AgentError("configuration", f"Use an ASCII {name} bearer token of at least 32 characters")
    return token


def default_hosts(port):
    return [f"127.0.0.1:{port}", f"[::1]:{port}", f"localhost:{port}"]


@dataclass(frozen=True)
class Listener:
    host: str
    port: int
    certificate: str | None
    key: str | None
    allowed_hosts: list
    allowed_origins: list


def listener(settings, default_port, name, *, allow_insecure_http=False):
    """Read listener settings and require TLS on non-loopback binds unless explicitly allowed."""
    host = settings.get("bind", "127.0.0.1")
    port = settings.get("port", default_port)
    cert, key = settings.get("tls_certificate"), settings.get("tls_key")
    if not isinstance(host, str) or not host.strip():
        raise AgentError("configuration", "Listener bind must be a nonempty string")
    for field in ("allowed_hosts", "allowed_origins"):
        if field in settings:
            strings(settings[field], field)
    if host not in LOOPBACK and not (cert and key) and not allow_insecure_http:
        raise AgentError("configuration", f"A non-loopback {name} listener requires TLS")
    if any(value is not None and (not isinstance(value, str) or not value.strip()) for value in (cert, key)):
        raise AgentError("configuration", "TLS certificate and key require nonempty paths")
    if bool(cert) != bool(key):
        raise AgentError("configuration", "Configure both TLS certificate and key")
    if type(port) is not int or not 1 <= port <= 65535:
        raise AgentError("configuration", "Listener port must be an integer in 1–65535")
    return Listener(host, port, cert, key, settings.get("allowed_hosts", default_hosts(port)),
                    settings.get("allowed_origins", []))


DOWNLOAD_DEFAULTS = {"reserve_bytes": 0, "timeout_hours": 168}


def validate_download_policy(settings):
    for key in ("max_bytes", "reserve_bytes", "timeout_hours"):
        if key in settings and not 0 <= settings[key] <= 2**63 - 1:
            raise AgentError("configuration", f"download_policy.{key} must be between 0 and 2^63−1")
    if "save_path" in settings:
        checked("download_policy.save_path", absolute, settings["save_path"])
    if "qualities" in settings:
        strings(settings["qualities"], "download_policy.qualities")
    if "instance" in settings and not settings["instance"].strip():
        raise AgentError("configuration", "download_policy.instance requires a downloader name")


class WebSettings(TypedDict):
    bind: str
    port: int
    allow_insecure_http: bool
    https_reverse_proxy: bool
    tls_certificate: NotRequired[str]
    tls_key: NotRequired[str]
    allowed_hosts: NotRequired[list[str]]
    locked: NotRequired[list[str]]


def valid_bind_host(host):
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:
            hostname = host.encode("idna").decode("ascii").removesuffix(".")
        except UnicodeError:
            return False
        labels = hostname.split(".")
        if len(hostname) > 253 or all(label.isdigit() for label in labels):
            return False
        return all(re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label) for label in labels)
    scope = getattr(address, "scope_id", None)
    return scope is None or bool(re.fullmatch(r"[A-Za-z0-9_.-]+", scope))


def parse_web(settings) -> WebSettings:
    if not isinstance(settings, dict) or set(settings) - WebSettings.__annotations__.keys():
        raise invalid("Unknown web option")
    result: WebSettings = {"bind": "127.0.0.1", "port": 8080, "allow_insecure_http": False,
                           "https_reverse_proxy": False, **settings}
    for field in ("bind", "tls_certificate", "tls_key"):
        if field in result and (not isinstance(result[field], str) or not result[field].strip()):
            raise invalid(f"web.{field} must be a nonempty string")
    if not valid_bind_host(result["bind"]):
        raise invalid("web.bind must be a hostname or IP address without a port")
    if ("tls_certificate" in result) != ("tls_key" in result):
        raise invalid("Configure both web.tls_certificate and web.tls_key")
    if type(result["port"]) is not int or not 1 <= result["port"] <= 65535:
        raise invalid("web.port must be an integer in 1–65535")
    for field in ("allow_insecure_http", "https_reverse_proxy"):
        if type(result[field]) is not bool:
            raise invalid(f"web.{field} must be true or false")
    if "allowed_hosts" in result:
        hosts = strings(result["allowed_hosts"], "web.allowed_hosts")
        for host in hosts:
            if parse_authority(host) is None:
                raise SettingError("configuration", "web.allowed_hosts", SETTINGS_CATALOG["hostAccess"]["invalid"])
    if "locked" in result:
        locked = []
        for key in strings(result["locked"], "web.locked"):
            if key in {"plex.sections*", "plex.sections.*"} or key_parts(key)[:2] == ("plex", "sections"):
                key = "library.libraries"
            elif not lookup(key_parts(key)):
                raise invalid("web.locked contains an unknown setting")
            if key not in locked:
                locked.append(key)
        result["locked"] = locked
    return result


@dataclass(frozen=True)
class Trigger:
    event: str
    source: str | None = None
    instance: str | None = None
    category: str | None = None
    tags: tuple = ()
    approval: str | None = None
    execution: str | None = None

    @classmethod
    def parse(cls, rule):
        if not isinstance(rule, dict) or set(rule) - {f.name for f in fields(cls)}:
            raise invalid("Unknown trigger option")
        for field in ("source", "instance", "category"):
            if field in rule and not isinstance(rule[field], str):
                raise invalid("Invalid trigger matcher")
        return cls(event=choice(rule, "event", EVENTS) or "", source=rule.get("source"),
                   instance=rule.get("instance"), category=rule.get("category"),
                   tags=strings(rule.get("tags", []), "tags"), approval=choice(rule, "approval", APPROVALS),
                   execution=choice(rule, "execution", EXECUTIONS))

    def matches(self, event, attributes):
        return (self.event == event
                and all(getattr(self, key) == attributes.get(key) for key in ("category", "source", "instance")
                        if getattr(self, key) is not None)
                and set(self.tags) <= set(attributes.get("tags", [])))


@dataclass(frozen=True)
class ScanSchedule:
    source: str
    every_seconds: int

    @classmethod
    def parse(cls, entry):
        if (not isinstance(entry, dict) or set(entry) != {"source", "every_seconds"}
                or not isinstance(entry["source"], str) or type(entry["every_seconds"]) is not int
                or not 60 <= entry["every_seconds"] <= 366 * 86400):
            raise invalid("A schedule needs a source and an interval between 60 seconds and 366 days")
        return cls(entry["source"], entry["every_seconds"])


@dataclass(frozen=True)
class Automation:
    mode: str = "plan"
    approval: str | None = None
    execution: str | None = None
    sync_downloads: bool = True
    scan_sources: tuple = ()
    scan_min_age: int = 60
    triggers: tuple = ()
    schedules: tuple[ScanSchedule, ...] = ()

    @classmethod
    def parse(cls, settings):
        """Validate automation settings; also used for partial setup proposals."""
        if not isinstance(settings, dict) or set(settings) - {f.name for f in fields(cls)}:
            raise invalid("Unknown automation option")
        if type(settings.get("sync_downloads", True)) is not bool:
            raise invalid("sync_downloads must be true or false")
        age = settings.get("scan_min_age", 60)
        if type(age) is not int or age < 0:
            raise invalid("scan_min_age must be a nonnegative integer")
        rules = settings.get("triggers", [])
        if not isinstance(rules, list) or len(rules) > 64:
            raise invalid("Expected at most 64 trigger rules")
        schedule_rows = settings.get("schedules", [])
        if not isinstance(schedule_rows, list) or len(schedule_rows) > 64:
            raise invalid("Expected at most 64 schedules")
        schedules = tuple(ScanSchedule.parse(row) for row in schedule_rows)
        if len({row.source for row in schedules}) != len(schedules):
            raise invalid("Only one schedule per source is supported")
        return cls(mode=choice(settings, "mode", MODES, "plan"), approval=choice(settings, "approval", APPROVALS),
                   execution=choice(settings, "execution", EXECUTIONS),
                   sync_downloads=settings.get("sync_downloads", True),
                   scan_sources=strings(settings.get("scan_sources", []), "scan_sources"), scan_min_age=age,
                   triggers=tuple(Trigger.parse(rule) for rule in rules), schedules=schedules)

    @property
    def default_approval(self):
        return self.approval or ("auto" if self.mode in {"managed", "autonomous"} else "manual")

    def default_execution(self, trigger):
        return self.execution or ("apply" if trigger == "legacy" else "dry_run")

    def rule(self, event, attributes):
        return next((rule for rule in self.triggers if rule.matches(event, attributes)), None)


def parse_permissions(settings, allowed=PERMISSIONS):
    if not isinstance(settings, dict) or set(settings) - set(allowed) or any(
            type(value) is not bool for value in settings.values()):
        raise invalid("Expected supported permissions with boolean values")
    return dict(settings)


def parse_destinations(rules):
    if not isinstance(rules, list) or len(rules) > 64:
        raise invalid("Expected at most 64 destination rules")
    for rule in rules:
        if (not isinstance(rule, dict) or set(rule) - {"path", "name", "source", "type", "tmdb_id"}
                or rule.get("type", "tv") not in ("movie", "tv") or not isinstance(rule.get("name", ""), str)
                or not isinstance(rule.get("source", ""), str)
                or "tmdb_id" in rule and (type(rule["tmdb_id"]) is not int or rule["tmdb_id"] < 1)):
            raise invalid("Invalid organization destination")
        relative(rule.get("path"))
    return tuple(dict(rule) for rule in rules)


def public_root(path, value):
    try:
        return absolute(value)
    except AgentError as exc:
        raise SettingError(exc.code, path, str(exc)) from None


def mapping_warnings(mappings):
    """Describe duplicates in a structurally valid list using the runtime path semantics."""
    first = {}
    warnings = []
    for index, mapping in enumerate(mappings, start=1):
        prefix = absolute(mapping["remote"])
        previous = first.setdefault(prefix, index)
        if previous != index:
            warnings.append(f"第 {previous} 行和第 {index} 行的远程路径相同，请只保留一行。")
    return warnings


def require_unique_mappings(mappings, key):
    warnings = mapping_warnings(mappings)
    if warnings:
        raise SettingError("invalid_arguments", key, warnings[0])


def validate_public(kind, settings, section=None):
    section = section or kind
    if kind == "qbittorrent":
        mappings = settings.get("mappings", [])
        if not isinstance(mappings, list) or len(mappings) > 32:
            raise SettingError("invalid_arguments", section + ".mappings", "Expected source mappings")
        for mapping in mappings:
            if (not isinstance(mapping, dict) or not {"remote", "source"} <= mapping.keys() <= {"remote", "source", "subfolder"}
                    or not isinstance(mapping["source"], str)):
                raise SettingError("invalid_arguments", section + ".mappings", "Expected remote root and a source identifier")
            public_root(section + ".mappings", mapping["remote"])
            if "subfolder" in mapping:
                relative(mapping["subfolder"], portable=False)
        if "category" in settings and not isinstance(settings["category"], str):
            raise SettingError("invalid_arguments", section + ".category", "Expected a category name")
    if "visible_root" in settings:
        public_root(section + ".visible_root", settings["visible_root"])


CONTAINER_CONFIG = Path("/config/settings/config.toml")
LEGACY_CONFIG = Path("/config/config.toml")


class Config:
    def __init__(self, filename, *, load=True):
        self.filename = Path(filename).absolute()
        if self.filename == CONTAINER_CONFIG and not self.filename.exists() and LEGACY_CONFIG.is_file():
            self.filename = LEGACY_CONFIG
        self.fingerprint, self.base = None, {}
        if load:
            file = Document.read(self.filename)
            self.fingerprint = file.fingerprint
            self.base = tomllib.loads(file.raw.decode())
        self.configure({})

    def read_base(self):
        with self.filename.open("rb") as handle:
            return tomllib.load(handle)

    def read_backup(self, marker):
        if isinstance(marker, dict):
            raw = Path(marker["backup"]).read_bytes()
            if hashlib.sha256(raw).hexdigest() != marker["sha256"]:
                raise AgentError("configuration_changed", "Migration backup checksum changed")
        else:  # Earlier markers used a fixed backup path.
            raw = (self.state / "config.toml.v0.2.bak").read_bytes()
        return tomllib.loads(raw.decode())

    def candidate(self, data):
        candidate = copy(self)
        candidate.base = data
        candidate.configure({})
        return candidate

    def effective_data(self, services, *, from_disk=False):
        data = self.read_base() if from_disk else deepcopy(self.base)
        return self.overlay(data, services)

    @staticmethod
    def overlay(data, services):
        for item in services.values():
            kind, settings = item["kind"], item["settings"]
            if kind == "qbittorrent":
                data.setdefault(kind, {})[item["name"]] = settings
            elif kind == "tmdb":
                # A connection proposal replaces only the endpoint and authentication.
                section = data.setdefault(kind, {})
                for key in ("url", "url_env", "token_file", "token_env"):
                    section.pop(key, None)
                section.update(settings)
            elif kind == "storage":
                data["sources"] = settings["sources"]
                data["library"] = {**data.get("library", {}), "path": settings["library"]}
            elif kind in {"automation", "permissions"}:
                data[kind] = {**data.get(kind, {}), **settings}
            elif kind == "mounts":
                data.setdefault("path_evidence", {})["mounts"] = settings["mounts"]
            elif kind == "libraries":
                data.setdefault("library", {}).update(settings)
                if not requires_legacy_routing(data):
                    data.pop("destinations", None)
            elif kind == "destinations":
                data[kind] = settings["rules"]
            else:
                data[kind] = settings
        return data

    def configure(self, services):
        self.data = data = self.effective_data(services)
        validate_types(data)
        validate_download_policy(data.get("download_policy", {}))

        def local(value):
            # The directory mount moved; relative storage paths in deployed files did not.
            base = LEGACY_CONFIG.parent if self.filename == CONTAINER_CONFIG else self.filename.parent
            return (base / value).absolute()

        self.roots = {key: local(value) for key, value in self.data.get("sources", {}).items()}
        library = self.data.get("library", {}).get("path")
        self.library = local(library) if library else None
        self.state = local(self.data.get("state", {}).get("path", "state"))
        self.mount_markers = self.data.get("mount_markers", {})
        if "pathspace" in data:
            self.path_space = checked("pathspace", PathSpace.configure, data["pathspace"], local)
            configured = {key: root.path for key, root in self.path_space.roots.items() if key != "library"}
            configured_library = self.path_space.roots["library"].path
            if (self.roots and self.roots != configured
                    or self.library and self.library != configured_library):
                raise AgentError("configuration", "Legacy roots conflict with the configured PathSpace")
            self.roots, self.library = configured, configured_library
            self.mount_markers = {**self.mount_markers, **{key: root.marker for key, root in self.path_space.roots.items()
                                                          if root.marker is not None}}
        else:
            roots = {**self.roots, **({"library": self.library} if self.library else {})}
            self.path_space = PathSpace(roots={key: LocalRoot(root, self.mount_markers.get(key))
                                                for key, root in roots.items()})
        if {"library", "uploads"} & self.roots.keys():
            raise AgentError("configuration", "The library and uploads identifiers are reserved")
        paths = [p.resolve() for p in [*self.roots.values(), self.library, self.state] if p is not None]
        for index, path in enumerate(paths):
            if any(path == other or path in other.parents or other in path.parents
                   for other in paths[:index]):
                raise SettingError("configuration", "library.path", "下载目录、媒体库目录和状态目录不能相同或互相包含。")
        self.uploads = checked("uploads", parse_uploads, data.get("uploads", {}))
        self.web = checked("web", parse_web, data.get("web", {}))
        self.permissions = checked("permissions", parse_permissions, data.get("permissions", {}))
        self.automation = checked("automation", Automation.parse, data.get("automation", {}))
        if any(row.source not in self.roots for row in self.automation.schedules):
            raise AgentError("configuration", "automation.schedules uses an unknown source")
        legacy_rules = checked("destinations", parse_destinations, data.get("destinations", []))
        self.layout = library_layout(data)
        self.destinations = routing_rules(self.layout)
        if legacy_rules and ("libraries" not in data.get("library", {}) or requires_legacy_routing(data)):
            self.destinations = [*legacy_rules, *self.destinations]
        self.mode = self.automation.mode
        self.link_mode = self.data.get("library", {}).get("link_mode", "symlink")
        if self.link_mode not in {"symlink", "hardlink"}:
            raise AgentError("configuration", "library.link_mode must be symlink or hardlink")
        # One metadata language for the whole library. MediaAgent uses it for TMDB lookups and
        # target names, and checks that the scraper wrote metadata in the same language.
        self.language = (self.data.get("library", {}).get("language")
                         or self.data.get("tmdb", {}).get("language") or "en-US")
        if not isinstance(self.language, str) or not re.fullmatch(r"[a-z]{2}(?:-[A-Z]{2})?", self.language):
            raise AgentError("configuration", "Library language must look like en-US or zh-CN")
        # How far filename rules are trusted before a proposal goes to the intelligence backend.
        self.verify_rules = self.data.get("recognition", {}).get("verify", "auto")
        if self.verify_rules not in {"auto", "always", "never"}:
            raise AgentError("configuration", "recognition.verify must be auto, always or never")
        storage = [sorted((key, str(path)) for key, path in self.roots.items()), str(self.library),
                   self.mount_markers]
        if "pathspace" in data:
            storage.append(data["pathspace"])
        self.storage_version = hashlib.sha256(json.dumps(storage, sort_keys=True).encode()).hexdigest()
        snapshot = [self.mode, self.permissions, self.link_mode, storage,
                    self.data.get("download_policy", {}), self.data.get("resource_source", {}),
                    self.data.get("qbittorrent", {}), self.data.get("automation", {}),
                    self.data.get("intelligence", {}).get("routing", {}),
                    self.data.get("intelligence", {}).get("reviewer"), self.data.get("destinations", [])]
        if "libraries" in data.get("library", {}):
            routes = {**self.layout, "libraries": [{k: v for k, v in row.items() if k != "plex_section"}
                                                   for row in self.layout["libraries"]]}
            if routes != library_layout({}):
                snapshot.append(routes)
        # Appended only when set, so existing deployments keep their policy version.
        for optional in (self.data.get("library", {}).get("language"), self.data.get("recognition")):
            if optional:
                snapshot.append(optional)
        self.policy_version = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
        if "sections" in data.get("plex", {}):
            data["plex"] = {k: v for k, v in data["plex"].items() if k != "sections"}
            data.setdefault("library", {}).update(self.layout)

    @property
    def seed_nfo(self):
        configured = self.data.get("library", {}).get("seed_nfo")
        return bool(self.data.get("tmm")) if configured is None else configured is True

    def validate_file(self):
        """Validate settings for publication; an old read-only mount can still run its v0.2 setup."""
        data = self.data
        validate_catalog(data)
        for key, (spec, value) in entries(data):
            if key == "anidb.local_port" and not 1 <= value <= 65535:
                raise SettingError("configuration", key, VALIDATION_MESSAGES["anidb_port"])
            if (key in {"tmm.request_timeout", "tmm.timeout", "tmm.pending_wait_minutes"} or spec.path == ("goals", "backends", "*", "timeout")) and value <= 0:
                raise SettingError("configuration", key, VALIDATION_MESSAGES["positive_timeout"])
            if spec.path[:2] == ("pricing", "overrides"):
                model_id = key_parts(key)[2]
                if not all(model_id.partition("/")[::2]) or not 0 <= value <= 1e12:
                    raise AgentError("configuration", f"{key} requires a provider/model and a nonnegative unit price")
            if spec.path[-1] in {"url", "mcp_url"}:
                checked(key, HTTP, value)
            if spec.path[-1].endswith("_env") and (not value or "=" in value or "\x00" in value):
                raise AgentError("configuration", f"{key} requires an environment variable name")
            if spec.path[:2] == ("intelligence", "fallback"):
                checked(key, strings, value, key)
            if spec.credential and spec.path[-1].endswith("_file"):
                checked(key, secret_path, value)
        for name, settings in data.get("qbittorrent", {}).items():
            section = display(("qbittorrent", name))
            checked(section, validate_public, "qbittorrent", settings, section)
        if "tmm" in data:
            checked("tmm", validate_public, "tmm", data["tmm"])
        if "plex" in data:
            checked("plex", validate_public, "plex", data["plex"])
        if "path_evidence" in data:
            checked("path_evidence.mounts", PathSpace.declared, data["path_evidence"].get("mounts", []))

    def validate_listener(self, section):
        web = section == "web"
        settings = self.web if web else self.data[section]
        if not settings:
            raise AgentError("configuration", f"{section} requires listener settings")
        bound = listener(settings, 8080 if web else 8765, "WebUI" if web else "MCP",
                         allow_insecure_http=web and self.web["allow_insecure_http"])
        if section == "mcp":
            token = checked("mcp.token", secret, settings, "token")
            checked("mcp.token", require_bearer_token, token, "MCP")
        if bound.certificate:
            try:
                ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(
                    bound.certificate, bound.key, password=lambda: b"")
            except (FileNotFoundError, PermissionError):
                return {"status": "warning", "message": f"{section} TLS certificate or key not readable here"}
            except (ValueError, OSError):
                raise AgentError("configuration", f"{section}.tls_certificate cannot load TLS certificate and key") from None
        return {"status": "ok"}

    def validate_models(self):
        settings = self.data.get("intelligence", {})
        backends = settings.get("backends", {})
        routes = settings.get("routing", {})
        fallback = settings.get("fallback", {})
        default, reviewer = settings.get("default"), settings.get("reviewer")
        references = [*routes.values(), *fallback, *(name for group in fallback.values() for name in group)]
        references.extend(name for name in (default, reviewer) if name is not None)
        if any(name not in backends for name in references):
            raise SettingError("configuration", "intelligence", "路由、备用或复核设置引用了未知后端。")
        chat = backend_selection(settings, "chat")["name"]
        if chat is not None and backends[chat].get("type") != "model_api":
            raise AgentError("configuration", "intelligence.routing.chat requires a model_api backend")
        planners = {backend_selection(settings, task)["name"] for task in ("recognition", "complex_collection")}
        if reviewer and (reviewer in planners or any(reviewer in fallback.get(n, []) for n in planners)):
            raise AgentError("configuration", "intelligence.reviewer must differ from all planners")
        # Model IDs are public usage dimensions and endpoints receive requests.
        # Neither indirect setting may consume a configured credential variable.
        public_env = {backend[key] for backend in backends.values() for key in ("model_env", "url_env") if key in backend}
        if public_env and any(spec.credential and spec.path[-1].endswith("_env") and value in public_env
                              for _, (spec, value) in entries(self.data)):
            raise SettingError("configuration", "intelligence.backends", "模型或地址不能引用凭据环境变量。")
        for name, backend in backends.items():
            location = display(("intelligence", "backends", name))
            if "preset" in backend:
                preset = MODEL_PRESETS.get(backend["preset"])
                if preset is None:
                    raise SettingError("configuration", location + ".preset", "未知模型预设。")
                if not (preset.url or backend.get("url") or backend.get("url_env")):
                    raise SettingError("configuration", location + ".url", "请填写模型服务地址。")
            if backend.get("type") != "model_api" or backend.get("provider", "openai") not in MODEL_URLS:
                raise AgentError("configuration", f"{location} requires a supported model API backend")
            if not (backend.get("model", "").strip() or backend.get("model_env")):
                raise AgentError("configuration", f"{location} requires a model or model_env")
            for field in MODEL_DEFAULTS.keys() - {"provider"}:
                if field == "max_tool_calls" and backend.get(field) == 0:
                    continue
                if field in backend and backend[field] <= 0:
                    raise AgentError("configuration", f"{location}.{field} must be positive")

    def validate_references(self):
        self.validate_models()
        for name, settings in self.data.get("qbittorrent", {}).items():
            if any(row["source"] not in self.roots for row in settings.get("mappings", [])):
                raise AgentError("configuration", f"{display(('qbittorrent', name, 'mappings'))} uses an unknown source")
        if any(source not in self.roots for source in self.automation.scan_sources):
            raise AgentError("configuration", "automation.scan_sources uses an unknown source")
        for rule in self.automation.triggers:
            if (rule.source is not None and rule.source not in self.roots or
                    rule.instance is not None and rule.instance not in self.data.get("qbittorrent", {})):
                raise AgentError("configuration", "automation.triggers uses an unknown source or downloader")
        if any("source" in rule and rule["source"] not in self.roots for rule in self.destinations):
            raise AgentError("configuration", "destinations uses an unknown source")

    def download_path_mode(self, instance):
        if self.path_space.has_view("qbit." + instance):
            return "pathspace"
        if self.data.get("qbittorrent", {}).get(instance, {}).get("mappings"):
            return "mappings"
        return None

    def require(self, permission):
        if self.mode == "consult" or self.permissions.get(permission) is not True:
            raise AgentError("permission_denied", f"Permission required: {permission}")
