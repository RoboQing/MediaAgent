"""A small offline NAS for photographing real setup, review and troubleshooting flows."""

import json
import os
import re
import sys
import time
from contextlib import contextmanager, ExitStack
from pathlib import Path
from unittest.mock import patch

from mediaagent.app.overview import compose_volumes
from mediaagent.config.catalog import TMM_PENDING_MINUTES
from mediaagent.integrations import BuiltinIntegrations, IndexedFiles
from mediaagent.integrations.http import HTTP
from mediaagent.integrations.probe_http import ProbeHTTP

from .model_server import call, model_server
from .service_fakes import DownloaderHTTP, FakeMediaServer, FakeScraper, model_prices

MODEL = "home-chat"
MODEL_URL = "http://model.invalid/v1"
QB_URL = "http://qbittorrent:8080"
NAS_MEDIA = "/volume1/media"
NAS_DOWNLOADS = "/volume1/downloads"
MOVIE_FOLDER = "电影"
TV_FOLDER = "剧集"
EXISTING = "已有电影"
QUESTION = "请核对《沙丘》的年份和版本。"
ANSWER = "打开「设置」，选择「AI 助手」。在「花费」里可以查看累计、本月和今日的估算费用。"
FILES = (
    "流浪地球.2019.mkv", "沙丘.2021.mkv", "千与千寻.2001.mkv", "盗梦空间.2010.mkv",
    "绝命毒师.S01", "葬送的芙莉莲.S01E05-E06.mkv", "发行说明.txt",
)
MOVIES = [(535167, "流浪地球", 2019), (438631, "沙丘", 2021), (841, "沙丘", 1984),
          (693134, "沙丘2", 2024), (191720, "佐杜洛夫斯基的沙丘", 2013), (129, "千与千寻", 2001), (27205, "盗梦空间", 2010)]
SHOWS = [(1396, "绝命毒师", 2008), (209867, "葬送的芙莉莲", 2023)]


class Metadata:
    def records(self, kind):
        for ident, title, year in MOVIES if kind == "movie" else SHOWS:
            if kind == "movie":
                yield {"id": ident, "title": title, "release_date": f"{year}-01-01",
                       "original_title": "Dune" if title == "沙丘" else title}
            else:
                yield {"id": ident, "name": title, "first_air_date": f"{year}-01-01"}

    def search(self, title, kind, year=None):
        return [r for r in self.records(kind) if title in r.get("title", r.get("name", ""))]

    def get(self, path):
        if path == "/configuration":
            return {"images": {}}
        _, kind, ident = path.split("/")
        return next((r for r in self.records(kind) if str(r["id"]) == ident), {})

    def episodes(self, tmdb_id, season):
        return [{"episode_number": n} for n in range(1, 8)]

    def episode_groups(self, tmdb_id):
        return []

    def excluded_adult(self, kind, tmdb_id):
        return False


def download_files(name):
    if name == FILES[4]:
        return [f"{name}/{name}E{n:02}.mkv" for n in range(1, 8)]
    return [name]


class Downloads(DownloaderHTTP):
    def json(self, path, *, headers, query):
        assert self.authenticated
        torrents = [(f"{n:040x}", name) for n, name in enumerate(FILES, 1)]
        if path.endswith("/files"):
            return [{"name": name, "size": 4, "priority": 1, "progress": 1}
                    for name in download_files(dict(torrents)[query["hash"]])]
        assert path.endswith("/torrents/info")
        if query.get("offset"):
            return []
        return [{"name": name, "hash": digest, "save_path": "/downloads", "progress": 1,
                 "state": "uploading", "amount_left": 0, "size": 4 * len(download_files(name)), "added_on": 1, "completion_on": 2}
                for digest, name in torrents if digest == query.get("hashes", digest)]


class Scraper(FakeScraper):
    asynchronous = True

    def submit(self, kind, targets, library, retry=False):
        # Scan all data sources without producing a matching NFO.
        return []


