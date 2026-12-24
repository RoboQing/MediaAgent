"""Filename preferences used when preparing a new organization plan."""

from pathlib import Path
import re

from ..domain import VIDEO
from ..errors import AgentError, SettingError
from ..i18n import msg
from ..paths.validation import relative


DEFAULT_TEMPLATES = {
    "movie": "{title} ({year}){edition}",
    "tv": "{title} ({year}) - S{season}{episodes}",
}
NAMING_FIELDS = {
    "movie": ("title", "year", "tmdb_id", "quality", "edition"),
    "tv": ("title", "year", "tmdb_id", "quality", "season", "episodes"),
}
NAME_FIELD = re.compile(r"\{([a-z_]+)\}")


def validate_template(kind, template):
    key = "preferences." + kind
    if (not isinstance(template, str) or not 1 <= len(template) <= 200
            or not template.isprintable() or template != template.strip()):
        raise SettingError("configuration", key, msg("naming_length"))
    fields = set(NAME_FIELD.findall(template))
    unknown = fields.difference(NAMING_FIELDS[kind])
    if unknown:
        raise SettingError("configuration", key, msg("naming_field", field=sorted(unknown)[0]))
    literal = NAME_FIELD.sub("x", template)
    if ".." in literal or any(c in literal for c in "{}/"):
        raise SettingError("configuration", key, msg("naming_syntax"))
    if len(literal.encode()) > 251:
        raise SettingError("configuration", key, msg("naming_invalid"))
    try:
        relative(literal)
    except AgentError:
        raise SettingError("configuration", key, msg("naming_syntax")) from None
    if not fields.intersection({"title", "tmdb_id"}):
        raise SettingError("configuration", key, msg("naming_title", title="{title}", tmdb_id="{tmdb_id}"))
    if kind == "tv" and not {"season", "episodes"} <= fields:
        raise SettingError("configuration", key, msg("naming_episode", season="{season}", episodes="{episodes}"))
    return template


BUILTINS = ("sample", "trailer", "extras")
FOLDERS = {
    "sample": {"sample", "samples", "样片"},
    "extras": {"extra", "extras", "featurettes", "bonus", "bonus features", "花絮"},
}
SAMPLE = re.compile(r"(?:^|[\W_])(sample)(?:[\W_]*[0-9]{1,2})?[\W_]*\Z", re.I)
# Require a standalone marker, optionally numbered or followed by a quality tag.
# Words in titles such as "Trailer Park Boys" are not evidence of a trailer.
TRAILER = re.compile(r"(?:^|[\W_])(trailers?|teaser|preview|[预預]告片?|予告編?)"
                     r"(?:[\W_]*[0-9]{1,2})?(?=[\W_]*\Z|[\W_]+(?:[48]k|u?hd|(?:480|720|1080|2160)[ip])(?:[\W_]|\Z))", re.I)
EPISODE = re.compile(r"(?:^|[\W_])s\d{1,2}e\d{1,3}(?!\d)", re.I)


def default_ignore_rules():
    return [{"kind": kind} for kind in BUILTINS]


def validate_ignore_rules(rules, roots):
    if not isinstance(rules, list) or len(rules) > 64:
        raise SettingError("configuration", "preferences.ignore", msg("config_ignore_list"))
    seen = set()
    for index, rule in enumerate(rules, 1):
        kind = rule.get("kind") if isinstance(rule, dict) else None
        if kind in BUILTINS and len(rule) == 1:
            key = (kind,)
        elif kind in ("suffix", "folder") and rule.keys() <= {"kind", "value", "source"}:
            value, source = rule.get("value"), rule.get("source")
            if (not isinstance(value, str) or not re.fullmatch(r"[\w .-]{1,64}", value)
                    or value.strip() != value or not any(c.isalnum() for c in value)):
                raise SettingError("configuration", "preferences.ignore", msg("config_ignore_value", index=index))
            if "source" in rule and (not isinstance(source, str) or not source.strip() or source not in roots):
                raise SettingError("configuration", "preferences.ignore", msg("config_ignore_source", index=index))
            key = kind, source, value.casefold()
        else:
            raise SettingError("configuration", "preferences.ignore", msg("config_ignore_rule", index=index))
        if key in seen:
            raise SettingError("configuration", "preferences.ignore", msg("config_ignore_duplicate", index=index))
        seen.add(key)
    return rules


def match_ignore(rules, source, path, *, filters=()):
    """Prefer user rules. Save only the matching rule and its plugin's identity."""
    path = Path(path)
    if path.suffix.lower() not in VIDEO:
        return None
    if matched := _match_rules(rules, source, path):
        return matched
    for plugin in filters:
        if matched := _match_rules(plugin["contributes"]["rules"], source, path):
            return {**matched, "plugin": {key: plugin[key] for key in ("id", "name", "version")}}
    return None


def _match_rules(rules, source, path):
    folders, stem = path.parts[:-1], path.stem
    episode = EPISODE.search(stem)
    for rule in rules:
        kind = rule["kind"]
        if rule.get("source", source) != source or kind in BUILTINS and episode:
            continue
        if kind == "suffix":
            value = rule["value"]
            tail = stem[-len(value):]
            if tail.casefold() == value.casefold():
                return {**rule, "matched": tail}
        else:
            names = {rule["value"].casefold()} if kind == "folder" else FOLDERS.get(kind, ())
            for part in folders:
                if part.casefold() in names:
                    return {**rule, "matched": part}
            if kind in ("sample", "trailer"):
                match = (SAMPLE if kind == "sample" else TRAILER).search(stem)
                if match:
                    return {**rule, "matched": match[1]}
    return None


