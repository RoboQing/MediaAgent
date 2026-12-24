"""Plugin lifecycle. Every mutation uses the same locked, audited settings writer."""

import json
from pathlib import Path

from ..capabilities import capability
from ..config.plugins import API, BUNDLED, MAX_BYTES, MAX_INSTALLED, validate_manifest
from ..errors import AgentError
from ..i18n import msg


def read_plugin(filename):
    with Path(filename).open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise AgentError("invalid_arguments", msg("plugin_size"))
    try:
        plugin = json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise AgentError("invalid_arguments", msg("plugin_invalid")) from None
    if not isinstance(plugin, dict):
        raise AgentError("invalid_arguments", msg("plugin_invalid"))
    return plugin


def inventory(config):
    plugins = config.plugins
    return {"api": API, "revision": config.fingerprint[2],
            "plugins": [plugins.describe(item) for item in plugins.packages.values()]}


def preview(config, manifest):
    key = validate_manifest(manifest)["id"]
    plugins = config.plugins
    current = plugins.packages.get(key)
    if current == manifest:
        action = "unchanged"
    elif key.startswith("mediaagent."):
        raise AgentError("invalid_arguments", msg("plugin_builtin"))
    elif current:
        def version(item):
            return tuple(map(int, item["version"].split(".")))

        if current["kind"] != manifest["kind"] or version(manifest) <= version(current):
            raise AgentError("invalid_arguments", msg("plugin_version"))
        action = "update"
    else:
        if len(plugins.installed) >= MAX_INSTALLED:
            raise AgentError("invalid_arguments", msg("plugin_limit"))
        action = "install"
    plugin = plugins.describe(manifest)
    if action != "unchanged":
        plugin["enabled"] = False
    return {"revision": config.fingerprint[2], "action": action, "plugin": plugin, "digest": plugin["digest"]}


class PluginService:
    @capability("read")
    def list_plugins(self):
        """List bundled and custom plugins, their contents and activation state."""
        return inventory(self.config)

    @capability("read")
    def preview_plugin(self, manifest: dict):
        """Validate and fingerprint a plugin without storing it or contacting a provider."""
        return preview(self.config, manifest)

    @capability("mutate", confirmation="by_setting_tier")
    def change_plugin(self, action: str, expected_revision: str, plugin_id: str,
                      manifest: dict | None = None, expected_digest: str | None = None):
        """Install, update, enable, disable or remove a reviewed plugin."""
        config = self.config
        if not isinstance(expected_revision, str) or expected_revision != config.fingerprint[2]:
            raise AgentError("configuration_changed", msg("plugin_changed"))
        plugins = config.plugins
        current = plugins.packages.get(plugin_id)
        changes = {}
        if action in ("install", "update"):
            reviewed = preview(config, manifest)
            if (reviewed["action"] != action or reviewed["digest"] != expected_digest
                    or plugin_id != manifest["id"]):
                raise AgentError("configuration_changed", msg("plugin_changed"))
            changes["plugins.installed"] = (
                [manifest if item["id"] == plugin_id else item for item in plugins.installed]
                if current else [*plugins.installed, manifest])
        elif action not in ("enable", "disable", "remove") or manifest is not None or expected_digest is not None:
            raise AgentError("invalid_arguments", msg("plugin_invalid"))
        elif not current:
            raise AgentError("invalid_arguments", msg("plugin_missing"))
        elif action == "remove":
            if plugin_id in BUNDLED:
                raise AgentError("invalid_arguments", msg("plugin_builtin"))
            changes["plugins.installed"] = [item for item in plugins.installed if item["id"] != plugin_id]

        # Replacing an active plugin never grants its previous permissions to new content.
        if action == "enable":
            if current["kind"] == "catalog":
                changes["plugins.catalog"] = plugin_id
            elif plugin_id not in plugins.filters:
                changes["plugins.filters"] = [*plugins.filters, plugin_id]
        elif plugins.catalog == plugin_id:
            changes["plugins.catalog"] = "off"
        elif plugin_id in plugins.filters:
            changes["plugins.filters"] = [key for key in plugins.filters if key != plugin_id]
        if changes:
            self.save_settings(changes, expected_revision=expected_revision)
        return inventory(self.settings_file.config)
