import re
import json
import subprocess
from pathlib import Path
from xml.etree import ElementTree
from .config import AgentError
from .files import VIDEO, relative
from .http_client import HTTP, endpoint, secret
from .integrations import ScrapeTarget
from .pathspace import PathSpace


SEED_MARKER = "mediaagent-seed"
TMM_REGIONAL = {"es_MX", "fr_CA", "pt_BR", "zh_CN", "zh_HK", "zh_SG", "zh_TW"}  # TMM 5.3.5 MediaLanguages


def normalized(value):
    return re.sub(r"[^\w]+", "", value.casefold()).replace("_", "")


def read_nfo(path):
    if not path.is_file() or path.is_symlink():
        return None
    with path.open("rb") as handle:
        data = handle.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024 or b"<!DOCTYPE" in data.upper():
        return None
    try:
        return ElementTree.fromstring(data)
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


def tmm_language(language):
    """TMM scraper language for a library language: zh-CN -> zh_CN, en-US -> en."""
    regional = language.replace("-", "_")
    return regional if regional in TMM_REGIONAL else language.split("-")[0]


def missing_metadata(items, library):
    missing = []
    for item in items:
        path = library / item["target"]
        if path.suffix.lower() not in VIDEO:
            continue
        if item.get("type") == "tv":
            episode = read_nfo(path.with_suffix(".nfo"))
            show = scraped_nfo(path.parent.parent / "tvshow.nfo")
            if (episode is None or episode.tag != "episodedetails" or show is None
                    or episode.findtext("season") != str(item.get("season"))
                    or episode.findtext("episode") not in {str(n) for n in item.get("episodes", [])}):
                missing.append(item["target"])
                continue
            candidates = [show]
        else:
            candidates = [scraped_nfo(path.with_suffix(".nfo")), scraped_nfo(path.parent / "movie.nfo")]
        if not any(root is not None and root.tag == ("tvshow" if item.get("type") == "tv" else "movie")
                   and (not item.get("tmdb_id") or str(item["tmdb_id"]) in {
                       root.findtext("tmdbid"), root.findtext("uniqueid[@type='tmdb']")})
                   for root in candidates):
            missing.append(item["target"])
    return missing


class TMMHTTP:
    asynchronous = True

    def __init__(self, settings, path_space=None):
        self.path_space = path_space or PathSpace()
        self.http = HTTP(endpoint(settings), timeout=settings.get("request_timeout", 20))
        self.headers = {"api-key": secret(settings, "key")}
        self.visible_root = settings.get("visible_root")

    def busy(self):
        result = self.http.json("/api/system", headers=self.headers)
        data = result.get("data", {})
        if data.get("state") != "RUNNING" or type(data.get("busy")) is not bool:
            raise AgentError("scrape_failed", "TMM HTTP status is unavailable or TMM is shutting down")
        return data["busy"]

    def submit(self, kind: str, targets: list[ScrapeTarget], library: Path, retry: bool = False):
        """Import and scrape the planned work folders.

        The first submission imports new folders by path (scope "show" ignores shows TMM has not
        imported yet) and scrapes what the import found. TMM then takes the TMDB id from the seed
        NFO instead of searching by folder title. A retry re-reads NFOs, so items TMM imported
        before the seed existed pick up the id, and scrapes the folders by path.
        """
        if kind not in {"tv", "movie"} or not targets:
            raise AgentError("scrape_failed", "TMM requires planned video targets")
        levels = 2 if kind == "tv" else 1
        folders = set()
        for target in targets:
            if target.identity.kind != kind:
                raise AgentError("scrape_failed", "Scrape target identity conflicts with its media type")
            parts = relative(target.path).parts
            if len(parts) <= levels:
                raise AgentError("scrape_failed", "TMM target has no folder below the library root")
            folders.add(str(self.path_space.library_path("tmm", library, "/".join(parts[:-levels]), self.visible_root)))
        module = "tvshow" if kind == "tv" else "movie"
        paths = {"name": "path", "args": sorted(folders)}
        scrape = {"action": "scrape", "scope": paths if retry else {"name": "new"}}
        if kind == "movie":
            scrape["args"] = {"scraper": "tmdb"}  # TV scrape takes no scraper argument
        body = [{"action": "update", "scope": paths}]
        if retry:
            # A path scope for readNfo selects data sources, not item folders, so re-read all NFOs.
            body.append({"action": "readNfo", "scope": {"name": "all"}})
        body.append(scrape)
        self.http.request(f"/api/{module}", data=json.dumps(body).encode(),
                          headers={**self.headers, "Content-Type": "application/json"})


def scrape_cli(settings, kinds):
    for kind in sorted(kinds):
        command = [settings["executable"], "movie" if kind == "movie" else "tvshow", "-u", "-n"]
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=settings.get("timeout", 600))
        except (OSError, subprocess.SubprocessError) as exc:
            raise AgentError("scrape_failed", f"TMM CLI failed for {kind}") from exc


class LocalTMM:
    asynchronous = False

    def __init__(self, settings):
        self.settings = settings

    def busy(self):
        return False

    def submit(self, kind: str, targets: list[ScrapeTarget], library: Path, retry: bool = False):
        if any(target.identity.kind != kind for target in targets):
            raise AgentError("scrape_failed", "Scrape target identity conflicts with its media type")
        scrape_cli(self.settings, (kind,))