def packaged_extra(path):
    return match_ignore(default_ignore_rules(), "", path) is not None


# Only the episode number varies. All other text, including the source season, is literal.
EPISODE_TOKEN = re.compile(r"(?:^|[\W_])(?:s[0-9]{1,2})?e([0-9]{1,3})(?:-?e([0-9]{1,3}))?(?=[\W_]|$)", re.I)
SEASON_OR_RESOLUTION = re.compile(r"(?:^|[\W_])(?:s(?:eason[\W_]*)?[0-9]{1,2}|[0-9]{3,4}[ip]|[48]k)(?=[\W_]|$)", re.I)


def _correction_parts(path, kind):
    path = Path(path)
    stem = path.stem
    if (path.suffix.lower() not in VIDEO or Path(stem).suffix.lower() in VIDEO
            or not stem.isprintable() or not any(c.isalnum() for c in stem)
            or any(c in stem for c in "\\*?") or "{episode}" in stem.casefold()):
        return None
    if kind == "movie":
        return stem, None
    matches = list(EPISODE_TOKEN.finditer(stem))
    if kind != "tv" or len(matches) != 1:
        return None
    match, = matches
    # Do not infer a title from a folder, or turn the end of an unclear range into a fixed suffix.
    title = SEASON_OR_RESOLUTION.sub("", stem[:match.start()])
    if not any(c.isalpha() for c in title) or re.match(r"[\W_]+[0-9]{1,3}(?=[\W_]|$)", stem[match.end():]):
        return None
    episodes = [int(n) for n in match.groups() if n is not None]
    if not episodes[0] or len(episodes) == 2 and episodes[1] != episodes[0] + 1:
        return None
    return stem[:match.start(1)] + "{episode}" + stem[match.end():], episodes


def correction_pattern(path, kind):
    parts = _correction_parts(path, kind)
    return parts[0] if parts else None


def correction_match(rule, source, path):
    """Return an identity candidate for fresh TMDB verification, never cached display data."""
    if rule["source"] != source:
        return None
    parts = _correction_parts(path, rule["type"])
    if not parts or parts[0].casefold() != rule["pattern"].casefold():
        return None
    candidate = {"type": rule["type"], "tmdb_id": rule["tmdb_id"]}
    if parts[1]:
        candidate.update(season=rule["season"], episodes=parts[1])
    return candidate


def validate_corrections(rules, roots):
    key = "preferences.corrections"
    if not isinstance(rules, list) or len(rules) > 256:
        raise SettingError("configuration", key, msg("config_correction_list"))
    seen = set()
    for index, rule in enumerate(rules, 1):
        kind = rule.get("type") if isinstance(rule, dict) else None
        fields = {"source", "pattern", "type", "tmdb_id", "title", "year"}
        if kind == "tv":
            fields.add("season")
        if (kind not in ("movie", "tv") or rule.keys() != fields
                or type(rule["tmdb_id"]) is not int or rule["tmdb_id"] < 1
                or type(rule["year"]) is not int or not 1000 <= rule["year"] <= 9999
                or not isinstance(rule["title"], str) or not rule["title"].strip() or not rule["title"].isprintable()
                or kind == "tv" and (type(rule["season"]) is not int or not 0 <= rule["season"] <= 99)):
            raise SettingError("configuration", key, msg("config_correction_work", index=index))
        source, pattern = rule["source"], rule["pattern"]
        if not isinstance(source, str) or not source.strip() or source not in roots:
            raise SettingError("configuration", key, msg("config_correction_source", index=index))
        # Round-trip a sample name through the same parser used for actual files.
        if (not isinstance(pattern, str) or not 1 <= len(pattern) <= 512
                or correction_pattern(pattern.replace("{episode}", "01") + ".mkv", kind) != pattern):
            raise SettingError("configuration", key, msg("config_correction_pattern", index=index))
        scope = source, pattern.casefold()
        if scope in seen:
            raise SettingError("configuration", key, msg("config_correction_duplicate", index=index))
        seen.add(scope)
    return rules


CATEGORY_PRESETS = [
    {"id": "animation", "genres": [16]},
    {"id": "documentary", "genres": [99]},
    {"id": "kids", "genres": [10762, 10751]},
    {"id": "variety", "genres": [10764, 10767]},
    {"id": "chinese", "languages": ["zh", "cn"]},
]


def validate_categories(rules, libraries):
    key = "preferences.categories"
    if not isinstance(rules, list) or len(rules) > 64:
        raise SettingError("configuration", key, msg("category_limit"))
    names = {row["name"] for row in libraries}
    validators = {
        "genres": lambda n: type(n) is int and n > 0,
        "countries": lambda c: isinstance(c, str) and re.fullmatch("[A-Z]{2}", c),
        "languages": lambda c: isinstance(c, str) and re.fullmatch("[a-z]{2}", c),
    }
    seen = set()
    for index, rule in enumerate(rules, 1):
        if not isinstance(rule, dict) or not isinstance(rule.get("library"), str) or rule["library"] not in names:
            raise SettingError("configuration", key, msg("category_library", index=index))
        fields = rule.keys() - {"library"}
        if not fields or fields - validators.keys():
            raise SettingError("configuration", key, msg("category_fields", index=index))
        for field in fields:
            values = rule[field]
            if (not isinstance(values, list) or not 1 <= len(values) <= 32
                    or not all(validators[field](value) for value in values) or len(set(values)) != len(values)):
                raise SettingError("configuration", key, msg("category_values", index=index))
        signature = (rule["library"], *(frozenset(rule.get(field, ())) for field in validators))
        if signature in seen:
            raise SettingError("configuration", key, msg("category_duplicate", index=index))
        seen.add(signature)
    return rules
