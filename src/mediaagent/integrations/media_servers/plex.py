"""Plex media server client: library refresh and indexed path verification."""

from itertools import islice
from pathlib import Path
from xml.etree import ElementTree
from ...i18n import msg
from ...errors import AgentError, settings_catalog
from ...domain import VIDEO, valid_section_id
from ...paths.pathspace import PathSpace
from ...paths.topology import absolute
from . import MAX_PAGES, SECTION_TYPES, library_catalog, matching_targets, verification_targets
from .. import IndexedFiles
from ..http import HTTP, contains_secret, endpoint, secret


class Plex:
    def __init__(self, settings, path_space=None, *, token=None):
        self.path_space = path_space or PathSpace()
        self.http = HTTP(endpoint(settings))
        self.headers = {"X-Plex-Token": secret(settings, "token") if token is None else token}
        self.visible_root = settings.get("visible_root")

    @staticmethod
    def section(value):
        if not valid_section_id(value, "plex"):
            raise AgentError("configuration", settings_catalog()["libraryMessages"]["section"])
        return value

    def _contains_token(self, value):
        return contains_secret(value, [self.headers["X-Plex-Token"]])

    def _section_identity(self, entry):
        kind, key = entry.get("type"), entry.get("key")
        if (kind in SECTION_TYPES and valid_section_id(key, "plex")
                and not self._contains_token(kind) and not self._contains_token(key)):
            return kind, key
        return None

    def libraries(self, *, details=False):
        """Keep the verification contract and optionally return bounded section details."""
        payload = self.http.request("/library/sections", headers=self.headers)
        root = self.container(payload)
        if not details:
            return {identity for entry in root.iterfind("Directory") if (identity := self._section_identity(entry))}
        rows = []
        complete = True
        for entry in root.iterfind("Directory"):
            identity = self._section_identity(entry)
            if identity is None:
                complete = False
                continue
            paths = [node.get("path", "") for node in islice(entry.iterfind("Location"), 33)]
            rows.append((*identity, entry.get("title", ""), paths))
        total = root.get("totalSize")
        if total is not None and (not total.isascii() or not total.isdigit() or len(total) > 12
                                  or int(total) > len(root.findall("Directory"))):
            complete = False
        return library_catalog(rows, self._contains_token, complete=complete)

    @staticmethod
    def container(payload):
        try:
            root = ElementTree.fromstring(payload)
        except ElementTree.ParseError:
            raise AgentError("remote_error", msg("plex_libraries_invalid")) from None
        if root.tag != "MediaContainer":
            raise AgentError("remote_error", msg("plex_libraries_invalid"))
        return root

    def _index_pages(self, kind, section, *, verify=False):
        offset = 0
        query = {"type": 1 if kind == "movie" else 4}
        if verify:
            query["includeGuids"] = 1
        for _ in range(MAX_PAGES if verify else 2):
            headers = {**self.headers, "X-Plex-Container-Start": str(offset), "X-Plex-Container-Size": "100"}
            root = self.container(self.http.request(f"/library/sections/{section}/all",
                                  headers=headers, query=query))
            videos = list(islice(root.iterfind("Video"), 101))
            total = root.get("totalSize")
            if total is not None and (not total.isascii() or not total.isdigit() or len(total) > 12):
                raise AgentError("remote_error", msg("plex_paging"))
            if len(videos) > 100:
                if verify:
                    raise AgentError("remote_error", msg("plex_paging"))
                yield videos[:100], False
                return
            offset += len(videos)
            last = offset >= int(total) if total is not None else len(videos) < 100
            if not videos and not last:
                raise AgentError("remote_error", msg("plex_paging"))
            yield videos, last
            if last:
                return
        if verify:
            raise AgentError("remote_error", msg("plex_paging"))

    def indexed_files(self, kind, section):
        """Read at most 200 parts per section, including multipart videos."""
        result = IndexedFiles([])
        remaining = 200
        for videos, last in self._index_pages(kind, self.section(section)):
            result.has_items |= bool(videos)
            for video in videos:
                for index, part in enumerate(islice(video.iterfind("./Media/Part"), 33)):
                    if index == 32:
                        result.limited = True
                        break
                    if not remaining:
                        result.limited = True
                        return result
                    remaining -= 1
                    raw, size = part.get("file", ""), part.get("size", "")
                    if self._contains_token(raw) or self._contains_token(size):
                        return IndexedFiles([], sensitive=True)
                    if part.get("accessible") == "0" or part.get("exists") == "0":
                        continue
                    try:
                        path = str(absolute(raw))
                    except AgentError:
                        continue
                    if self._contains_token(path):
                        return IndexedFiles([], sensitive=True)
                    if size.isascii() and size.isdigit() and len(size) <= 20:
                        result.files.append((path, int(size)))
            if last:
                return result
        result.limited = True
        return result

    def refresh(self, section):
        self.http.request(f"/library/sections/{self.section(section)}/refresh", headers=self.headers)

    def verify(self, section, items, library, *, locations=None, folder=None):
        if locations is not None and not locations:
            return sorted(item["target"] for item in items if Path(item["target"]).suffix.lower() in VIDEO)
        remaining = []
        for kind, candidates, roots, wanted in verification_targets(self, items, library, locations):
            shows = {}
            found = {}
            for rows, last in self._index_pages(kind, self.section(section), verify=True):
                for video in rows:
                    for part in video.findall("./Media/Part"):
                        value = part.get("file")
                        if not value or part.get("accessible") == "0" or part.get("exists") == "0":
                            continue
                        try:
                            path = absolute(value)
                        except AgentError:
                            continue
                        for item in matching_targets(candidates, roots, path, part.get("size")):
                            if kind == "movie":
                                guids = {guid.get("id") for guid in video.findall("Guid")}
                            else:
                                try:
                                    season = int(video.get("parentIndex", "-1"))
                                    episode = int(video.get("index", "-1"))
                                except ValueError:
                                    continue
                                if season != item.get("season") or episode not in item.get("episodes", []):
                                    continue
                                key = video.get("grandparentRatingKey", "")
                                if key.isascii() and key.isdigit() and key not in shows:
                                    detail = self.container(self.http.request(
                                        f"/library/metadata/{key}", headers=self.headers, query={"includeGuids": 1}))
                                    shows[key] = {g.get("id") for g in detail.findall(".//Guid")}
                                guids = shows.get(key, set())
                            identified = f"tmdb://{item.get('tmdb_id')}" in guids if item.get("tmdb_id") else locations is None
                            if identified:
                                if kind == "tv":
                                    found.setdefault((path, item["target"]), set()).add(episode)
                                    if not set(item["episodes"]) <= found[path, item["target"]]:
                                        continue
                                wanted.discard(item["target"])
                if not wanted or last:
                    break
            remaining.extend(sorted(wanted))
        return remaining
