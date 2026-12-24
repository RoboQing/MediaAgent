"""Single declaration of every capability MediaAgent exposes.

Each capability is a service method marked with @capability. Its argument schema comes from the
method signature, refined by the decorator. The audiences decide where it is offered:

  operator  local CLI (included by default)
  web       the WebUI (included unless the capability sets web=False)
  mcp       MCP clients, including harness sessions
  chat      the operator assistant
  planner   identification backends resolving a collection
  goal      proposals bound to an authenticated harness session

The effect classifies what a call can do: read, propose (records a plan, proposal or job), or
mutate (changes files, external services or applied configuration).

The web audience is derived: every operator capability is offered on the WebUI except internal scheduling
and Goal session capabilities, which opt out with web=False. New capabilities are therefore on the web
unless they say otherwise. Web-only session management opts out of the operator audience.
"""

import inspect
import types
import typing
from dataclasses import dataclass, field

from .i18n import msg
from .domain import PLEX_SECTION_ID
from .errors import AgentError

AUDIENCES = {"operator", "web", "mcp", "chat", "planner", "goal"}
EFFECTS = {"read", "propose", "mutate"}

# Shared parameter schemas
STRING, INTEGER, BOOLEAN = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}
TMDB_ID = {"minimum": 1}
PAGE_100 = {"minimum": 1, "maximum": 100}
OFFSET = {"minimum": 0}
REF = {"type": "object", "properties": {"root": STRING, "path": STRING},
       "required": ["root", "path"], "additionalProperties": False}
REFS = {"items": REF}
SUBTITLE_MAPPINGS = {"items": {
    "type": "object", "properties": {"input": INTEGER, "member": STRING, "video": STRING, "language": STRING},
    "required": ["input", "member", "video", "language"], "additionalProperties": False}}
SETUP_KINDS = {"description": "Deployment sections require a manual edit and restart.",
               "enum": ["qbittorrent", "tmm", "plex", "tmdb", "storage", "mounts", "automation", "destinations", "libraries", "permissions"]}
SETUP_SETTINGS = {
    "type": "object",
    "description": "Public fields for the chosen integration. For TMM use url and visible_root. "
                   "The system generates credential references.",
    "properties": {
        "url": {"type": "string", "description": "HTTP base URL for qBittorrent, TMM, Plex or TMDB. Omit for the configured or default TMDB endpoint."},
        "visible_root": {"type": "string", "description": "Absolute path or UNC path as seen by TMM or Plex"},
        "mappings": {"type": "array", "items": {"type": "object", "properties": {"remote": STRING, "source": STRING, "subfolder": STRING},
                                                   "required": ["remote", "source"], "additionalProperties": False}},
        "category": STRING,
        "sources": {"type": "object", "additionalProperties": STRING}, "library": STRING,
        "mounts": {"type": "array", "items": {"type": "object", "properties": {
            "service": STRING, "storage": STRING, "physical": STRING, "visible": STRING}}},
        "mode": STRING, "approval": STRING, "execution": STRING, "sync_downloads": BOOLEAN,
        "scan_sources": {"type": "array", "items": STRING},
        "triggers": {"type": "array", "items": {"type": "object", "properties": {
            "event": STRING, "source": STRING, "instance": STRING, "category": STRING,
            "tags": {"type": "array", "items": STRING}, "approval": STRING, "execution": STRING}}},
        "libraries": {"type": "array", "items": {"type": "object", "properties": {
            "name": STRING, "type": {"enum": ["movie", "tv"]}, "folder": STRING,
            "plex_section": {"type": "string", "pattern": PLEX_SECTION_ID}},
            "required": ["name", "folder", "type"], "additionalProperties": False}},
        "defaults": {"type": "object", "properties": {"movie": STRING, "tv": STRING}},
        "exceptions": {"type": "array", "items": {"type": "object"}},
        "rules": {"type": "array", "items": {"type": "object", "properties": {
            "name": STRING, "path": STRING, "type": STRING, "source": STRING, "tmdb_id": INTEGER}}},
        **{permission: BOOLEAN for permission in ("create_links", "copy_subtitles", "scrape_metadata", "refresh_plex",
                                                   "auto_execute_tasks")},
    },
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Capability:
    name: str
    effect: str
    audiences: frozenset
    properties: dict
    required: tuple
    description: str = ""
    hidden: tuple = field(default=())  # supplied by the interface, never by the caller

    confirmation: str | None = None

    def schema(self):
        return {**({"confirmation": self.confirmation} if self.confirmation else {}),
                "name": self.name, "description": self.description or self.name.replace("_", " "),
                "parameters": {"type": "object", "properties": self.properties,
                               "required": list(self.required), "additionalProperties": False}}


def capability(effect, audiences=(), description="", hidden=(), web=True, operator=True, confirmation=None,
               **properties):
    """Mark a service method as a capability. Keyword arguments refine parameter schemas.

    The operator and web audiences are included by default.
    """
    if effect not in EFFECTS or not set(audiences) <= AUDIENCES - {"operator", "web"} or type(web) is not bool:
        raise ValueError("Unknown capability effect or audience")
    if type(operator) is not bool or (not operator and not web):
        raise ValueError("Expected an operator or web capability")
    derived = ({"operator"} if operator else set()) | ({"web"} if web else set())

    def mark(function):
        function.__capability__ = {"effect": effect, "audiences": frozenset({*derived, *audiences}),
                                   "description": description, "confirmation": confirmation, "properties": properties, "hidden": tuple(hidden)}
        return function

    return mark


def json_type(annotation):
    if annotation is inspect.Parameter.empty or annotation is typing.Any:
        return {}
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType):
        options = [arg for arg in typing.get_args(annotation) if arg is not type(None)]
        return json_type(options[0]) if len(options) == 1 else {}
    if origin is list:
        (item,) = typing.get_args(annotation) or (typing.Any,)
        return {"type": "array", **({"items": json_type(item)} if json_type(item) else {})}
    if annotation is list:
        return {"type": "array"}
    if origin is dict or annotation is dict:
        return {"type": "object"}
    return {str: {"type": "string"}, int: {"type": "integer"}, bool: {"type": "boolean"},
            float: {"type": "number"}}.get(annotation, {})


