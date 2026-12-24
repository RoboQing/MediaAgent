"""Authorized resource catalogs. A plugin selects only relative GET routes and field names."""

from copy import deepcopy
import json
from pathlib import Path
import re

from ..errors import AgentError
from ..i18n import msg
from .http import HTTP, contains_secret, endpoint, secret


def load_catalog():
    try:
        return json.loads(Path(__file__).with_name("plugins").joinpath("catalog.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise AgentError("configuration", msg("plugin_invalid")) from None


def validate_catalog_plugin(contributes):
    """Accept literal names. Only an item route may end in a single /{id} segment."""
    invalid = AgentError("invalid_arguments", msg("plugin_invalid"))

    def names(values):
        if not all(isinstance(name, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", name)
                   for name in values):
            raise invalid

    def route(path):
        if not isinstance(path, str) or len(path) > 256 or not re.fullmatch(r"(/[A-Za-z0-9_-]{1,64}){1,8}", path):
            raise invalid

    if not isinstance(contributes, dict) or set(contributes) != {"search", "item", "fields"}:
        raise invalid
    search, item, fields = (contributes[key] for key in ("search", "item", "fields"))
    if not isinstance(search, dict) or set(search) != {"path", "query", "limit", "items"}:
        raise invalid
    route(search["path"])
    names((search["query"], search["limit"], search["items"]))
    if search["query"].casefold() == search["limit"].casefold():
        raise invalid
    if not isinstance(item, dict) or not isinstance(item.get("path"), str):
        raise invalid
    if set(item) == {"path", "id"}:
        route(item["path"])
        names((item["id"],))
    elif set(item) == {"path"} and item["path"].endswith("/{id}"):
        route(item["path"].removesuffix("/{id}"))
    else:
        raise invalid
    if not isinstance(fields, dict) or set(fields) != {"id", "title", "size", "quality", "magnet"}:
        raise invalid
    names(fields.values())
    used = {field.casefold() for field in fields.values()}
    if (len(used) != len(fields) or "authorized" in used
            or any(name.casefold() in fields and name.casefold() != key for key, name in fields.items())):
        raise invalid


def catalog_settings(settings, plugin):
    if plugin is None:
        raise AgentError("configuration", msg("plugin_disabled"))
    return {**settings, "_plugin": deepcopy(plugin)}


def check_resource_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", value):
        raise AgentError("invalid_arguments", msg("app_resource_id"))


def resource_object(value):
    if not isinstance(value, dict):
        raise AgentError("remote_error", msg("provider_resource"))
    return value


class HTTPResourceSource:
    """The endpoint, credentials and authorization decision are never taken from a plugin."""

    def __init__(self, settings):
        plugin = settings["_plugin"] if "_plugin" in settings else load_catalog()
        if plugin is None:
            raise AgentError("configuration", msg("plugin_disabled"))
        self.routes = deepcopy(plugin.get("contributes")) if isinstance(plugin, dict) else None
        validate_catalog_plugin(self.routes)
        token = settings.get("token_env") or settings.get("token_file")
        self.token = secret(settings, "token") if token else None
        self.headers = {"Authorization": f"Bearer {self.token}"} if token else {}
        self.http = HTTP(endpoint(settings))

    def _fields(self, raw, *, detail=False):
        row = resource_object(raw)
        mapped = {}
        for key, name in self.routes["fields"].items():
            if name not in row or key == "magnet" and not detail:
                continue
            value = row[name]
            expected = int if key == "size" else str
            if type(value) is not expected or self.token and expected is str and contains_secret(value, (self.token,)):
                raise AgentError("remote_error", msg("provider_resource"))
            mapped[key] = value
        if detail:
            # A listing, another true flag or a plugin constant cannot authorize a download.
            mapped["authorized"] = row.get("authorized") is True
        return mapped

    def search(self, query, limit):
        route = self.routes["search"]
        params = {route["query"]: query, route["limit"]: limit}
        result = resource_object(self.http.json(route["path"], query=params, headers=self.headers))
        items = result.get(route["items"])
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise AgentError("remote_error", msg("provider_resource"))
        return {"items": [self._fields(row) for row in items[:limit]]}

    def item(self, resource_id):
        check_resource_id(resource_id)
        route = self.routes["item"]
        params = {route["id"]: resource_id} if "id" in route else None
        path = route["path"].replace("{id}", resource_id)
        return self._fields(self.http.json(path, query=params, headers=self.headers), detail=True)
