"""Plex media server client: library refresh and indexed path verification."""

from itertools import islice
from pathlib import Path
from xml.etree import ElementTree
from ...errors import AgentError, settings_catalog
from ...domain import VIDEO
from ...paths.pathspace import PathSpace
from ...paths.topology import absolute
from .. import IndexedFiles
from ..http import HTTP, contains_secret, endpoint, secret


SECTION_TYPES = {"movie", "show", "artist", "photo"}


class Plex:
    def __init__(self, settings, path_space=None, *, token=None):
        self.path_space = path_space or PathSpace()
        self.http = HTTP(endpoint(settings))
        self.headers = {"X-Plex-Token": secret(settings, "token") if token is None else token}
        self.visible_root = settings.get("visible_root")

    @staticmethod
    def section(value):
        if type(value) is not int or value < 1:
            raise AgentError("configuration", settings_catalog()["libraryMessages"]["section"])
        return value

    def _contains_token(self, value):
        return contains_secret(value, [self.headers["X-Plex-Token"]])

    def _section_identity(self, entry):
        kind, key = entry.get("type"), entry.get("key")
        if kind in SECTION_TYPES and key and not self._contains_token(kind) and not self._contains_token(key):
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
        limited = False
        rejected_location = False
        for index, entry in enumerate(islice(root.iterfind("Directory"), 129)):
            if index == 128:
                limited = True
                break
            identity = self._section_identity(entry)
            if identity is None:
                complete = False
                continue
            kind, key = identity
            nodes = list(islice(entry.iterfind("Location"), 33))
            limited |= len(nodes) > 32
            raw_title = entry.get("title", "")
            title = "".join(c for c in raw_title[:160] if c.isprintable())
            if self._contains_token(raw_title) or self._contains_token(title):
                title = ""
            locations = []
            for node in nodes[:32]:
                raw = node.get("path", "")
                if self._contains_token(raw):
                    rejected_location = True
                    continue
                try:
                    path = str(absolute(raw))
                except AgentError:
                    complete = False
                    continue
                if self._contains_token(path):
                    rejected_location = True
                    continue
                locations.append(path)
            rows.append({"id": key, "type": kind, "title": title, "locations": locations})
        total = root.get("totalSize")
        if total is not None and (not total.isascii() or not total.isdigit() or len(total) > 12
                                  or int(total) > len(list(islice(root.iterfind("Directory"), 129)))):
            complete = False
        if rejected_location:
            return {"sections": rows, "complete": False, "reason": "sensitive_location"}
        if limited:
            return {"sections": rows, "complete": False, "reason": "limit"}
        return {"sections": rows, "complete": complete}

    @staticmethod
    def container(payload):
        try:
            root = ElementTree.fromstring(payload)
        except ElementTree.ParseError:
            raise AgentError("remote_error", "Plex 返回的媒体库数据无效。") from None
        if root.tag != "MediaContainer":
            raise AgentError("remote_error", "Plex 返回的媒体库数据无效。")
        return root

    def _index_pages(self, kind, section):
        offset = 0
        for _ in range(2):
            headers = {**self.headers, "X-Plex-Container-Start": str(offset), "X-Plex-Container-Size": "100"}
            root = self.container(self.http.request(f"/library/sections/{section}/all",
                                  headers=headers, query={"type": 1 if kind == "movie" else 4}))
            videos = list(islice(root.iterfind("Video"), 101))
            total = root.get("totalSize")
            if total is not None and (not total.isascii() or not total.isdigit() or len(total) > 12):
                raise AgentError("remote_error", "Plex 返回的分页信息无效。")
            if len(videos) > 100:
                yield videos[:100], False
                return
            offset += len(videos)
            last = offset >= int(total) if total is not None else len(videos) < 100
            if not videos and not last:
                raise AgentError("remote_error", "Plex 返回的分页信息无效。")
            yield videos, last
            if last:
                return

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
        roots = [absolute(location) for location in locations or ()]
        grid = {"movie": {}, "tv": {}}
        for item in items:
            target = Path(item["target"])
            if target.suffix.lower() not in VIDEO:
                continue
            if locations is None:
                paths = {self.path_space.library_path("plex", library, item["target"], self.visible_root)}
            else:
                # Index the full relative target in the path syntax of each remote mount.
                paths = {type(root)(*target.parts) for root in roots}
                item = {**item, "plex_expected_bytes": item["fingerprint"][2]}
            for path in paths:
                grid[item.get("type", "movie")].setdefault(path, []).append(item)
        remaining = []
        for kind, candidates in grid.items():
            wanted = {item["target"] for group in candidates.values() for item in group}
            offset = 0
            shows = {}
            found = {}
            while wanted:
                args = {"includeGuids": 1, "type": 1 if kind == "movie" else 4}
                headers = {**self.headers, "X-Plex-Container-Start": str(offset),
                           "X-Plex-Container-Size": "100"}
                payload = self.http.request(f"/library/sections/{self.section(section)}/all",
                                            headers=headers, query=args)
                root = ElementTree.fromstring(payload)
                rows = root.findall("Video")
                for video in rows:
                    for part in video.findall("./Media/Part"):
                        value = part.get("file")
                        if not value or part.get("accessible") == "0" or part.get("exists") == "0":
                            continue
                        try:
                            path = absolute(value)
                        except AgentError:
                            continue
                        if locations is None:
                            matches = candidates.get(path, ())
                        elif any(path.is_relative_to(root) for root in roots):
                            matches = [item for parent in path.parents
                                       for item in candidates.get(path.relative_to(parent), ())]
                        else:
                            continue
                        for item in matches:
                            if ("plex_expected_bytes" in item
                                    and part.get("size") != str(item["plex_expected_bytes"])):
                                continue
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
                                    detail = ElementTree.fromstring(self.http.request(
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
                offset += len(rows)
                total = root.get("totalSize")
                if not rows or (offset >= int(total) if total is not None else len(rows) < 100):
                    break
            remaining.extend(sorted(wanted))
        return remaining
