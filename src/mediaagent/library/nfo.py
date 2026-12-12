"""Reading and seeding NFO sidecars. NFO content is untrusted: reads are size-limited and reject DTDs."""

import re
from pathlib import Path
from xml.etree import ElementTree

from ..domain import VIDEO


SEED_MARKER = "mediaagent-seed"


def normalized(value):
    return re.sub(r"[^\w]+", "", value.casefold()).replace("_", "")


def parse_nfo(path):
    if not path.is_file() or path.is_symlink():
        return None
    with path.open("rb") as handle:
        data = handle.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024 or b"<!DOCTYPE" in data.upper():
        raise ElementTree.ParseError("Unsupported NFO content")
    return ElementTree.fromstring(data)


def read_nfo(path):
    try:
        return parse_nfo(path)
    except ElementTree.ParseError:
        return None


def seed_nfo(kind, tmdb_id, title, year):
    """Minimal NFO that hands MediaAgent's verified identity to the scraper before it first imports a folder."""
    root = ElementTree.Element("tvshow" if kind == "tv" else "movie", {"source": SEED_MARKER})
    ElementTree.SubElement(root, "title").text = title
    ElementTree.SubElement(root, "year").text = str(year)
    ElementTree.SubElement(root, "uniqueid", {"type": "tmdb", "default": "true"}).text = str(tmdb_id)
    ElementTree.SubElement(root, "tmdbid").text = str(tmdb_id)
    return b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ElementTree.tostring(root, "utf-8") + b"\n"


def scraped_nfo(path):
    """An NFO written by the scraper: a MediaAgent seed only carries identity, not scraped metadata."""
    data = read_nfo(path)
    return None if data is None or data.get("source") == SEED_MARKER else data


def work_nfo(item, library):
    path = library / item["target"]
    if item.get("type") == "tv":
        return scraped_nfo(path.parent.parent / "tvshow.nfo")
    return next((data for data in (scraped_nfo(path.with_suffix(".nfo")), scraped_nfo(path.parent / "movie.nfo"))
                 if data is not None and data.tag == "movie"), None)


def language_mismatches(items, library):
    """Scraped titles that differ from the TMDB title in the library language.

    TMDB returns the original title when a translation is missing, so equal titles in that case
    still match. A mismatch usually means the scraper is set to another language.
    """
    result, seen = [], set()
    for item in items:
        if Path(item["target"]).suffix.lower() not in VIDEO or not item.get("title") or not item.get("tmdb_id"):
            continue
        data = work_nfo(item, library)
        if data is None:
            continue
        found = data.findtext("title", "").strip()
        key = (item.get("type"), item["tmdb_id"])
        if key in seen or not found or normalized(found) == normalized(item["title"]):
            continue
        seen.add(key)
        result.append({"target": item["target"], "expected": item["title"], "found": found})
    return result


def matching_nfos(item, library):
    """Paths of scraped sidecars that verify this organized video."""
    path = library / item["target"]
    if item.get("type") == "tv":
        episode_path = path.with_suffix(".nfo")
        episode = read_nfo(episode_path)
        if (episode is None or episode.tag != "episodedetails" or episode.findtext("season") != str(item.get("season"))
                or episode.findtext("episode") not in {str(n) for n in item.get("episodes", [])}):
            return []
        candidates = [path.parent.parent / "tvshow.nfo"]
        tag = "tvshow"
    else:
        candidates = [path.with_suffix(".nfo"), path.parent / "movie.nfo"]
        tag = "movie"
    matches = []
    for candidate in candidates:
        root = scraped_nfo(candidate)
        if root is not None and root.tag == tag and (not item.get("tmdb_id") or str(item["tmdb_id"]) in {
                root.findtext("tmdbid"), root.findtext("uniqueid[@type='tmdb']")}):
            if tag == "tvshow":
                return [episode_path, candidate]
            matches.append(candidate)
    return matches


def missing_metadata(items, library):
    return [item["target"] for item in items if Path(item["target"]).suffix.lower() in VIDEO
            and not matching_nfos(item, library)]
