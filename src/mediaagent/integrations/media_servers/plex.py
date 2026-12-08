"""Plex media server client: library refresh and indexed path verification."""

from pathlib import Path
from xml.etree import ElementTree
from ...errors import AgentError
from ...domain import VIDEO
from ...paths.pathspace import PathSpace
from ...paths.topology import absolute
from ..http import HTTP, endpoint, secret


class Plex:
    def __init__(self, settings, path_space=None):
        self.path_space = path_space or PathSpace()
        self.http = HTTP(endpoint(settings))
        self.headers = {"X-Plex-Token": secret(settings, "token")}
        self.sections = settings["sections"]
        self.visible_root = settings.get("visible_root")

    def section(self, kind):
        return str(int(self.sections[kind]))

    def libraries(self):
        """Return the (type, key) pairs of the server's library sections."""
        response = self.http.request("/library/sections", headers=self.headers)
        return {(entry.get("type"), entry.get("key")) for entry in ElementTree.fromstring(response).findall("Directory")}

    def refresh(self, kinds):
        for kind in sorted(kinds):
            self.http.request(f"/library/sections/{self.section(kind)}/refresh", headers=self.headers)

    def verify(self, items, library):
        grid = {"movie": {}, "tv": {}}
        for item in items:
            if Path(item["target"]).suffix.lower() in VIDEO:
                path = self.path_space.library_path("plex", library, item["target"], self.visible_root)
                grid[item.get("type", "movie")][path] = item
        remaining = []
        for kind, wanted in grid.items():
            if not wanted:
                continue
            offset = 0
            shows = {}
            found = {}
            while wanted:
                args = {"includeGuids": 1, "type": 1 if kind == "movie" else 4}
                headers = {**self.headers, "X-Plex-Container-Start": str(offset),
                           "X-Plex-Container-Size": "100"}
                payload = self.http.request(f"/library/sections/{self.section(kind)}/all",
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
                        item = wanted.get(path)
                        if item is None:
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
                        if not item.get("tmdb_id") or f"tmdb://{item['tmdb_id']}" in guids:
                            if kind == "tv":
                                found.setdefault(path, set()).add(episode)
                                if not set(item["episodes"]) <= found[path]:
                                    continue
                            wanted.pop(path)
                offset += len(rows)
                if not rows or offset >= int(root.get("totalSize", str(offset))):
                    break
            remaining.extend(item["target"] for item in wanted.values())
        return remaining
