"""tinyMediaManager scrapers: the HTTP API client and the local command line."""

import json
import math
import shutil
import subprocess
import time
from functools import partial
from pathlib import Path
from ...errors import AgentError, SettingError, settings_catalog
from ..http import HTTP, endpoint, secret
from ..probe_http import PROBE_TIMEOUT, ProbeHTTP
from .. import ScrapeTarget
from ...paths.pathspace import PathSpace


TMM_REGIONAL = {"es_MX", "fr_CA", "pt_BR", "zh_CN", "zh_HK", "zh_SG", "zh_TW"}  # TMM 5.3.5 MediaLanguages


def tmm_language(language):
    """TMM scraper language for a library language: zh-CN -> zh_CN, en-US -> en."""
    regional = language.replace("-", "_")
    return regional if regional in TMM_REGIONAL else language.split("-")[0]


def tmm_probe_timeout(settings):
    timeout = settings.get("request_timeout", 20)
    if type(timeout) not in (float, int) or timeout <= 0 or (isinstance(timeout, float) and not math.isfinite(timeout)):
        raise SettingError("configuration", "tmm.request_timeout", "请填写大于零的超时秒数。")
    return min(timeout, PROBE_TIMEOUT)


TMM_PROBE_TIMEOUT_MESSAGE = "TMM 连接测试超时，请稍后再试。"


def tmm_busy_message():
    what, _, fix, *_ = settings_catalog()["jobExplanations"]["tmm_busy"]
    return what + fix


def probe_tmm(scraper, timeout):
    if isinstance(scraper, TMMHTTP):
        client = ProbeHTTP(scraper.http.url, timeout)
        deadline = client.deadline
        busy = partial(scraper.read_busy, client)
    else:
        busy = scraper.busy
        deadline = time.monotonic() + timeout

    for attempt in range(3):
        if time.monotonic() >= deadline:
            if attempt == 0:
                raise SettingError("verification_failed", "tmm", TMM_PROBE_TIMEOUT_MESSAGE)
            break
        try:
            if not busy():
                return
        except AgentError as exc:
            if exc.code == "remote_unavailable" and time.monotonic() >= deadline:
                raise SettingError("verification_failed", "tmm", TMM_PROBE_TIMEOUT_MESSAGE) from None
            if exc.code != "busy":
                raise
        remaining = deadline - time.monotonic()
        if attempt < 2 and remaining > 0:
            time.sleep(min(0.15, remaining / 2))
    raise SettingError("tmm_busy", "tmm", tmm_busy_message())


class TMMHTTP:
    asynchronous = True

    def __init__(self, settings, path_space=None):
        self.path_space = path_space or PathSpace()
        self.timeout = settings.get("request_timeout", 20)
        self.deadline = settings.get("request_deadline")
        self.http = HTTP(endpoint(settings), timeout=self.timeout)
        self.headers = {"api-key": secret(settings, "key")}
        self.visible_root = settings.get("visible_root")
        self.folder_scope = settings.get("folder_scope") is True

    def _bound_request(self):
        if self.deadline is not None:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise AgentError("busy", "测试刮削等待超时。")
            self.http.timeout = min(self.timeout, remaining)

    def busy(self):
        self._bound_request()
        return self.read_busy(self.http)

    def read_busy(self, client):
        result = client.json("/api/system", headers=self.headers)
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, dict) or data.get("state") != "RUNNING" or type(data.get("busy")) is not bool:
            raise AgentError("scrape_failed", "TMM HTTP status is unavailable or TMM is shutting down")
        return data["busy"]

    def submit(self, kind: str, targets: list[ScrapeTarget], library: Path, retry: bool = False):
        """Import and scrape the planned work folders.

        Without a TMM library view, update all sources and scrape outstanding items.
        With a view, the first submission imports new folders by path (scope "show" ignores shows TMM has not
        imported yet) and scrapes what the import found. TMM then takes the TMDB id from the seed
        NFO instead of searching by folder title. A retry re-reads NFOs, so items TMM imported
        before the seed existed pick up the id, and scrapes the folders by path.
        """
        return self._submit(kind, targets, library, by_path=retry, read_nfo=retry)

    def submit_one(self, target, library):
        """Submit a test and return the folder used to report its result."""
        folders = self._submit(target.identity.kind, [target], library, by_path=True, read_nfo=False)
        return folders[0] if folders else str(library / target.folder)

    def _submit(self, kind, targets, library, *, by_path, read_nfo):
        if kind not in {"tv", "movie"} or not targets:
            raise AgentError("scrape_failed", "TMM requires planned video targets")
        scoped = self.folder_scope
        folders = set()
        for target in targets:
            if target.identity.kind != kind:
                raise AgentError("scrape_failed", "Scrape target identity conflicts with its media type")
            folder = target.folder
            if not scoped:
                continue
            try:
                visible = self.path_space.library_path("tmm", library, folder, self.visible_root)
            except AgentError as exc:
                setting = "pathspace" if self.path_space.has_view("tmm") else "tmm.visible_root"
                raise SettingError(exc.code, setting, "请修正 TMM 的媒体库路径视图，使其覆盖所选文件夹。") from exc
            folders.add(str(visible))
        module = "tvshow" if kind == "tv" else "movie"
        paths = {"name": "path", "args": sorted(folders)}
        update_scope = paths if scoped else {"name": "all"}
        scrape_scope = paths if by_path else {"name": "new"}
        scrape = {"action": "scrape", "scope": scrape_scope if scoped else {"name": "unscraped"}}
        if kind == "movie":
            scrape["args"] = {"scraper": "tmdb"}  # TV scrape takes no scraper argument
        body = [{"action": "update", "scope": update_scope}]
        if read_nfo:
            # A path scope for readNfo selects data sources, not item folders, so re-read all NFOs.
            body.append({"action": "readNfo", "scope": {"name": "all"}})
        body.append(scrape)
        self._bound_request()
        self.http.request(f"/api/{module}", data=json.dumps(body).encode(),
                          headers={**self.headers, "Content-Type": "application/json"})
        return paths["args"]


def local_tmm_ready(settings):
    executable = settings.get("executable")
    return bool(executable and shutil.which(executable))


def scrape_cli(settings, kinds):
    executable = settings.get("executable")
    if not executable:
        raise AgentError("configuration", "未配置 TMM，请填写服务地址或可执行文件路径。")
    for kind in sorted(kinds):
        command = [executable, "movie" if kind == "movie" else "tvshow", "-u", "-n"]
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
        return []  # local TMM scans the entire library

    def submit_one(self, target, library):
        raise AgentError("invalid_state", "本地命令模式无法只刮削单个条目")
