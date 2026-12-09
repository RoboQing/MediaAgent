"""Settings exposed by the application. A star matches one TOML key (including a quoted key)."""

import json
import sys
import re
import tomllib
from dataclasses import dataclass

from ..errors import AgentError
from ..integrations.http import HTTP


DEPLOYMENT = frozenset({"state", "web", "mcp", "goal_mcp", "goals", "pathspace"})
PERMISSIONS = ("create_links", "migrate_links", "copy_subtitles", "scrape_metadata", "refresh_plex",
               "submit_downloads", "auto_execute_tasks")
HIGH_RISK = {"migrate_links", "submit_downloads", "auto_execute_tasks"}


@dataclass(frozen=True)
class Setting:
    path: tuple
    kind: type
    tier: str
    deployment: bool
    credential: bool

    def tier_for(self, audience):
        if audience != "operator" and self.path[-1].endswith("_env") and not self.credential:
            return "read_only"
        if self.tier == "verified":
            return "confirm" if audience in {"operator", "web"} else "propose_only"
        return self.tier

    @property
    def restart(self):
        return self.deployment


MODEL_DEFAULTS = {"provider": "openai", "context_chars": 16000, "request_timeout": 30, "max_tokens": 1500,
                  "deadline": 120, "max_tool_calls": 12, "max_turns": 6}
CHAT_DEFAULTS = {"max_turns": 10, "max_tool_calls": 24}
MODEL_URLS = {"openai": "https://api.openai.com/v1", "ollama": "http://localhost:11434/v1",
              "anthropic": "https://api.anthropic.com/v1"}


@dataclass(frozen=True)
class ModelPreset:
    id: str
    display_name: str
    provider: str
    url: str | None
    list_path: str | None = "/models"


MODEL_PRESETS = {p.id: p for p in (
    ModelPreset("openai", "OpenAI", "openai", MODEL_URLS["openai"]),
    ModelPreset("anthropic", "Anthropic", "anthropic", MODEL_URLS["anthropic"]),
    ModelPreset("deepseek", "DeepSeek", "openai", "https://api.deepseek.com"),
    ModelPreset("openrouter", "OpenRouter", "openai", "https://openrouter.ai/api/v1"),
    ModelPreset("siliconflow", "硅基流动", "openai", "https://api.siliconflow.cn/v1"),
    ModelPreset("dashscope", "阿里云百炼（通义）", "openai", "https://dashscope.aliyuncs.com/compatible-mode/v1", "/api/v1/models"),
    ModelPreset("moonshot", "Kimi（Moonshot）", "openai", "https://api.moonshot.cn/v1"),
    ModelPreset("zhipu", "智谱", "openai", "https://open.bigmodel.cn/api/paas/v4", None),
    ModelPreset("ollama", "Ollama", "ollama", "http://host.docker.internal:11434/v1"),
    ModelPreset("custom", "自定义（OpenAI 兼容）", "openai", None),
)}

CATALOG = {}


def register(section, names, kind=str, tier="direct", *, credential=False):
    for name in names.split():
        path = tuple(filter(None, (section + "." + name).split(".")))
        deployment = path[0] in DEPLOYMENT
        access = "read_only" if deployment else tier
        CATALOG[path] = Setting(path, kind, access, deployment, credential)


def credentials(section, names):
    for name in names.split():
        register(section, f"{name}_file {name}_env", tier="confirm", credential=True)


register("state", "path")
for listener in ("web", "mcp", "goal_mcp"):
    register(listener, "bind tls_certificate tls_key")
    register(listener, "port", int)
    register(listener, "allowed_hosts", list)
register("web", "allow_insecure_http", bool)
register("web", "locked", list)
for listener in ("mcp", "goal_mcp"):
    register(listener, "allowed_origins", list)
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
register("library", "language link_mode")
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
register("qbittorrent.*", "category")
register("qbittorrent.*", "mappings", list)
credentials("qbittorrent.*", "username password")
register("tmm", "visible_root")
register("tmm", "executable", tier="read_only")
register("tmm", "request_timeout timeout", float)
credentials("tmm", "key")
register("plex", "visible_root")
register("plex.sections", "tv movie", int)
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
        raise AgentError("invalid_arguments", "Expected a TOML setting path") from None


def lookup(path):
    return next((entry for pattern, entry in CATALOG.items() if len(path) == len(pattern)
                 and all(a == "*" or a == b for a, b in zip(pattern, path))), None)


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
                raise AgentError("configuration", f"{display(path)} requires a file or environment reference")


def validate_types(data):
    for key, (spec, value) in entries(data):
        if spec.kind is float and type(value) in (int, float):
            if not -sys.float_info.max <= value <= sys.float_info.max:
                raise AgentError("configuration", f"{key} requires a finite number")
            continue
        if isinstance(value, list):
            try:
                json.dumps(value, allow_nan=False)
            except (TypeError, ValueError):
                raise AgentError("configuration", f"{key} contains an unsupported array value") from None
        if type(value) is not spec.kind:
            error = AgentError("configuration", f"{key} requires {spec.kind.__name__}")
            error.location = key
            raise error


def expand_path(node, pattern, path=(), *, missing=False):
    if not pattern:
        yield path, node
        return
    if node is not None and not isinstance(node, dict):
        raise AgentError("configuration", f"{display(path)} requires a table")
    table = node or {}
    head, *tail = pattern
    for key in table if head == "*" else (head,):
        if key in table or missing:
            yield from expand_path(table.get(key), tail, (*path, key), missing=missing)
