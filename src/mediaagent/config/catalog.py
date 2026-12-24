"""Settings exposed by the application. A star matches one TOML key (including a quoted key)."""

import json
import sys
import re
import tomllib
from dataclasses import dataclass

from ..errors import AgentError
from ..i18n import CatalogSection, msg
from ..integrations.http import HTTP


SETTINGS_CATALOG = CatalogSection()
VALIDATION_MESSAGES = CatalogSection("validationMessages")
LIBRARY_MESSAGES = CatalogSection("libraryMessages")


DEPLOYMENT = frozenset({"state", "web", "mcp", "goal_mcp", "goals", "pathspace"})
PERMISSIONS = ("create_links", "migrate_links", "copy_files", "move_files", "organize_in_place", "copy_subtitles", "scrape_metadata", "refresh_plex",
               "submit_downloads", "auto_execute_tasks")
HIGH_RISK = {"migrate_links", "move_files", "organize_in_place", "submit_downloads", "auto_execute_tasks"}


@dataclass(frozen=True)
class Setting:
    path: tuple
    kind: type
    tier: str
    deployment: bool
    credential: bool

    def tier_for(self, audience):
        if self.path[0] == "plugins" and audience not in {"operator", "web"}:
            return "read_only"
        if audience != "operator" and self.path[-1].endswith("_env") and not self.credential:
            return "read_only"
        if self.tier == "verified":
            return "confirm" if audience in {"operator", "web"} else "propose_only"
        return self.tier

    def owning_table(self, path):
        """Group fixed settings under their root and named objects under their instance."""
        if path[0] == "preferences":
            return display(path)  # Each list has its own editor and revision checks.
        parent = self.path[:-1]
        depth = max((i + 1 for i, part in enumerate(parent) if part == "*"),
                    default=len(parent) if self.path[-1] == "*" else 1)
        return display(path[:depth])

    @property
    def restart(self):
        return self.deployment


TMM_PENDING_MINUTES = 10
MODEL_DEFAULTS = {"provider": "openai", "context_chars": 16000, "request_timeout": 30, "max_tokens": 1500,
                  "deadline": 120, "max_tool_calls": 12, "max_turns": 6}
CHAT_DEFAULTS = {"max_turns": 10, "max_tool_calls": 24}
MODEL_URLS = {"openai": "https://api.openai.com/v1", "ollama": "http://localhost:11434/v1",
              "anthropic": "https://api.anthropic.com/v1"}


@dataclass(frozen=True)
class ModelPreset:
    id: str
    provider: str
    url: str | None
    list_path: str | None = "/models"


MODEL_PRESETS = {p.id: p for p in (
    ModelPreset("openai", "openai", MODEL_URLS["openai"]),
    ModelPreset("anthropic", "anthropic", MODEL_URLS["anthropic"]),
    ModelPreset("deepseek", "openai", "https://api.deepseek.com"),
    ModelPreset("openrouter", "openai", "https://openrouter.ai/api/v1"),
    ModelPreset("siliconflow", "openai", "https://api.siliconflow.cn/v1"),
    ModelPreset("dashscope", "openai", "https://dashscope.aliyuncs.com/compatible-mode/v1", "/api/v1/models"),
    ModelPreset("moonshot", "openai", "https://api.moonshot.cn/v1"),
    ModelPreset("zhipu", "openai", "https://open.bigmodel.cn/api/paas/v4", None),
    ModelPreset("ollama", "ollama", "http://host.docker.internal:11434/v1"),
    ModelPreset("custom", "openai", None),
)}


def backend_selection(intelligence, task):
    """Resolve a task route and retain its source for status and setup."""
    route = intelligence.get("routing", {}).get(task)
    if route:
        return {"name": route, "source": "route"}
    if default := intelligence.get("default"):
        return {"name": default, "source": "default"}
    backends = intelligence.get("backends", {})
    if len(backends) == 1:
        name, backend = next(iter(backends.items()))
        if backend.get("type") == "model_api":
            return {"name": name, "source": "only_backend"}
    return {"name": None, "source": None}


def model_provider(settings):
    if "url" in settings or "url_env" in settings:
        return settings.get("provider", MODEL_DEFAULTS["provider"])
    preset = MODEL_PRESETS.get(settings.get("preset"))
    return settings.get("provider", preset.provider if preset else MODEL_DEFAULTS["provider"])


