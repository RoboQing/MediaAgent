"""Offline wire replies shared by browser acceptance and the illustrated guide."""

from pathlib import Path
from urllib.parse import parse_qs


HASH = "a" * 40
MOVIE = "A.Film.2024.mkv"
VIDEO = b"original video"


class DownloaderHTTP:
    """Wire replies for the real adapter, including login and remote path mapping."""

    save_path = "/downloads"

    def __init__(self, url):
        self.url = url
        self.authenticated = False

    def request(self, path, *, data=None, headers=None):
        if path == "/api/v2/auth/login":
            fields = parse_qs(data.decode())
            self.authenticated = fields.get("username") == ["operator"] and fields.get("password") in (
                ["first-password"], ["second-password"])
            return b"Ok." if self.authenticated else b"Fails."
        assert self.authenticated and path == "/api/v2/app/webapiVersion", path
        return b"2.11"

    def json(self, path, *, headers, query):
        assert self.authenticated
        if path.endswith("/files"):
            assert query["hash"] == HASH
            return [{"name": MOVIE, "size": len(VIDEO), "priority": 1, "progress": 1}]
        assert path == "/api/v2/torrents/info", path
        if query.get("offset") or query.get("hashes", HASH) != HASH:
            return []
        return [{"name": "Completed film", "hash": HASH, "progress": 1, "state": "uploading",
                 "amount_left": 0, "size": len(VIDEO), "added_on": 1, "completion_on": 2,
                 "save_path": self.save_path}]


class FakeScraper:
    def __init__(self):
        self.checked = 0

    def busy(self):
        self.checked += 1
        return False

    def submit_one(self, target, library):
        video = library / target.path
        if target.identity.kind == "tv":
            video.with_suffix(".nfo").write_text("<episodedetails><season>1</season><episode>1</episode></episodedetails>")
            nfo = video.parent.parent / "tvshow.nfo"
        else:
            nfo = video.with_suffix(".nfo")
        nfo.write_text(nfo.read_text().replace(' source="mediaagent-seed"', ""))
        return str(Path(library) / target.folder)


class FakeMediaServer:
    def __init__(self, sections):
        self.sections = sections

    def libraries(self):
        return self.sections


class RPCDownloaderHTTP:
    """A completed download with a second, unselected file absent from disk."""

    cookies = ()

    def __init__(self, url):
        self.url = url
        self.authenticated = False

    def json(self, path, *, body, headers=None):
        size = len(VIDEO)
        method = body["method"]
        if self.url == "http://transmission:9091":
            assert path == "/transmission/rpc" and not headers
            if method == "session-get":
                args = {"rpc-version": 17, "download-dir": "/downloads"}
            else:
                assert method == "torrent-get"
                args = {"torrents": [{
                    "name": MOVIE, "hashString": HASH, "downloadDir": "/downloads", "addedDate": 1,
                    "doneDate": 2, "percentDone": 1, "status": 0, "error": 0, "metadataPercentComplete": 1,
                    "sizeWhenDone": size, "totalSize": size + 7, "leftUntilDone": 0,
                    "files": [{"name": MOVIE, "length": size, "bytesCompleted": size},
                              {"name": "Unselected.mkv", "length": 7, "bytesCompleted": 0}],
                    "fileStats": [{"wanted": True}, {"wanted": False}]}]}
            return {"result": "success", "arguments": args}
        assert self.url == "http://deluge:8112" and path == "/json"
        if method == "auth.login":
            self.authenticated = body["params"] == ("deluge-password",)
            reply = self.authenticated
        else:
            assert self.authenticated
            item = {"hash": HASH, "name": MOVIE, "save_path": "/downloads", "total_wanted": size,
                    "total_remaining": 0, "progress": 100, "time_added": 1, "completed_time": 2,
                    "state": "Paused", "is_finished": True, "num_files": 2, "file_priorities": [1, 0],
                    "file_progress": [1, 0], "files": [{"index": 0, "path": MOVIE, "size": size},
                                                       {"index": 1, "path": "Unselected.mkv", "size": 7}]}
            reply = {"web.connected": True, "daemon.get_version": "2.1.1", "core.get_config_value": "/downloads",
                     "core.get_torrent_status": item, "core.get_torrents_status": {HASH: item}}[method]
        return {"result": reply, "id": body["id"], "error": None}


class MediaLibraryHTTP:
    """Visible files change only after the real client requests a library refresh."""

    def __init__(self, library, server, *, shows=False):
        self.library = library
        self.shows = shows
        self.jellyfin = server == "Jellyfin"
        self.section = "a1" * 16 if self.jellyfin else "51"
        self.refreshes = []
        self.verified = []
        self.sample = library / "Movies/Example/Example.mkv"
        self.sample.parent.mkdir(parents=True)
        self.sample.write_bytes(b"prior video")

    def check_headers(self, headers):
        if self.jellyfin:
            assert 'Token="jellyfin-token"' in headers["Authorization"]
        else:
            assert headers["X-Emby-Token"] == "emby-token"

    def request(self, path, *, method, query, headers, data=None):
        self.check_headers(headers)
        sections = [self.section, "52"] if self.shows else [self.section]
        assert method == "POST" and path in [f"/Items/{section}/Refresh" for section in sections]
        self.refreshes.append(path)

    def json(self, path, *, headers, query=None):
        self.check_headers(headers)
        if path == "/Items" and self.shows and query["ParentId"] == "52":
            if query["IncludeItemTypes"] == "Series":
                rows = [{"Id": "102", "Type": "Series", "ProviderIds": {"Tmdb": "19"}}]
            else:
                shows = sorted((self.library / "TV").rglob("*.mkv")) if self.refreshes else []
                rows = [{"Id": str(index + 200), "Type": "Episode", "SeriesId": "102",
                         "ParentIndexNumber": 1, "IndexNumber": index, "Path": str(file), "Size": file.stat().st_size}
                        for index, file in enumerate(shows, 1)]
                self.verified.extend(shows)
        elif path == "/Items":
            assert query["ParentId"] == self.section
            files = sorted((self.library / "Movies").rglob("*.mkv")) if self.refreshes else [self.sample]
            rows = [{"Id": f"{index:032x}" if self.jellyfin else str(index), "Type": "Movie",
                     "ProviderIds": {"Tmdb": "137" if file != self.sample else "300"},
                     "Path": str(file), "Size": file.stat().st_size} for index, file in enumerate(files, 1)]
            if self.refreshes:
                self.verified.extend(files)
        else:
            rows = [{"ItemId": self.section, "Name": "Plex Archive", "CollectionType": "movies",
                     "Locations": [str(self.library / "Movies")]}]
            if self.shows:
                rows.append({"ItemId": "52", "Name": "Series", "CollectionType": "tvshows",
                             "Locations": [str(self.library / "TV")]})
            if self.jellyfin:
                assert path == "/Library/VirtualFolders"
                return rows
            assert path == "/Library/VirtualFolders/Query"
        return {"Items": rows, "TotalRecordCount": len(rows)}


def model_prices(model):
    return {"models": [{"id": "openai/" + model, "prices": {"input": 1, "output": 2}}]}
