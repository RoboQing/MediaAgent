"""Emby and Jellyfin library lists, file evidence and scoped refreshes."""

from pathlib import Path
from urllib.parse import quote, urlsplit

from ...domain import VIDEO, valid_section_id
from ...errors import AgentError
from ...i18n import msg
from ...paths.pathspace import PathSpace
from ...paths.topology import absolute
from .. import IndexedFiles
from ..http import HTTP, contains_secret, endpoint, secret
from . import MAX_PAGES, library_catalog, matching_targets, verification_targets


COLLECTIONS = {"movies": "movie", "tvshows": "show", "music": "artist", "photos": "photo"}
ITEM_TYPES = {"movie": "Movie", "tv": "Episode"}


def emby_base(url):
    base = url.rstrip("/")
    return base if urlsplit(base).path.lower().endswith("/emby") else base + "/emby"


def tmdb_id(row):
    ids = row.get("ProviderIds")
    if isinstance(ids, dict):
        values = [value for key, value in ids.items() if key.casefold() == "tmdb"]
        if len(values) == 1 and isinstance(values[0], str):
            return values[0]


class Emby:
    server_type = "emby"

    def __init__(self, settings, path_space=None, *, token=None):
        self.path_space = path_space or PathSpace()
        self.visible_root = settings.get("visible_root")
        self.token = secret(settings, "token") if token is None else token
        if not isinstance(self.token, str) or not self.token or not self.token.isascii() or not self.token.isprintable():
            raise AgentError("configuration", msg("provider_header"), details={"reason": "invalid_header"})
        base = endpoint(settings)
        if self.server_type == "emby":
            base = emby_base(base)
            self.headers = {"X-Emby-Token": self.token}
        else:
            key = quote(self.token, safe="")
            self.headers = {"Authorization": f'MediaBrowser Client="MediaAgent", Token="{key}"'}
        self.http = HTTP(base)

    def _sensitive(self, value):
        return contains_secret(value, [self.token])

    def _valid_id(self, key):
        return valid_section_id(key, self.server_type) and not self._sensitive(key)

    def _section(self, key):
        if not self._valid_id(key):
            raise AgentError("configuration", msg("media_server_id"))
        return key

    def _pages(self, path, **query):
        offset = 0
        total = None
        seen = set()
        for _ in range(MAX_PAGES):
            reply = self.http.json(path, headers=self.headers, query={**query, "StartIndex": offset, "Limit": 100})
            if not isinstance(reply, dict):
                raise AgentError("remote_error", msg("media_server_paging"))
            rows, count = reply.get("Items"), reply.get("TotalRecordCount")
            start = reply.get("StartIndex", offset)
            if (not isinstance(rows, list) or len(rows) > 100 or type(count) is not int
                    or type(start) is not int or start != offset or total is not None and total != count
                    or offset + len(rows) > count or not rows and offset < count):
                raise AgentError("remote_error", msg("media_server_paging"))
            if path == "/Items":
                for row in rows:
                    key = row.get("Id") if isinstance(row, dict) else None
                    if not self._valid_id(key) or key in seen:
                        raise AgentError("remote_error", msg("media_server_items"))
                    seen.add(key)
            total = count
            offset += len(rows)
            yield rows, offset == total
            if offset == total:
                return
        raise AgentError("remote_error", msg("media_server_paging"))

    def _folders(self):
        for rows, _ in self._pages("/Library/VirtualFolders/Query"):
            yield from rows

    def libraries(self, *, details=False):
        sections = []
        seen = set()
        for entry in self._folders():
            if not isinstance(entry, dict):
                raise AgentError("remote_error", msg("invalid_sections"))
            key = entry.get("ItemId", entry.get("Id"))
            collection = entry.get("CollectionType") or ""
            if (not self._valid_id(key) or entry.get("Id", key) != key or key in seen
                    or not isinstance(collection, str)):
                raise AgentError("remote_error", msg("invalid_sections"))
            seen.add(key)
            kind = COLLECTIONS.get(collection.casefold())
            if not kind or self._sensitive(kind):
                continue  # Mixed collections and unsupported types cannot establish a typed match.
            sections.append((kind, key, entry.get("Name", ""), entry.get("Locations", [])))
        if not details:
            return {(kind, key) for kind, key, _, _ in sections}
        return library_catalog(sections, self._sensitive)

    def _videos(self, kind, section):
        item_type = ITEM_TYPES[kind]
        for rows, last in self._pages("/Items", ParentId=self._section(section), IncludeItemTypes=item_type,
                                      Recursive="true", Fields="Path,MediaSources,ProviderIds"):
            if any(row.get("Type") != item_type for row in rows):
                raise AgentError("remote_error", msg("media_server_items"))
            yield rows, last

    def _files(self, row):
        if row.get("IsVirtualItem") or row.get("LocationType") in ("Virtual", "Remote", "Offline"):
            return
        sources = row.get("MediaSources") or [row]
        if not isinstance(sources, list):
            raise AgentError("remote_error", msg("media_server_items"))
        for part in sources:
            if not isinstance(part, dict) or part.get("IsRemote") or part.get("Protocol", "File") != "File":
                continue
            raw, size = part.get("Path"), part.get("Size")
            if type(size) is not int or not 0 <= size < 2**63:
                continue
            try:
                path = absolute(raw)
            except AgentError:
                continue
            if self._sensitive(raw) or self._sensitive(str(path)) or self._sensitive(str(size)):
                yield None, None
            elif path.suffix.lower() in VIDEO:
                yield path, size

    def indexed_files(self, kind, section):
        result = IndexedFiles([])
        for page, (rows, last) in enumerate(self._videos(kind, section), 1):
            result.has_items |= bool(rows)
            for video in rows:
                for path, size in self._files(video):
                    if path is None:
                        return IndexedFiles([], sensitive=True)
                    if len(result.files) == 200:
                        result.limited = True
                        return result
                    result.files.append((str(path), size))
            if last or page == 2:
                result.limited = not last
                return result

    def refresh(self, section):
        query = {"MetadataRefreshMode": "Default", "ImageRefreshMode": "Default"}
        headers, body = self.headers, None
        if self.server_type == "emby":
            query["Recursive"] = "true"
            body = b'{"ReplaceThumbnailImages":false}'
            headers = {**headers, "Content-Type": "application/json"}
        self.http.request(f"/Items/{self._section(section)}/Refresh", method="POST", query=query,
                          headers=headers, data=body)

    def _series_tmdb(self, section, series):
        pages = self._pages("/Items", ParentId=section, Ids=series, IncludeItemTypes="Series",
                            Recursive="true", Fields="ProviderIds")
        rows, last = next(pages)
        if last and len(rows) == 1 and rows[0].get("Id") == series and rows[0].get("Type") == "Series":
            return tmdb_id(rows[0])

    def _identified(self, section, video, item, path, shows, found):
        if not item.get("tmdb_id"):
            return False
        expected = str(item["tmdb_id"])
        if video["Type"] == "Movie":
            return tmdb_id(video) == expected
        season, first = video.get("ParentIndexNumber"), video.get("IndexNumber")
        last = first if video.get("IndexNumberEnd") is None else video["IndexNumberEnd"]
        series = video.get("SeriesId")
        episodes = item.get("episodes", ())
        if (type(season) is not int or season != item.get("season") or type(first) is not int
                or type(last) is not int or first > last or not self._valid_id(series)
                or first not in episodes or last not in episodes):
            return False
        # Episodes carry their own provider IDs. Only the parent series can attest the show identity.
        if series not in shows:
            shows[series] = self._series_tmdb(section, series)
        if shows[series] != expected:
            return False
        # One file can appear as a range or as separate episode entries at the same path.
        matched = found.setdefault((series, path, item["target"]), set())
        matched.update(number for number in episodes if first <= number <= last)
        return matched.issuperset(episodes)

    def verify(self, section, items, library, *, locations=None, folder=None):
        if locations is not None and not locations:
            return sorted(item["target"] for item in items if Path(item["target"]).suffix.lower() in VIDEO)
        remaining = []
        shows, found = {}, {}
        for kind, candidates, roots, wanted in verification_targets(self, items, library, locations):
            for rows, last in self._videos(kind, section):
                for video in rows:
                    for path, size in self._files(video):
                        if path is None:
                            continue
                        for item in matching_targets(candidates, roots, path, size):
                            if "fingerprint" in item and size != item["fingerprint"][2]:
                                continue
                            if self._identified(section, video, item, path, shows, found):
                                wanted.discard(item["target"])
                if last or not wanted:
                    break
            remaining.extend(sorted(wanted))
        return remaining


class Jellyfin(Emby):
    server_type = "jellyfin"

    def _folders(self):
        rows = self.http.json("/Library/VirtualFolders", headers=self.headers)
        if not isinstance(rows, list):
            raise AgentError("remote_error", msg("invalid_sections"))
        return rows
