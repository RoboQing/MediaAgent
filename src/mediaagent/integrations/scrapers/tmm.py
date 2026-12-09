"""tinyMediaManager scrapers: the HTTP API client and the local command line."""

import json
import shutil
import subprocess
from pathlib import Path
from ...errors import AgentError
from ...paths.validation import relative
from ..http import HTTP, endpoint, secret
from .. import ScrapeTarget
from ...paths.pathspace import PathSpace


TMM_REGIONAL = {"es_MX", "fr_CA", "pt_BR", "zh_CN", "zh_HK", "zh_SG", "zh_TW"}  # TMM 5.3.5 MediaLanguages


def tmm_language(language):
    """TMM scraper language for a library language: zh-CN -> zh_CN, en-US -> en."""
    regional = language.replace("-", "_")
    return regional if regional in TMM_REGIONAL else language.split("-")[0]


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


def local_tmm_ready(settings):
    return bool(settings.get("executable") and shutil.which(settings["executable"]))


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
