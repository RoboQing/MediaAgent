"""Typed library layout and the read-through migration from path-based rules."""

from copy import deepcopy

from ..i18n import CatalogSection
from .catalog import LIBRARY_MESSAGES
from ..domain import valid_section_id
from ..errors import AgentError, SettingError
from ..paths.validation import relative

TYPES = CatalogSection("libraryTypes")
PLEX_TYPES = {"movie": "movie", "tv": "show"}


def error(field, message):
    raise SettingError("configuration", "library." + field, message)


def validate_layout(layout):
    rows, defaults, rules = (layout.get(key) for key in ("libraries", "defaults", "exceptions"))
    if not isinstance(rows, list):
        error("libraries", LIBRARY_MESSAGES["list"])
    names, folders = {}, set()
    for row in rows:
        if not isinstance(row, dict) or row.keys() - {"name", "folder", "type", "plex_section"}:
            error("libraries", LIBRARY_MESSAGES["fields"])
        name = row.get("name")
        if not isinstance(name, str) or not name or name != name.strip() or not name.isprintable() or name in names:
            error("libraries", LIBRARY_MESSAGES["name"])
        if row.get("type") not in ("movie", "tv"):
            error("libraries", LIBRARY_MESSAGES["kind"])
        try:
            folder = relative(row.get("folder")).as_posix().casefold()
        except AgentError:
            error("libraries", LIBRARY_MESSAGES["folder"])
        if folder in folders:
            error("libraries", LIBRARY_MESSAGES["duplicateFolder"])
        if "plex_section" in row and not valid_section_id(str(row["plex_section"])):
            error("libraries", LIBRARY_MESSAGES["section"])
        folders.add(folder)
        names[name] = row["type"]
    if not isinstance(defaults, dict) or defaults.keys() != TYPES.keys():
        error("defaults", LIBRARY_MESSAGES["defaults"])
    for kind, name in defaults.items():
        if not isinstance(name, str) or names.get(name) != kind:
            error("defaults." + kind, LIBRARY_MESSAGES["defaultReference"].format(kind=TYPES[kind]))
    if not isinstance(rules, list) or len(rules) > 64:
        error("exceptions", LIBRARY_MESSAGES["ruleLimit"])
    for i, rule in enumerate(rules, 1):
        if (not isinstance(rule, dict) or rule.keys() - {"library", "type", "source", "tmdb_id"}
                or not isinstance(rule.get("library"), str) or rule["library"] not in names):
            error("exceptions", LIBRARY_MESSAGES["ruleReference"].format(index=i))
        if (rule.get("type", names[rule["library"]]) != names[rule["library"]]
                or "source" in rule and not isinstance(rule["source"], str)
                or "tmdb_id" in rule and (type(rule["tmdb_id"]) is not int or rule["tmdb_id"] < 1)):
            error("exceptions", LIBRARY_MESSAGES["ruleValue"].format(index=i))
    return layout


def requires_legacy_routing(data):
    """Keep the ordered rule list intact if a folder cannot represent one content type."""
    folders = {"movies": ("Movies", "movie"), "tv": ("TV", "tv")}
    for rule in data.get("destinations", []):
        folder, kind = rule["path"], rule.get("type")
        if not kind or folders.setdefault(folder.casefold(), (folder, kind)) != (folder, kind):
            return True
    return False


def _layout(data):
    section = data.get("library", {})
    if "libraries" in section:
        rows = section["libraries"]
        defaults = section.get("defaults")
        if isinstance(rows, list) and (defaults is None or isinstance(defaults, dict)):
            # A type without a chosen default uses its first library.
            first = {kind: next((r.get("name") for r in rows if isinstance(r, dict) and r.get("type") == kind), None)
                     for kind in TYPES}
            defaults = first | (defaults or {})
        return validate_layout({"libraries": rows, "defaults": defaults, "exceptions": section.get("exceptions", [])})

    rows = [{"name": name, "folder": name, "type": kind} for kind, name in (("movie", "Movies"), ("tv", "TV"))]
    defaults = {row["type"]: row["name"] for row in rows}
    exceptions = []
    for rule in [] if requires_legacy_routing(data) else data.get("destinations", []):
        folder = rule["path"]
        row = next((row for row in rows if row["folder"] == folder), None)
        kind = rule["type"]
        if row is None:
            name = rule.get("name", "").strip() or folder.strip()
            base = name
            index = 1
            while any(row["name"] == name for row in rows):
                index += 1
                name = f"{base} ({index})"
            row = {"folder": folder, "name": name, "type": kind}
            rows.append(row)
        exceptions.append({k: v for k, v in rule.items() if k in {"type", "source", "tmdb_id"}} | {"library": row["name"]})
    layout = {"libraries": rows, "defaults": defaults, "exceptions": exceptions}
    if "defaults" in section or "exceptions" in section:
        layout.update({key: section[key] for key in ("defaults", "exceptions") if key in section})
        if isinstance(section.get("defaults"), dict):
            layout["defaults"] = defaults | section["defaults"]
        return validate_layout(layout)
    return layout


