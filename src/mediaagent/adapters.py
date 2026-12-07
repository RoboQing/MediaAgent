import re
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from xml.etree import ElementTree
from .config import AgentError
from .files import MEDIA, VIDEO
from .pathspace import PathSpace
from .topology import absolute
from .http_client import HTTP as HTTP, endpoint as endpoint, secret as secret
from .scraping import (TMMHTTP as TMMHTTP, language_mismatches as language_mismatches,
                       missing_metadata as missing_metadata, read_nfo as read_nfo, scrape_cli as scrape_cli,
                       seed_nfo as seed_nfo, tmm_language as tmm_language, normalized as normalized)


class QBittorrent:
    def __init__(self, name, settings, roots, path_space=None):
        self.name, self.roots = name, roots
        self.path_space = path_space or PathSpace()
        self.http = HTTP(endpoint(settings))
        self.mappings = settings.get("mappings", [])
        self.category = settings.get("category")
        origin = urlsplit(self.http.url)
        self.headers = {"Referer": f"{origin.scheme}://{origin.netloc}/",
                        "Origin": f"{origin.scheme}://{origin.netloc}"}
        if settings.get("username_env") or settings.get("username_file"):
            payload = urlencode({key: secret(settings, key) for key in ("username", "password")})
            response = self.http.request("/api/v2/auth/login", data=payload.encode(), headers=self.headers)
            if not response.strip():
                # Some API versions return an empty login response. Verify the authenticated session.
                try:
                    response = self.http.request("/api/v2/app/webapiVersion", headers=self.headers)
                except AgentError as exc:
                    raise AgentError("authentication", f"qBittorrent login failed: {name}") from exc
                if re.fullmatch(rb"\d+(?:\.\d+)+", response.strip()):
                    return
            if response.strip() != b"Ok.":
                raise AgentError("authentication", f"qBittorrent login failed: {name}")

    def map(self, save_path, filename):
        return self.path_space.download_ref(f"qbit.{self.name}", save_path, filename, self.roots, self.mappings)

    def torrent(self, torrent_hash):
        values = self.http.json("/api/v2/torrents/info", headers=self.headers,
                                query={"hashes": torrent_hash})
        return next((value for value in values if value.get("hash") == torrent_hash), None)

    def add_magnet(self, magnet, save_path):
        values = {"urls": magnet, "savepath": save_path}
        if self.category:
            values["category"] = self.category
        payload = self.http.request("/api/v2/torrents/add", data=urlencode(values).encode(),
                                    headers=self.headers)
        if payload.strip() != b"Ok.":
            raise AgentError("download_failed", "qBittorrent did not accept the authorized download")

    def torrents(self, **query):
        if self.category:
            query["category"] = self.category
        return self.http.json("/api/v2/torrents/info", headers=self.headers, query=query)

    def files(self, torrent_hash):
        return self.http.json("/api/v2/torrents/files", headers=self.headers, query={"hash": torrent_hash})

    def completed(self, torrent_hash=None):
        query = {"filter": "completed"}
        if torrent_hash:
            query["hashes"] = torrent_hash
        torrents = self.torrents(**query)
        for torrent in torrents:
            if torrent.get("progress", 0) < 1 or torrent.get("amount_left", 1) != 0:
                continue
            if torrent.get("state") in {"error", "missingFiles", "moving", "checkingUP", "checkingResumeData"}:
                continue
            torrent_hash = torrent["hash"]
            files = self.files(torrent_hash)
            entries = []
            for index, file in enumerate(files):
                if (file["priority"] == 0 or file["progress"] < 1
                        or Path(file["name"]).suffix.lower() not in MEDIA):
                    continue
                root, path = self.map(torrent["save_path"], file["name"])
                entries.append({"root": root, "path": path, "size": file["size"],
                                "index": file.get("index", index)})
            if any(Path(entry["path"]).suffix.lower() in VIDEO for entry in entries):
                entries.sort(key=lambda entry: entry["index"])
                yield {"instance": self.name, "hash": torrent_hash, "files": entries,
                       "added_on": torrent.get("added_on"), "name": torrent["name"],
                       "category": torrent.get("category", ""),
                       "tags": sorted(tag.strip() for tag in torrent.get("tags", "").split(",") if tag.strip())}


ADULT_EXCLUDED = "adult titles are disabled; skip this release with reason adult_content"


class TMDB:
    def __init__(self, settings, language=None):
        self.http = HTTP(endpoint(settings, "https://api.themoviedb.org/3"))
        self.headers = {"Authorization": f"Bearer {secret(settings, 'token')}"}
        self.language = language or settings.get("language", "en-US")
        self.include_adult = settings.get("include_adult", False)
        if type(self.include_adult) is not bool:
            raise AgentError("configuration", "tmdb.include_adult must be true or false")
        self.responses = {}

    def get(self, path, **query):
        # This adapter lives for one planning operation or tool call. Reuse the same
        # verified season data across per-file checks within a collection.
        key = (path, tuple(sorted(query.items())))
        if key not in self.responses:
            self.responses[key] = self.http.json(path, headers=self.headers,
                                                query={"language": self.language, **query})
        return self.responses[key]

    def search(self, title, kind="movie", year=None):
        if kind not in {"movie", "tv"}:
            raise AgentError("invalid_media", "Expected movie or tv")
        filters = {"query": title, "include_adult": "true" if self.include_adult else "false"}
        if year:
            filters["year" if kind == "movie" else "first_air_date_year"] = year
        results = self.get(f"/search/{kind}", **filters).get("results", [])[:20]
        if not self.include_adult:
            # Name adult matches without their details, so a planner can recognize the release
            # and skip it instead of searching on.
            known = {record.get("id") for record in results}
            fields = ("id", "title", "original_title", "release_date") if kind == "movie" else (
                "id", "name", "original_name", "first_air_date")
            results += [{**{key: record.get(key) for key in fields}, "adult": True, "excluded": ADULT_EXCLUDED}
                        for record in self.get(f"/search/{kind}", **{**filters, "include_adult": "true"}).get("results", [])[:20]
                        if record.get("adult") is True and record.get("id") not in known]
        return results

    def excluded_adult(self, kind, tmdb_id):
        """True when adult titles are disabled and TMDB marks this title as adult."""
        if self.include_adult or kind not in {"movie", "tv"} or type(tmdb_id) is not int or tmdb_id <= 0:
            return False
        return self.get(f"/{kind}/{tmdb_id}").get("adult") is True

    def episodes(self, tmdb_id, season):
        return self.get(f"/tv/{int(tmdb_id)}/season/{int(season)}").get("episodes", [])

    def episode_groups(self, tmdb_id):
        """Alternative orderings (absolute, DVD, production, ...) that TMDB knows for a show."""
        return self.get(f"/tv/{int(tmdb_id)}/episode_groups").get("results", [])

    def episode_group(self, group_id):
        return self.get(f"/tv/episode_group/{group_id}")


class Plex:
    def __init__(self, settings, path_space=None):
        self.path_space = path_space or PathSpace()
        self.http = HTTP(endpoint(settings))
        self.headers = {"X-Plex-Token": secret(settings, "token")}
        self.sections = settings["sections"]
        self.visible_root = settings.get("visible_root")

    def section(self, kind):
        return str(int(self.sections[kind]))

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