def default_model_url(settings):
    if "preset" in settings:
        preset = MODEL_PRESETS.get(settings["preset"])
        if preset is None:
            raise AgentError("configuration", msg("invalid_preset"))
        return preset.url
    return MODEL_URLS.get(model_provider(settings))


CATALOG = {}


def register(section, names, kind=str, tier="direct", *, credential=False, deployment=None):
    for name in names.split():
        path = tuple(filter(None, (section + "." + name).split(".")))
        is_deployment = path[0] in DEPLOYMENT if deployment is None else deployment
        access = "read_only" if is_deployment else tier
        CATALOG[path] = Setting(path, kind, access, is_deployment, credential)


def credentials(section, names):
    for name in names.split():
        register(section, f"{name}_file {name}_env", tier="confirm", credential=True)


register("state", "path")
register("ui", "language")
register("preferences", "ignore corrections categories", list)
register("preferences", "movie tv")
register("plugins", "installed filters", list, "confirm")
register("plugins", "catalog", str, "confirm")
for listener in ("web", "mcp", "goal_mcp"):
    register(listener, "bind tls_certificate tls_key")
    register(listener, "port", int)
register("web", "allowed_hosts", list, tier="confirm", deployment=False)
register("web", "https_reverse_proxy", bool, tier="confirm", deployment=False)
register("web", "allow_insecure_http", bool)
register("web", "locked", list)
for listener in ("mcp", "goal_mcp"):
    register(listener, "allowed_origins allowed_hosts", list)
credentials("mcp", "token")
register("goals", "default mcp_url")
register("goals.backends.*", "url")
register("goals.backends.*", "timeout", int)
credentials("goals.backends.*", "key")
register("pathspace.storages.*", "physical local")
register("pathspace.storages.*.views.*", "visible path")
register("pathspace.roots.*", "path marker storage")
# Administrators verify these writes directly. Other interfaces use reviewed proposals.
register("sources", "*", tier="verified")
register("mount_markers", "*", tier="verified")
register("library", "path", tier="verified")
register("library", "libraries exceptions", list)
register("library.defaults", "movie tv")
register("library", "language link_mode metadata")
register("library", "seed_nfo", bool)
register("recognition", "verify")
register("anidb", "enabled", bool, tier="confirm")
register("anidb", "local_port", int)
credentials("anidb", "username password api_key")
register("uploads", "max_file_bytes max_total_bytes retention_days", int)
register("automation", "mode execution approval")
register("automation", "triggers schedules scan_sources", list)
register("automation", "sync_downloads", bool)
register("automation", "scan_min_age", int)
for name in PERMISSIONS:
    register("permissions", name, bool, "confirm" if name in HIGH_RISK else "direct")
register("", "destinations", list)
register("path_evidence", "mounts", list)
register("download_policy", "instance save_path")
register("download_policy", "qualities", list)
register("download_policy", "max_bytes reserve_bytes", int)
register("download_policy", "timeout_hours", float)
for section in ("qbittorrent.*", "tmm", "plex"):
    # Changing the destination of live credentials goes through endpoint-aware staging.
    register(section, "url url_env", tier="verified")
register("qbittorrent.*", "type", tier="verified")
register("plex", "type", tier="verified")
register("qbittorrent.*", "category")
register("qbittorrent.*", "mappings", list)
credentials("qbittorrent.*", "username password")
register("tmm", "visible_root")
register("tmm", "executable", tier="read_only")
register("tmm", "request_timeout timeout", float)
register("tmm", "pending_wait_minutes", int)
credentials("tmm", "key")
register("plex", "visible_root")
credentials("plex", "token")
for section in ("tmdb", "resource_source"):
    register(section, "url url_env", tier="verified")
    credentials(section, "token")
register("tmdb", "language")
register("tmdb", "include_adult", bool)
register("pricing", "fetch", bool)
register("pricing.overrides.*", "input output cache_read cache_write", float)
register("intelligence", "default reviewer")
register("intelligence.routing", "*")
register("intelligence.fallback", "*", list)
register("intelligence.backends.*", "type provider preset model model_env url url_env")
register("intelligence.backends.*", "context_chars max_tokens max_turns max_tool_calls", int)
register("intelligence.backends.*", "request_timeout deadline", float)
credentials("intelligence.backends.*", "key")


