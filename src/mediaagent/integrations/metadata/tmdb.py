"""TMDB metadata client."""

from ...errors import AgentError
from ...i18n import msg
from ..http import HTTP, endpoint, secret


ADULT_EXCLUDED = "adult titles are disabled; skip this release with reason adult_content"


class TMDB:
    def __init__(self, settings, language=None):
        self.http = HTTP(endpoint(settings, "https://api.themoviedb.org/3"))
        self.headers = {"Authorization": f"Bearer {secret(settings, 'token')}"}
        self.language = language or settings.get("language", "en-US")
        self.include_adult = settings.get("include_adult", False)
        if type(self.include_adult) is not bool:
            raise AgentError("configuration", msg("provider_adult_setting"))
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
            raise AgentError("invalid_media", msg("provider_tmdb_type"))
        filters = {"query": title, "include_adult": "true" if self.include_adult else "false"}
        if year:
            filters["year" if kind == "movie" else "first_air_date_year"] = year
        fields = ("id", "title", "original_title", "release_date") if kind == "movie" else (
            "id", "name", "original_name", "first_air_date")

        def candidates(query):
            response = self.get(f"/search/{kind}", **query)
            rows = response.get("results") if isinstance(response, dict) else None
            if not isinstance(rows, list):
                return []
            return [row for row in rows[:20] if isinstance(row, dict)
                    and type(row.get("id")) is int and row["id"] > 0
                    and isinstance(row.get(fields[1]), str) and row[fields[1]].strip()
                    and all(row.get(key) is None or isinstance(row[key], str) for key in fields[2:])]

        results = candidates(filters)
        if not self.include_adult:
            # Name excluded matches without exposing their details or offering them for selection.
            restricted = [row for row in results if row.get("adult") is True]
            results = [row for row in results if row.get("adult") is not True]
            known = {row["id"] for row in results}
            for row in [*restricted, *candidates({**filters, "include_adult": "true"})]:
                if row.get("adult") is True and row["id"] not in known:
                    results.append({**{key: row.get(key) for key in fields}, "adult": True, "excluded": ADULT_EXCLUDED})
                    known.add(row["id"])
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