class Plex(FakeMediaServer):
    def indexed_files(self, kind, section):
        return IndexedFiles([])

    def libraries(self, *, details=False):
        if not details:
            return super().libraries()
        return {"complete": True, "sections": [
            {"type": kind, "id": ident, "title": title, "locations": ["/media/" + title]}
            for kind, ident, title in (("movie", "1", MOVIE_FOLDER), ("show", "2", TV_FOLDER))]}


class Integrations(BuiltinIntegrations):
    def metadata(self, settings, language):
        return Metadata()

    def probe(self, kind, settings, timeout):
        return "reachable"

    def scraper(self, settings, path_space):
        return Scraper()

    def media_server(self, settings, path_space):
        return Plex({("movie", "1"), ("show", "2")})


def respond(body):
    names = [tool["function"]["name"] for tool in body.get("tools", [])]
    if names == ["check_connection"]:
        return call("check_connection")
    if "setup_status" in names:
        if body["messages"][-1]["role"] != "tool":
            return call("setup_status")
        return {"content": json.dumps({"reply": ANSWER})}
    return {"content": json.dumps({"status": "needs_input", "question": QUESTION})}


class GuidePaths:
    """Translate the guide's two local folders only at the Web capability boundary."""

    settings = ("library.path", "sources.downloads")
    fields = {*settings, "path", "library_path", "library", "local", "mediaagent", "source", "target", "recommended_library"}

    def __init__(self, root):
        self.library = root / "media"
        self.downloads = root / "downloads"
        self.roots = ((Path(NAS_MEDIA), self.library), (Path(NAS_DOWNLOADS), self.downloads))

    def web_result(self, name, value):
        result = self.translate(value)
        if name == "suggest_mounts":
            result["compose"] = compose_volumes(result["mounts"])
        return result

    def translate(self, value, *, incoming=False, key=None):
        if isinstance(value, dict):
            # settings_update sends {key, value}, settings_show returns {key: {value}}.
            setting = value.get("key", key)
            field = setting if setting in self.settings else None
            result = {k: self.translate(v, incoming=incoming, key=field if k == "value" else k)
                      for k, v in value.items()}
            if not incoming and value.get("code") == "tmm_data_source" and "fix" in value:
                result["fix"] = re.sub(re.escape(str(self.library)) + r"(?=/|、|。|[., ]|$)", NAS_MEDIA, value["fix"])
            return result
        if isinstance(value, list):
            return [self.translate(v, incoming=incoming, key=key) for v in value]
        if not isinstance(value, str) or key not in self.fields:
            return value
        path = Path(value)
        for alias, folder in self.roots:
            source, target = (alias, folder) if incoming else (folder, alias)
            if path.is_relative_to(source):
                relative = path.relative_to(source)
                if ".." in relative.parts:
                    raise ValueError("Invalid demo path")
                return str(target / relative)
        return value


@contextmanager
def demo(root, language):
    """A single capture run uses one set of sample metadata across all fake services."""
    with ExitStack() as stack:
        if language == "en":
            stack.enter_context(patch.multiple(
                sys.modules[__name__], MOVIE_FOLDER="Movies", TV_FOLDER="TV", EXISTING="Example Movie",
                QUESTION="Check the year and edition of Dune.",
                ANSWER="Open Settings and select AI assistant. Under Cost, you can see estimates for today, this month and all time.",
                FILES=("The Wandering Earth.2019.mkv", "Dune.2021.mkv", "Spirited Away.2001.mkv",
                       "Inception.2010.mkv", "Breaking Bad.S01", "Frieren.S01E05-E06.mkv", "Release notes.txt"),
                MOVIES=[(535167, "The Wandering Earth", 2019), (438631, "Dune", 2021), (841, "Dune", 1984),
                        (693134, "Dune Part Two", 2024), (191720, "Jodorowsky's Dune", 2013),
                        (129, "Spirited Away", 2001), (27205, "Inception", 2010)],
                SHOWS=[(1396, "Breaking Bad", 2008), (209867, "Frieren", 2023)]))
        yield stack.enter_context(_nas(root, language))


