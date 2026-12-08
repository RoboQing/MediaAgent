"""Configuration file loading and validation: modes, policies, automation rules and integration settings."""

import hashlib
import json
import re
import tomllib
from copy import deepcopy
from dataclasses import dataclass, fields
from pathlib import Path
from typing import NotRequired, TypedDict
from urllib.parse import urlsplit


from ..errors import AgentError as AgentError
from ..paths.validation import relative
from ..paths.pathspace import LocalRoot, PathSpace


MODES = ("consult", "plan", "managed", "autonomous")
APPROVALS = ("manual", "auto")
EXECUTIONS = ("apply", "dry_run")
EVENTS = ("manual", "download_added", "download_completed", "file_changed", "scheduled", "goal")
PERMISSIONS = ("create_links", "migrate_links", "copy_subtitles", "scrape_metadata", "refresh_plex",
               "submit_downloads", "auto_execute_tasks")
# Permissions an operator may grant through a reviewed setup proposal. Migration and download
# submission stay in the configuration file.
PROPOSABLE_PERMISSIONS = ("create_links", "copy_subtitles", "scrape_metadata", "refresh_plex", "auto_execute_tasks")


def invalid(message):
    return AgentError("invalid_arguments", message)


def choice(settings, field, allowed, default=None):
    value = settings.get(field, default)
    if value is not None and value not in allowed:
        raise invalid(f"Unknown {field}: {value!r}")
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


class WebSettings(TypedDict):
    bind: str
    port: int
    allow_insecure_http: bool
    tls_certificate: NotRequired[str]
    tls_key: NotRequired[str]
    allowed_hosts: NotRequired[list[str]]


def parse_web(settings) -> WebSettings:
    if not isinstance(settings, dict) or set(settings) - WebSettings.__annotations__.keys():
        raise invalid("Unknown web option")
    result: WebSettings = {"bind": "127.0.0.1", "port": 8080, "allow_insecure_http": False, **settings}
    for field in ("bind", "tls_certificate", "tls_key"):
        if field in result and (not isinstance(result[field], str) or not result[field].strip()):
            raise invalid(f"web.{field} must be a nonempty string")
    if ("tls_certificate" in result) != ("tls_key" in result):
        raise invalid("Configure both web.tls_certificate and web.tls_key")
    if type(result["port"]) is not int or not 1 <= result["port"] <= 65535:
        raise invalid("web.port must be an integer in 1–65535")
    if type(result["allow_insecure_http"]) is not bool:
        raise invalid("web.allow_insecure_http must be true or false")
    if "allowed_hosts" in result:
        hosts = strings(result["allowed_hosts"], "web.allowed_hosts")
        for host in hosts:
            if not re.fullmatch(r"(?:[A-Za-z0-9.-]+|\[[0-9a-fA-F:]+\])(?::[0-9]+)?", host):
                raise invalid("web.allowed_hosts needs exact hostnames with optional ports")
            try:
                urlsplit("//" + host).port
            except ValueError as exc:
                raise invalid("Invalid web.allowed_hosts address or port") from exc
        if not hosts:
            raise invalid("web.allowed_hosts cannot be empty")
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
                or entry["every_seconds"] < 60):
            raise invalid("A schedule needs a source and an interval of at least 60 seconds")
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


class Config:
    def __init__(self, filename):
        self.filename = Path(filename).absolute()
        self.base = self.read_base()
        self.configure({})

    def read_base(self):
        with self.filename.open("rb") as handle:
            return tomllib.load(handle)

    def effective_data(self, services, *, from_disk=False):
        data = self.read_base() if from_disk else deepcopy(self.base)
        for item in services.values():
            kind, settings = item["kind"], item["settings"]
            if kind == "qbittorrent":
                data.setdefault(kind, {})[item["name"]] = settings
            elif kind == "storage":
                data["sources"] = settings["sources"]
                data["library"] = {**data.get("library", {}), "path": settings["library"]}
            elif kind in {"automation", "permissions"}:
                data[kind] = {**data.get(kind, {}), **settings}
            elif kind == "destinations":
                data[kind] = settings["rules"]
            else:
                data[kind] = settings
        return data

    def configure(self, services):
        self.data = data = self.effective_data(services)

        def local(value):
            return (self.filename.parent / value).absolute()

        self.roots = {key: local(value) for key, value in self.data.get("sources", {}).items()}
        library = self.data.get("library", {}).get("path")
        self.library = local(library) if library else None
        self.state = local(self.data.get("state", {}).get("path", "state"))
        self.mount_markers = self.data.get("mount_markers", {})
        if "pathspace" in data:
            self.path_space = PathSpace.configure(data["pathspace"], local)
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
                raise AgentError("configuration", "Source, library and state roots must be disjoint")
        try:
            self.uploads = parse_uploads(data.get("uploads", {}))
            self.web = parse_web(data.get("web", {}))
            self.permissions = parse_permissions(self.data.get("permissions", {}))
            self.automation = Automation.parse(self.data.get("automation", {}))
            if any(row.source not in self.roots for row in self.automation.schedules):
                raise invalid("A schedule uses an unknown source")
            self.destinations = parse_destinations(self.data.get("destinations", []))
        except AgentError as exc:
            raise AgentError("configuration", str(exc)) from exc
        self.mode = self.automation.mode
        self.link_mode = self.data.get("library", {}).get("link_mode", "symlink")
        if self.link_mode not in {"symlink", "hardlink"}:
            raise AgentError("configuration", "Unknown link mode")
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
        # Appended only when set, so existing deployments keep their policy version.
        for optional in (self.data.get("library", {}).get("language"), self.data.get("recognition")):
            if optional:
                snapshot.append(optional)
        self.policy_version = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()

    def require(self, permission):
        if self.mode == "consult" or self.permissions.get(permission) is not True:
            raise AgentError("permission_denied", f"Permission required: {permission}")
