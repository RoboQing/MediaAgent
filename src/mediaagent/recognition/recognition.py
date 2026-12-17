import json
import re
from pathlib import Path

from ..config.libraries import owner_for
from ..library.nfo import normalized
from ..errors import AgentError
from ..domain import SUBTITLE, VIDEO, ExcludedWork, MediaIdentity, MediaRef

TV = re.compile(r"^(?P<title>.+?)[ ._\-]+S(?P<season>\d{1,2})E(?P<first>\d{1,3})(?:-?E(?P<last>\d{1,3}))?(?=$|[ ._\-\[])", re.I)
MOVIE = re.compile(r"^(?P<title>.+?)[ ._\-(]+(?P<year>(?:19|20)\d{2})(?=$|[ ._\-)\[])")
# Non-story disc and broadcast extras. Calibrated on a 2,536-file labelled library: the terms match one
# linked file there. Duration alone is no evidence, since many real specials run under five minutes.
SUPPLEMENT = re.compile(r"(?:^|[\s._\[\]()#-])(?:NC(?:OP|ED)\d*|(?:PV|CM)(?:\s*#?\d+)?|trailers?|teaser|menu\d*|"
                        r"web[ ._\-]+yokoku|(?:producer[ ._-]+)?logo|creditless(?:[ ._-]+(?:opening|ending|op|ed))?\d*|"
                        r"non[ ._-]?credit(?:[ ._-]+ver\.?)?|ノンクレジット(?:OP|ED)?\d*|preview|予告|tv[ ._-]?spot|"
                        r"(?:event)?spot\d+)(?=$|[\s._\[\]()#\d-])", re.IGNORECASE)


EXTRA_FOLDERS = {"sample", "samples", "extra", "extras", "featurettes", "bonus", "bonus features", "样片", "花絮"}
SAMPLE_MARKER = re.compile(r"(?:^|[\W_])sample(?:[\W_]*[0-9]{1,2})?[\W_]*\Z", re.I)


def packaged_extra(path):
    path = Path(path)
    # A word inside a film title (e.g. Sample Film) is insufficient evidence.
    return any(part.casefold() in EXTRA_FOLDERS for part in path.parts[:-1]) or bool(SAMPLE_MARKER.search(path.stem))


def obvious_supplement(path):
    return packaged_extra(path) or SUPPLEMENT.search(Path(path).stem) is not None


def media_identity(mapping):
    return {key: mapping[key] for key in ("type", "tmdb_id", "season", "episodes") if key in mapping}


def verify_backend_mappings(tmdb, proposals, allowed, refs, existing):
    """Keep verified file decisions and leave unsupported omissions for review."""
    by_index = {}
    issues = {}
    unexpected = []
    verified, skipped = {}, {}
    for proposal in proposals:
        index = proposal.get("index")
        if (proposal.get("ignore") is True and type(index) is int and 0 <= index < len(refs)
                and Path(refs[index]["path"]).suffix.lower() in SUBTITLE):
            continue  # subtitles follow their video; skipping one separately changes nothing
        if type(index) is not int or index not in allowed:
            unexpected.append(index if type(index) is int else None)
        elif index in by_index:
            issues[index] = "Backend proposed more than one decision for this file"
        else:
            by_index[index] = proposal
    for index, proposal in by_index.items():
        if index in issues or proposal.get("ignore") is True:
            continue
        if tmdb is None:
            raise AgentError("configuration", "TMDB is needed to verify work and episode identity")
        try:
            verified[index] = identity(tmdb, proposal, proposal.get("tmdb_id"))
        except AgentError as exc:
            if exc.code != "invalid_mapping":
                raise
            issues[index] = str(exc)
    for index, proposal in by_index.items():
        if index in issues or proposal.get("ignore") is not True:
            continue
        path = refs[index]["path"]
        if proposal.get("reason") in (None, "supplement") and obvious_supplement(path):
            skipped[index] = {"reason": "supplement"}
        elif proposal.get("reason") == "adult_content":
            if tmdb is not None and tmdb.excluded_adult(proposal.get("type"), proposal.get("tmdb_id")):
                skipped[index] = {"reason": "adult_content", "type": proposal["type"], "tmdb_id": proposal["tmdb_id"]}
            else:
                issues[index] = "An adult_content skip requires a TMDB title marked adult while adult titles are disabled"
        elif proposal.get("reason") == "duplicate_version":
            retained = proposal.get("retained_index")
            alternate = (verified.get(retained) or existing.get(retained)) if type(retained) is int else None
            if isinstance(alternate, MediaIdentity) and json.dumps(media_identity(proposal), sort_keys=True) == json.dumps(
                    media_identity(alternate.record()), sort_keys=True):
                skipped[index] = {"reason": "duplicate_version", "retained_index": retained,
                                  **media_identity(alternate.record())}
            else:
                issues[index] = "A duplicate skip requires a retained file with the same verified identity"
        else:
            issues[index] = "File might be a valid episode or special. A skip requires corroborating evidence."
    return {**verified, **dict.fromkeys(skipped, "ignore")}, skipped, issues, unexpected


