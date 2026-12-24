"""Versioned, data-only extensions. Each kind is bound to a host-owned operation."""

import hashlib
import json
from pathlib import Path
import re

from ..errors import AgentError, SettingError
from ..i18n import msg
from ..integrations.resources import load_catalog, validate_catalog_plugin
from .preferences import validate_ignore_rules


API = 1
MAX_BYTES = 16 * 1024
MAX_INSTALLED = 24
BUNDLED = ("mediaagent.catalog", "mediaagent.bonus")
ID = re.compile(r"[a-z][a-z0-9-]{0,30}(?:\.[a-z][a-z0-9-]{0,30}){1,3}")
VERSION = re.compile(r"(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}", re.ASCII)


def encoded(manifest):
    try:
        data = json.dumps(manifest, allow_nan=False, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    except (TypeError, ValueError, RecursionError):
        raise AgentError("invalid_arguments", msg("plugin_invalid")) from None
    if len(data) > MAX_BYTES:
        raise AgentError("invalid_arguments", msg("plugin_size"))
    return data


def digest(manifest):
    return hashlib.sha256(encoded(manifest)).hexdigest()


def validate_manifest(value):
    encoded(value)
    if not isinstance(value, dict) or set(value) != {"api", "id", "name", "version", "kind", "contributes"}:
        raise AgentError("invalid_arguments", msg("plugin_invalid"))
    if type(value["api"]) is not int or value["api"] != API:
        raise AgentError("invalid_arguments", msg("plugin_api"))
    name, key, version = value["name"], value["id"], value["version"]
    if (not isinstance(key, str) or not ID.fullmatch(key) or len(key) > 72
            or not isinstance(name, str) or not 1 <= len(name) <= 80 or name != name.strip()
            or not name.isprintable() or any(char in name for char in "<>")
            or not isinstance(version, str) or not VERSION.fullmatch(version)
            or not isinstance(value["contributes"], dict)):
        raise AgentError("invalid_arguments", msg("plugin_invalid"))
    spec = value["contributes"]
    if value["kind"] == "catalog":
        validate_catalog_plugin(spec)
    elif value["kind"] == "ignore":
        rules = spec.get("rules")
        if (set(spec) != {"rules"} or not isinstance(rules, list) or not 1 <= len(rules) <= 32
                or any(not isinstance(row, dict) or set(row) != {"kind", "value"}
                       or row["kind"] not in ("folder", "suffix") for row in rules)):
            raise AgentError("invalid_arguments", msg("plugin_invalid"))
        validate_ignore_rules(rules, {})
    else:
        raise AgentError("invalid_arguments", msg("plugin_kind"))
    return value


class Plugins:
    def __init__(self, settings):
        if not isinstance(settings, dict):
            raise SettingError("configuration", "plugins.installed", msg("plugin_invalid"))
        bonus = Path(__file__).parents[1] / "integrations/plugins/bonus.json"
        try:
            bundled = (load_catalog(), json.loads(bonus.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            raise AgentError("configuration", msg("plugin_invalid")) from None
        self.packages = {}
        for plugin in bundled:
            self.packages[validate_manifest(plugin)["id"]] = plugin
        if tuple(self.packages) != BUNDLED:
            raise AgentError("configuration", msg("plugin_invalid"))
        self.installed = settings.get("installed", [])
        if not isinstance(self.installed, list) or len(self.installed) > MAX_INSTALLED:
            raise SettingError("configuration", "plugins.installed", msg("plugin_limit"))
        for manifest in self.installed:
            key = validate_manifest(manifest)["id"]
            if key.startswith("mediaagent.") or key in self.packages:
                raise SettingError("configuration", "plugins.installed", msg("plugin_duplicate"))
            self.packages[key] = manifest
        self.catalog = settings.get("catalog", "mediaagent.catalog")
        self.filters = settings.get("filters", [])
        if (not isinstance(self.catalog, str)
                or self.catalog != "off" and self.packages.get(self.catalog, {}).get("kind") != "catalog"):
            raise SettingError("configuration", "plugins.catalog", msg("plugin_missing"))
        if (not isinstance(self.filters, list)
                or any(not isinstance(key, str) or self.packages.get(key, {}).get("kind") != "ignore"
                       for key in self.filters) or len(set(self.filters)) != len(self.filters)):
            raise SettingError("configuration", "plugins.filters", msg("plugin_missing"))

    def describe(self, manifest):
        key = manifest["id"]
        return {**manifest, "enabled": key == self.catalog or key in self.filters,
                "bundled": key in BUNDLED, "digest": digest(manifest)}
