"""Protocols for external systems and the built-in clients that implement them."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..domain import MediaIdentity
from ..errors import AgentError
from ..i18n import msg
from ..paths.validation import relative
from ..paths.pathspace import PathSpace


class Downloader(Protocol):
    name: str
    category: str | None

    def map(self, save_path, filename): ...
    def torrent(self, torrent_hash): ...
    def torrents(self, **query): ...
    def files(self, torrent_hash): ...
    def completed(self, torrent_hash=None): ...
    def add_magnet(self, magnet, save_path): ...
    def api_version(self) -> str: ...


class MetadataProvider(Protocol):
    def get(self, path, **query): ...
    def poster(self, path: str) -> bytes: ...
    def search(self, title, kind="movie", year=None): ...
    def episodes(self, tmdb_id, season): ...
    def episode_groups(self, tmdb_id): ...
    def episode_group(self, group_id): ...
    def excluded_adult(self, kind, tmdb_id): ...


@dataclass(frozen=True)
class ScrapeTarget:
    path: str
    identity: MediaIdentity

    @classmethod
    def from_record(cls, item):
        return cls(item["target"], MediaIdentity.from_record(item))

    @property
    def folder(self):
        levels = 2 if self.identity.kind == "tv" else 1
        parts = relative(self.path).parts
        if len(parts) <= levels:
            raise AgentError("scrape_failed", msg("provider_tmm_folder"))
        return "/".join(parts[:-levels])


class Scraper(Protocol):
    asynchronous: bool

    def busy(self) -> bool: ...
    def submit(self, kind: str, targets: list[ScrapeTarget], library: Path, retry: bool = False) -> list[str]: ...
    def submit_one(self, target: ScrapeTarget, library: Path) -> str: ...


@dataclass
class IndexedFiles:
    files: list[tuple[str, int]]
    has_items: bool = False
    limited: bool = False
    sensitive: bool = False


class MediaServer(Protocol):
    def libraries(self, *, details=False): ...
    def indexed_files(self, kind: str, section: str) -> IndexedFiles: ...
    def refresh(self, section: str): ...
    def verify(self, section: str, items, library, *, locations=None, folder=None): ...


class ResourceSource(Protocol):
    """Catalog of authorized download candidates. Replies are untrusted."""

    def search(self, query: str, limit: int) -> dict: ...
    def item(self, resource_id: str) -> dict: ...


class Integrations(Protocol):
    def downloader(self, name: str, settings: dict, roots: dict, path_space: PathSpace) -> Downloader: ...
    def metadata(self, settings: dict, language: str) -> MetadataProvider: ...
    def scraper(self, settings: dict, path_space: PathSpace) -> Scraper: ...
    def media_server(self, settings: dict, path_space: PathSpace, *, token: str | None = None) -> MediaServer: ...
    def resources(self, settings: dict) -> ResourceSource: ...

    # Optional. Return "reachable", "local" or "configured" (an unprobed model backend), or raise.
    def probe(self, kind: str, settings: dict, timeout: float) -> str: ...


PROBE_PATHS = {"harness": "/", "qbittorrent": "/api/v2/app/webapiVersion", "tmdb": "/configuration", "tmm": "/api/system",
               "plex": "/identity", "model": "/models", "transmission": "/transmission/web/", "deluge": "/",
               "jellyfin": "/System/Info/Public", "emby": "/System/Info/Public"}


class BuiltinIntegrations:
    def probe(self, kind, settings, timeout):
        """Check that a service answers without signing in, so probes never count as failed logins.

        Any HTTP reply, including an authorization error, means the service is reachable.
        """
        from ..errors import AgentError
        from .http import HTTP, endpoint

        if kind == "tmm" and "url" not in settings and "url_env" not in settings:
            from .scrapers.tmm import local_tmm_ready
            if not local_tmm_ready(settings):
                raise AgentError("configuration", msg("tmm_executable"))
            return "local"
        if kind == "model" and "url" not in settings and "url_env" not in settings:
            return "configured"
        base = endpoint(settings, "https://api.themoviedb.org/3" if kind == "tmdb" else None)
        try:
            provider = settings.get("type", kind) if kind in {"plex", "qbittorrent"} else kind
            if provider == "emby":
                from .media_servers.emby import emby_base
                base = emby_base(base)
            probe = HTTP(base, timeout=timeout)
            path = PROBE_PATHS[provider]
            if provider == "transmission" and probe.url.endswith(("/transmission", "/rpc")):
                path = "" if probe.url.endswith("/rpc") else "/web/"
            elif provider == "deluge" and probe.url.endswith("/json"):
                path = ""
            probe.request(path)
        except AgentError as exc:
            if exc.code not in {"remote_error", "remote_quota"}:
                raise
        return "reachable"

    def downloader(self, name, settings, roots, path_space):
        from .downloaders.qbittorrent import QBittorrent

        provider = settings.get("type", "qbittorrent")
        if provider == "qbittorrent":
            return QBittorrent(name, settings, roots, path_space)
        from .downloaders.rpc import Deluge, Transmission
        client = {"transmission": Transmission, "deluge": Deluge}[provider]
        return client(name, settings, roots, path_space)

    def metadata(self, settings, language):
        from .metadata.tmdb import TMDB

        return TMDB(settings, language)

    def scraper(self, settings, path_space):
        from .scrapers.tmm import LocalTMM, TMMHTTP

        if "url" in settings or "url_env" in settings:
            return TMMHTTP(settings, path_space)
        return LocalTMM(settings)

    def media_server(self, settings, path_space, *, token=None):
        from .media_servers.plex import Plex

        provider = settings.get("type", "plex")
        if provider == "plex":
            return Plex(settings, path_space, token=token)
        from .media_servers.emby import Emby, Jellyfin
        client = {"emby": Emby, "jellyfin": Jellyfin}[provider]
        return client(settings, path_space, token=token)

    def resources(self, settings):
        from .resources import HTTPResourceSource

        return HTTPResourceSource(settings)
