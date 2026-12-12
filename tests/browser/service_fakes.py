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


def model_prices(model):
    return {"models": [{"id": "openai/" + model, "prices": {"input": 1, "output": 2}}]}