def describe(name, function):
    meta = function.__capability__
    hints = typing.get_type_hints(function)
    properties, required = {}, []
    for parameter in list(inspect.signature(function).parameters.values())[1:]:
        if parameter.name in meta["hidden"]:
            continue
        properties[parameter.name] = {**json_type(hints.get(parameter.name, parameter.annotation)),
                                      **meta["properties"].get(parameter.name, {})}
        if parameter.default is inspect.Parameter.empty:
            required.append(parameter.name)
    unknown = set(meta["properties"]) - set(properties)
    if unknown:
        raise ValueError(f"Schema for unknown parameters of {name}: {sorted(unknown)}")
    return Capability(name, meta["effect"], meta["audiences"], properties, tuple(required),
                      meta["description"], meta["hidden"], meta["confirmation"])


class Registry:
    def __init__(self, capabilities):
        self.capabilities = {item.name: item for item in capabilities}

    @classmethod
    def of(cls, service_class):
        return cls(describe(name, member) for name, member in inspect.getmembers(service_class, inspect.isfunction)
                   if hasattr(member, "__capability__"))

    def names(self, audience="operator"):
        return sorted(name for name, item in self.capabilities.items() if audience in item.audiences)

    def get(self, name, audience="operator"):
        item = self.capabilities.get(name)
        if item is None or audience not in item.audiences:
            raise AgentError("not_found", msg("app_capability"))
        return item

    def schemas(self, audience):
        return [self.capabilities[name].schema() for name in self.names(audience)]

    def validate(self, name, arguments, audience="operator", deferred=()):
        """Check the shape of untrusted arguments before the capability applies its own rules.

        Arguments named in deferred skip the type check here and are left to the capability, which has
        validated them itself since v0.1.0; unknown and missing arguments are still rejected.
        """
        item = self.get(name, audience)
        if not isinstance(arguments, dict):
            raise AgentError("invalid_arguments", msg("app_arguments"))
        unknown = set(arguments) - set(item.properties)
        missing = set(item.required) - set(arguments)
        if unknown or missing:
            raise AgentError("invalid_arguments", msg("app_argument_names", unknown=sorted(unknown), missing=sorted(missing)))
        for key, value in arguments.items():
            if key not in deferred:
                check(key, value, item.properties[key])
        return item


TYPES = {"string": str, "integer": int, "boolean": bool, "number": (int, float), "array": list, "object": dict}


def check(name, value, schema):
    if value is None:
        return  # optional values default inside the capability
    expected = schema.get("type")
    if expected and (not isinstance(value, TYPES[expected])
                     or expected in {"integer", "number"} and isinstance(value, bool)):
        raise AgentError("invalid_arguments", msg("app_argument_type", name=name, expected=expected))
    if "enum" in schema and value not in schema["enum"]:
        reason = f"{name} must be one of {schema['enum']}"
        if schema.get("description"):
            reason += ". " + schema["description"]
        raise AgentError("invalid_arguments", reason)
    if expected in {"integer", "number"}:
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            raise AgentError("invalid_arguments", msg("app_argument_range", name=name))
    if expected == "array":
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value)):
            raise AgentError("invalid_arguments", msg("app_argument_length", name=name))
        for item in value:
            check(name, item, schema.get("items", {}))