def display(path):
    return ".".join(key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else json.dumps(key, ensure_ascii=False)
                    for key in path)


def key_parts(key):
    try:
        if not isinstance(key, str) or not key or any(c in key for c in "\r\n"):
            raise ValueError
        node = tomllib.loads(key + " = 0")
        parts = []
        while isinstance(node, dict) and len(node) == 1:
            part, node = next(iter(node.items()))
            parts.append(part)
        if type(node) != int or node != 0:
            raise ValueError
        return tuple(parts)
    except ValueError:
        raise AgentError("invalid_arguments", msg("config_setting_path")) from None


def lookup(path):
    return next((entry for pattern, entry in CATALOG.items() if len(path) == len(pattern)
                 and all(a == "*" or a == b for a, b in zip(pattern, path))), None)


# Where the WebUI shows each setting, so chat can name settings the way the settings pages do.
# The settings pages import the same page names, field labels and sections from this catalog.
SETTINGS_PAGES = CatalogSection("settingsPages")
SETTINGS_SECTIONS = {page: tuple(prefixes) for page, prefixes in SETTINGS_CATALOG["sections"].items()}
FIELD_LABELS = CatalogSection("fieldLabels")


def setting_page(key):
    matches = ((len(prefix), page) for page, prefixes in SETTINGS_SECTIONS.items()
               for prefix in prefixes if key == prefix or key.startswith(prefix + "."))
    return max(matches, key=lambda match: match[0], default=(0, None))[1]


def setting_label(key):
    """Name a displayed setting key as 「设置 → page → field」, or None when no settings page shows it."""
    page = setting_page(key) if isinstance(key, str) else None
    if page is None:
        return None
    field = key.split(".")[-1]
    if key.startswith("intelligence.fallback."):
        caption = FIELD_LABELS["fallback"] + " · " + key.removeprefix("intelligence.fallback.")
    elif key.startswith(("sources.", "mount_markers.")):
        group, _, name = key.partition(".")
        caption = FIELD_LABELS[group] + " · " + name
    else:
        caption = FIELD_LABELS.get(key) or FIELD_LABELS.get(field) or FIELD_LABELS.get(field + "_file") or field
    root = msg("settings_title")
    return f"{root} → {SETTINGS_PAGES[page]} → {caption}"


def entries(data, *, missing=False):
    """Expand named instances and include absent, fixed keys for the settings display."""
    for pattern, spec in CATALOG.items():
        for path, value in expand_path(data, pattern, missing=missing):
            yield display(path), (spec, value)


def visible_entries(data, *, missing=False):
    # Legacy mounts can contain URLs that older Config versions accepted but adapters refused.
    for key, (spec, value) in entries(data, missing=missing):
        if value is not None and spec.path[-1] in {"url", "mcp_url"}:
            try:
                HTTP(value)
            except (AgentError, ValueError, TypeError):
                value = None
        yield key, (spec, value)


def validate_catalog(data):
    # A raw credential beside an otherwise valid reference must never be republished.
    for pattern, spec in CATALOG.items():
        if spec.credential and pattern[-1].endswith("_file"):
            raw = (*pattern[:-1], pattern[-1].removesuffix("_file"))
            for path, _ in expand_path(data, raw):
                raise AgentError("configuration", msg("config_credential_reference", field=display(path)))


def validate_types(data):
    for key, (spec, value) in entries(data):
        if spec.kind is float and type(value) in (int, float):
            if not -sys.float_info.max <= value <= sys.float_info.max:
                raise AgentError("configuration", msg("config_finite_number", field=key))
            continue
        if isinstance(value, list):
            try:
                json.dumps(value, allow_nan=False)
            except (TypeError, ValueError):
                raise AgentError("configuration", msg("config_array_value", field=key)) from None
        if type(value) is not spec.kind:
            error = AgentError("configuration", msg("config_field_type", field=key, kind=spec.kind.__name__))
            error.location = key
            raise error


def expand_path(node, pattern, path=(), *, missing=False):
    if not pattern:
        yield path, node
        return
    if node is not None and not isinstance(node, dict):
        raise AgentError("configuration", msg("config_table", field=display(path)))
    table = node or {}
    head, *tail = pattern
    for key in table if head == "*" else (head,):
        if key in table or missing:
            yield from expand_path(table.get(key), tail, (*path, key), missing=missing)
