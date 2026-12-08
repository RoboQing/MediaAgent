"""TMDB metadata client."""

from ...errors import AgentError
from ..http import HTTP, endpoint, secret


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