@contextmanager
def _nas(root, language):
    from .live_server import make_service

    paths = GuidePaths(root)
    downloads, library = paths.downloads, paths.library
    downloads.mkdir()
    for name in FILES:
        for filename in download_files(name):
            path = downloads / filename
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"demo")
    movie = library / MOVIE_FOLDER / f"{EXISTING} (2018)"
    movie.mkdir(parents=True)
    (movie / f"{EXISTING}.mkv").touch()
    show = "Example Series" if language == "en" else "已有剧集"
    (library / TV_FOLDER / f"{show} (2018)" / "Season 01").mkdir(parents=True)
    private = root / "private"
    private.mkdir()
    with ExitStack() as stack:
        enter = stack.enter_context
        model = enter(model_server())
        model.respond = respond

        def local_model(url, timeout):
            assert url == MODEL_URL
            return HTTP(model.url + "/v1", timeout)

        enter(patch.dict(os.environ, MEDIAAGENT_SECRET_DIR=str(private), GUIDE_TOKEN="fixture",
                         NO_PROXY="127.0.0.1,localhost"))
        enter(patch("mediaagent.intelligence.HTTP", local_model))
        enter(patch("mediaagent.intelligence.ProbeHTTP", side_effect=lambda url, timeout:
                    ProbeHTTP(model.url + "/v1", timeout, direct=True)))
        enter(patch("mediaagent.app.overview.list_models", return_value=model_prices(MODEL)))
        enter(patch("mediaagent.app.inspection.mount_candidates", return_value=[
            {"path": str(library)}, {"path": str(downloads)}]))
        enter(patch("mediaagent.integrations.downloaders.qbittorrent.HTTP", Downloads))
        enter(patch("mediaagent.app.service_discovery.probe_candidate", side_effect=lambda kind, url: url == QB_URL))

        def factory(directory, port, model_url, web_settings):
            settings = f"""
[sources]
downloads = "{downloads}"
[library]
language = "{'en-US' if language == 'en' else 'zh-CN'}"
[tmdb]
url = "http://metadata.invalid"
token_env = "GUIDE_TOKEN"
[tmm]
url = "http://tmm.invalid"
key_env = "GUIDE_TOKEN"
[plex]
url = "http://plex.invalid"
token_env = "GUIDE_TOKEN"
[automation]
sync_downloads = false
"""
            service = make_service(directory, port, web_settings=settings, integrations=Integrations())
            invoke = service.invoke

            def dispatch(name, arguments, audience="operator", *args, **kwargs):
                if audience != "web":
                    return invoke(name, arguments, audience, *args, **kwargs)
                if name in {"browse_storage", "inspect_library_folders", "adopt_download_folder", "settings_update"}:
                    arguments = paths.translate(arguments, incoming=True)
                result = invoke(name, arguments, audience, *args, **kwargs)
                return paths.web_result(name, result)

            service.invoke = dispatch
            return service

        yield factory, library, downloads


def seed_reviews(service):
    # The adapter filters the text-only torrent before admitting work.
    service.settings_update("recognition.verify", "always")
    service.notify_download("qbittorrent", f"{2:040x}")
    service.tick()
    service.settings_update("recognition.verify", "auto")
    result = service.sync()
    assert not result["errors"] and len(result["jobs"]) == len(FILES) - 1, result
    jobs = {service.store.job(j)["body"]["download"]["name"]: j for j in result["jobs"]}
    assert FILES[-1] not in jobs
    service.tick()
    return jobs


def fail_scrape(service, name):
    service.save_settings({"permissions.create_links": True, "permissions.scrape_metadata": True})
    job = service.submit_goal("organize_and_scrape", [{"root": "downloads", "path": name}],
                              approval="manual", execution="apply")["id"]
    service.tick()
    service.resume_task(job, approve=True, expected_plan_id=service.store.job(job)["plan"])
    service.tick()  # Apply the approved plan.
    service.tick()  # Submit to TMM and start the bounded wait.
    with patch("time.time", return_value=time.time() + TMM_PENDING_MINUTES * 60):
        service.tick()
    return job
