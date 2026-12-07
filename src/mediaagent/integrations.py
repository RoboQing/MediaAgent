from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .domain import MediaIdentity
from .pathspace import PathSpace


class Downloader(Protocol):
    name: str
    category: str | None

    def map(self, save_path, filename): ...
    def torrent(self, torrent_hash): ...
    def torrents(self, **query): ...
    def files(self, torrent_hash): ...
    def completed(self, torrent_hash=None): ...
    def add_magnet(self, magnet, save_path): ...


class MetadataProvider(Protocol):
    def get(self, path, **query): ...
    def search(self, title, kind="movie", year=None): ...
    def episodes(self, tmdb_id, season): ...
    def episode_groups(self, tmdb_id): ...
    def episode_group(self, group_id): ...
    def excluded_adult(self, kind, tmdb_id): ...


@dataclass(frozen=True)
class ScrapeTarget:
    path: str
    identity: MediaIdentity


class Scraper(Protocol):
    asynchronous: bool

    def busy(self) -> bool: ...
    def submit(self, kind: str, targets: list[ScrapeTarget], library: Path, retry: bool = False): ...


class MediaServer(Protocol):
    def refresh(self, kinds): ...
    def verify(self, items, library): ...


class Integrations(Protocol):
    def downloader(self, name: str, settings: dict, roots: dict, path_space: PathSpace) -> Downloader: ...
    def metadata(self, settings: dict, language: str) -> MetadataProvider: ...
    def scraper(self, settings: dict, path_space: PathSpace) -> Scraper: ...
    def media_server(self, settings: dict, path_space: PathSpace) -> MediaServer: ...


class BuiltinIntegrations:
    def downloader(self, name, settings, roots, path_space):
        from .adapters import QBittorrent

        return QBittorrent(name, settings, roots, path_space)

    def metadata(self, settings, language):
        from .adapters import TMDB

        return TMDB(settings, language)

    def scraper(self, settings, path_space):
        from .scraping import LocalTMM, TMMHTTP

        if "url" in settings or "url_env" in settings:
            return TMMHTTP(settings, path_space)
        return LocalTMM(settings)

    def media_server(self, settings, path_space):
        from .adapters import Plex

        return Plex(settings, path_space)