def parse(stem):
    match = TV.search(stem)
    if match:
        first, last = int(match["first"]), int(match["last"] or match["first"])
        if not first <= last <= first + 1:
            return None
        return {"type": "tv", "title": match["title"].replace(".", " "),
                "season": int(match["season"]), "episodes": list(range(first, last + 1))}
    match = MOVIE.search(stem)
    if match:
        return {"type": "movie", "title": match["title"].replace(".", " "), "year": int(match["year"])}
    try:
        from guessit import guessit
    except ImportError:
        return None
    hint = guessit(stem)
    if hint.get("type") == "movie" and isinstance(hint.get("title"), str) and type(hint.get("year")) is int:
        return {"type": "movie", "title": hint["title"], "year": hint["year"]}
    return None


def safe_name(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", value)
    return " ".join(value.split()).strip(" .")[:140].rstrip(" .")


def recognize(tmdb, parsed):
    if not parsed or not tmdb:
        return None
    choices = tmdb.search(parsed["title"], parsed["type"], parsed.get("year"))
    fields = ("title", "original_title") if parsed["type"] == "movie" else ("name", "original_name")
    matches = [record for record in choices
               if normalized(parsed["title"]) in {normalized(record.get(field) or "") for field in fields}
               and (parsed["type"] == "tv"
                    or (record.get("release_date") or "")[:4] == str(parsed["year"]))]
    if len(matches) != 1:
        return None
    if matches[0].get("excluded"):
        return ExcludedWork(parsed["type"], matches[0]["id"])
    return identity(tmdb, parsed, matches[0]["id"])


def identity(tmdb, mapping, tmdb_id):
    kind = mapping.get("type")
    if kind not in ("movie", "tv") or type(tmdb_id) is not int or tmdb_id <= 0:
        raise AgentError("invalid_mapping", "Mapping requires a TMDB movie or TV identifier")
    record = tmdb.get(f"/{kind}/{tmdb_id}")
    if (not isinstance(record, dict) or type(record.get("id")) is not int or record["id"] != tmdb_id
            or record.get("excluded")):
        raise AgentError("invalid_mapping", "TMDB identifier could not be verified")
    key = "title" if kind == "movie" else "name"
    date = "release_date" if kind == "movie" else "first_air_date"
    title = safe_name(record[key]) if isinstance(record.get(key), str) else ""
    year = record[date][:4] if isinstance(record.get(date), str) else ""
    if not title or not re.fullmatch(r"[0-9]{4}", year):
        raise AgentError("invalid_mapping", "TMDB title or release year is unavailable")
    aliases = ()
    season, episodes, edition = None, (), None
    original = record.get("original_title" if kind == "movie" else "original_name")
    if isinstance(original, str) and (alias := safe_name(original)) and normalized(alias) != normalized(title):
        aliases = (alias,)
    if kind == "tv":
        season, episodes = mapping.get("season"), mapping.get("episodes")
        if (type(season) is not int or season < 0 or not isinstance(episodes, list)
                or not 1 <= len(episodes) <= 2 or any(type(n) is not int or n < 1 for n in episodes)
                or episodes != list(range(episodes[0], episodes[0] + len(episodes)))):
            raise AgentError("invalid_mapping", "Expected a season and one or two consecutive episodes")
        valid = {entry["episode_number"] for entry in tmdb.episodes(tmdb_id, season)
                 if isinstance(entry, dict) and type(entry.get("episode_number")) is int}
        if not set(episodes) <= valid:
            raise AgentError("invalid_mapping", "Episodes are missing from TMDB")
    if mapping.get("edition"):
        if kind != "movie" or not isinstance(mapping["edition"], str) or not safe_name(mapping["edition"]):
            raise AgentError("invalid_mapping", "Movie edition must be a non-empty label")
        edition = safe_name(mapping["edition"])
    return MediaIdentity(kind, tmdb_id, title, int(year), season, tuple(episodes), aliases, edition)


# TMDB episode group types that renumber episodes: absolute, DVD, digital, production, TV.
RENUMBERING_GROUPS = {2, 3, 4, 6, 7}


def rule_risks(tmdb, match, mode):
    """Reasons a filename-rule identification must be confirmed before it is trusted.

    A rule can parse S02E13 and find a TMDB season 2 with enough episodes while the release
    actually follows another numbering (split cours, absolute or DVD order). Such matches look
    valid, so the risk comes from metadata signals rather than from a failed lookup.
    """
    if mode == "never":
        return []
    risks = ["verification_required"] if mode == "always" else []
    if match.kind == "tv":
        if match.season == 0:
            risks.append("specials_numbering")
        groups = tmdb.episode_groups(match.tmdb_id)
        if any(group.get("type") in RENUMBERING_GROUPS for group in groups):
            risks.append("alternate_numbering")
    return risks


def target_for(path, match, existing=None, folder=None):
    label = f"{match.title} ({match.year})"
    if match.kind == "movie":
        edition = " {edition-" + match.edition + "}" if match.edition else ""
        return f"{folder or 'Movies'}/{label}/{label}{edition}{path.suffix.lower()}"
    season = match.season
    numbers = "-".join(f"E{number:02d}" for number in match.episodes)
    if existing:
        # Keep new episodes beside the show's existing folder and season naming.
        folder = existing["path"]
        label = folder.rsplit("/", 1)[-1]
        season_folder = existing["seasons"].get(season, f"Season {season:02d}")
        return f"{folder}/{season_folder}/{label} - S{season:02d}{numbers}{path.suffix.lower()}"
    return f"{folder or 'TV'}/{label}/Season {season:02d}/{label} - S{season:02d}{numbers}{path.suffix.lower()}"


def video_candidates(entries):
    """Index every video, including excluded siblings that can claim a subtitle."""
    videos = {}
    for root, name, value in entries:
        path = Path(name)
        if path.suffix.lower() in VIDEO:
            videos.setdefault((root, path.parent, path.stem.casefold()), []).append((path.stem, value))
    return videos


def subtitle_owner(root, path, videos):
    """Prefer the longest delimited stem, even when its video is excluded."""
    stem = path.stem
    ends = [m.start() for m in re.finditer(r"[. _-]", stem)] + [len(stem)]
    for end in reversed(ends):
        prefix = stem[:end]
        candidates = videos.get((root, path.parent, prefix.casefold()))
        if candidates:
            matches = [item for name, item in candidates if name == prefix]
            if not matches:
                matches = [item for _, item in candidates]
            return matches[0] if len(matches) == 1 else None, path.name[end:]
    return None, ""


def make_items(files, refs, mapping, mode, destinations=(), existing=None, libraries=()):
    refs = [MediaRef.from_record(ref) for ref in refs]
    planned = {}
    for index, ref in enumerate(refs):
        path = Path(ref.path)
        if path.suffix.lower() not in VIDEO:
            continue
        decision = mapping.get(index)
        if decision is None or decision == "ignore":
            continue
        work = (existing or {}).get((decision.kind, decision.tmdb_id))
        folder = None
        location = {"existing_work": work["path"]} if work else {}
        for destination in destinations if not work else ():
            if destination.get("type", decision.kind) != decision.kind:
                continue
            if destination.get("source", ref.root) != ref.root:
                continue
            if "tmdb_id" in destination and destination["tmdb_id"] != decision.tmdb_id:
                continue
            folder = destination["path"]
            location = {"destination": destination.get("name", destination["path"])}
            break
        target = target_for(path, decision, work, folder)
        if owner := owner_for(target, libraries):
            location["library"] = owner["name"]
        item = files.item(ref.root, ref.path, target, mode, **decision.record(), **location)
        if ref.fingerprint is not None and item.fingerprint != ref.fingerprint:
            raise AgentError("source_changed", f"Discovered file changed: {ref.path}")
        if ref.size is not None and item.fingerprint[2] != ref.size:
            raise AgentError("storage_unavailable", f"Download size has not stabilized: {ref.path}")
        planned[index] = item
    videos = video_candidates((ref.root, ref.path, planned.get(i)) for i, ref in enumerate(refs))
    items = list(planned.values())
    for ref in refs:
        path = Path(ref.path)
        if path.suffix.lower() not in SUBTITLE or ref.fingerprint is None:
            continue
        video, suffix = subtitle_owner(ref.root, path, videos)
        if video is not None:
            target = str(Path(video.target).with_suffix("")).replace("\\", "/")
            suffix = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", suffix)
            item = files.item(ref.root, ref.path, target + suffix,
                              mode, type=video.details["type"], video_target=video.target,
                              **{k: video.details[k] for k in ("library",) if k in video.details})
            if item.fingerprint != ref.fingerprint:
                raise AgentError("source_changed", f"Discovered subtitle changed: {ref.path}")
            if ref.size is not None and item.fingerprint[2] != ref.size:
                raise AgentError("storage_unavailable", f"Subtitle size has not stabilized: {ref.path}")
            items.append(item)
    return items
