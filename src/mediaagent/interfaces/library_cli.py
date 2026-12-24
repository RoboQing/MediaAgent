"""CLI for routing and filename preferences. All changes go through the settings service."""

from ..errors import AgentError
from .cli_text import text


def add_commands(libraries):
    categories = libraries.add_parser("categories", description=text("cats_help"))
    categories.add_argument("--kind", choices=["movie", "tv"])
    categories.add_argument("--tmdb-id", type=int, help=text("cats_try"))
    categories.add_argument("--source", help=text("cats_source"))
    edit = categories.add_mutually_exclusive_group()
    edit.add_argument("--at", type=int, metavar="N", help=text("cats_at"))
    edit.add_argument("--remove", type=int, metavar="N", help=text("cats_remove"))
    categories.add_argument("--library", help=text("cats_library"))
    categories.add_argument("--preset", help=text("cats_preset"))
    categories.add_argument("--genres", type=int, nargs="+", help=text("cats_genres"))
    categories.add_argument("--countries", nargs="+", help=text("cats_countries"))
    categories.add_argument("--languages", nargs="+", help=text("cats_languages"))

    naming = libraries.add_parser("naming", description=text("naming_help"))
    naming.add_argument("kind", choices=["movie", "tv"])
    change = naming.add_mutually_exclusive_group()
    change.add_argument("--template", help=text("naming_template"))
    change.add_argument("--reset", action="store_true", help=text("naming_reset"))
    naming.add_argument("--job", help=text("naming_job"))
    naming.add_argument("--index", type=int, help=text("naming_index"))
    for command in (categories, naming):
        command.add_argument("--save", action="store_true", help=text("pref_save"))
        command.add_argument("--revision", help=text("pref_revision"))


def _check_revision(args, report):
    if args.revision is not None and args.revision != report["revision"]:
        raise AgentError("configuration_changed", text("pref_stale"))


def _save(args, invoke, key, value):
    if not args.revision:
        raise AgentError("invalid_arguments", text("pref_revision"))
    edit = {"unset": True} if value is None else {"value": value}
    return invoke("settings_update", {"key": key, "expected_revision": args.revision, **edit})


def categories(args, invoke):
    sample = {k: v for k, v in (("kind", args.kind), ("tmdb_id", args.tmdb_id), ("source", args.source)) if v is not None}
    if sample and (args.kind is None or args.tmdb_id is None):
        raise AgentError("invalid_arguments", text("cats_try"))
    conditions = {k: getattr(args, k) for k in ("genres", "countries", "languages") if getattr(args, k)}
    edit = args.preset is not None or conditions or args.library is not None
    if args.remove is None and not edit:
        if args.at is not None or args.save:
            raise AgentError("invalid_arguments", text("cats_edit"))
        return invoke("preview_category", sample)

    current = invoke("preview_category", {})
    _check_revision(args, current)
    rules = list(current["rules"])
    at = args.remove if args.remove is not None else args.at
    if at is not None and not 1 <= at <= len(rules):
        raise AgentError("invalid_arguments", text("cats_number"))
    if args.remove is not None:
        if edit:
            raise AgentError("invalid_arguments", text("cats_edit"))
        rules.pop(at - 1)
    else:
        if args.preset is not None:
            preset = next((p for p in current["presets"] if p["id"] == args.preset), None)
            if not preset:
                raise AgentError("invalid_arguments", text("cats_preset"))
            conditions = {**{k: v for k, v in preset.items() if k != "id"}, **conditions}
        if not args.library or not conditions:
            raise AgentError("invalid_arguments", text("cats_edit"))
        rule = {"library": args.library, **conditions}
        if at is None:
            rules.append(rule)
        else:
            rules[at - 1] = rule
    draft = invoke("preview_category", {"rules": rules, **sample})
    if draft["revision"] != current["revision"]:
        raise AgentError("configuration_changed", text("pref_stale"))
    if args.save:
        return _save(args, invoke, "preferences.categories", rules or None)
    return draft


def naming(args, invoke):
    if args.index is not None and (not args.job or args.index < 0):
        raise AgentError("invalid_arguments", text("naming_index"))
    sample = {"kind": args.kind}
    if args.job:
        sample.update(job_id=args.job, index=args.index or 0)
    if args.reset:
        sample["template"] = invoke("preview_naming", {"kind": args.kind})["default"]
    elif args.template is not None:
        sample["template"] = args.template
    elif args.save:
        raise AgentError("invalid_arguments", text("naming_template"))
    result = invoke("preview_naming", sample)
    _check_revision(args, result)
    if not args.save:
        return result
    return _save(args, invoke, "preferences." + args.kind, args.template)


def _conditions(row):
    return " · ".join(text("cats_" + key) + " " + ", ".join(map(str, row[key]))
                      for key in ("genres", "countries", "languages") if row.get(key))


def describe(args, result, command):
    if args.save:
        if result["id"]:
            yield text("pref_saved")
            yield command(args, "config", "revert", result["id"])
            yield from result.get("notices", [])
        else:
            yield text("no_changes")
        return
    if args.library_command == "categories":
        for p in result["presets"]:
            yield f"{text('preset_' + p['id'])}  --preset {p['id']}  ·  {_conditions(p)}"
        for lib in result["libraries"]:
            yield f"{lib['name']}  ·  {lib['type']}  ·  {lib['folder']}"
        for i, row in enumerate(result["rules"], 1):
            yield f"{i}  {_conditions(row)}  →  {row['library']}"
        if result.get("reason_text"):
            yield result["reason_text"]
            for match in result.get("matches", []):
                yield f"{text('correction_match')} {match['index'] + 1}  ·  {_conditions(match)}  →  {match['library']}"
    else:
        yield result["template"]
        yield "  ".join("{" + key + "}" for key in result["fields"])
        yield f"{result['source']}  →  {result['target']}"
        yield from result["subtitles"]
        if result.get("warning"):
            yield result["warning"]
        yield from result["conflicts"]
    yield text("pref_draft", revision=result["revision"])