def library_layout(data):
    layout = _layout(data)
    legacy = data.get("plex", {}).get("sections", {})
    server_type = data.get("plex", {}).get("type", "plex")
    if not isinstance(legacy, dict) or legacy.keys() - TYPES.keys() or any(
            not valid_section_id(str(value), server_type) for value in legacy.values()):
        raise SettingError("configuration", "plex.sections", LIBRARY_MESSAGES["section"])
    rows = []
    for row in layout["libraries"]:
        kind = row["type"]
        section = row.get("plex_section", legacy.get(kind) if row["name"] == layout["defaults"][kind] else None)
        rows.append({**row, "plex_section": str(section)} if section is not None else row)
    return {**layout, "libraries": rows}


def explicit_layout(data):
    """Materialize implicit settings before applying a write under the setup lock."""
    result = deepcopy(data)
    if "libraries" not in result.get("library", {}):
        layout = library_layout(data)
        result.setdefault("library", {}).update(layout)
        if not requires_legacy_routing(data):
            result.pop("destinations", None)
    elif "sections" in result.get("plex", {}):
        result["library"]["libraries"] = library_layout(result)["libraries"]
    result.get("plex", {}).pop("sections", None)
    return result


def apply_plex_choices(changes, previous, selections):
    """Apply explicit selections and library edits to the same rows under the setup lock."""
    rows = changes.get("library.libraries", previous)
    if not isinstance(rows, list):
        return {}
    by_folder = {row["folder"]: row for row in previous}
    by_name = {row["name"]: row for row in previous}
    choices = {}
    libraries = deepcopy(rows)
    for row in libraries:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not isinstance(row.get("folder"), str):
            raise SettingError("configuration", "library.libraries", LIBRARY_MESSAGES["fields"])
        name = row["name"]
        old = by_folder.get(row["folder"], by_name.get(name, {}))
        key = selections.get(name, row.get("plex_section"))
        if key is not None:
            key = str(key)
        if (name in selections or row.get("plex_section", False) is None or key != old.get("plex_section")
                or key and row.get("type") != old.get("type")):
            choices[name] = key
        if key is None:
            row.pop("plex_section", None)
        else:
            row["plex_section"] = key
    if libraries != previous or "library.libraries" in changes:
        changes["library.libraries"] = libraries
    return choices


def plex_assignments(layout):
    return {row["name"]: (PLEX_TYPES[row["type"]], row["plex_section"]) for row in layout["libraries"]
            if "plex_section" in row}


def plex_sections_include(sections, required, server_type=None):
    """Validate full (type, ID) identities independently of the bounded display catalog."""
    if not isinstance(sections, (set, frozenset)) or not required <= sections:
        return False
    if any(not isinstance(row, tuple) or len(row) != 2 or not isinstance(row[0], str)
           or not valid_section_id(row[1], server_type) for row in sections):
        return False
    return len({key for _, key in sections}) == len(sections)


def default_sections(layout):
    return {row["type"]: row["plex_section"] for row in layout["libraries"]
            if row["name"] == layout["defaults"].get(row["type"]) and "plex_section" in row}


def routing_rules(layout):
    rows = {row["name"]: row for row in layout["libraries"]}
    rules = [*layout["exceptions"], *({"type": kind, "library": name} for kind, name in layout["defaults"].items())]
    return [{**rule, "type": rows[rule["library"]]["type"], "path": rows[rule["library"]]["folder"],
             "name": rule["library"]} for rule in rules]


def owner_for(target, libraries):
    matches = [row for row in libraries if target.startswith(row["folder"] + "/")]
    return max(matches, key=lambda row: len(row["folder"]), default=None)
