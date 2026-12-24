"""TMDB metadata client."""

import json
import re

from ...domain import matches_tmdb_season
from ...errors import AgentError
from ...i18n import msg
from ..http import HTTP, contains_secret, endpoint, secret


ADULT_EXCLUDED = "adult titles are disabled; skip this release with reason adult_content"
MAX_POSTER = 5 * 1024 * 1024


def _records(data, key):
    rows = data.get(key, [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise AgentError("remote_error", msg("metadata_data"))
    return rows


def _check_response(data, path):
    if not isinstance(data, dict):
        raise AgentError("remote_error", msg("metadata_data"))
    if path.startswith("/search/") and not isinstance(data.get("results", []), list):
        raise AgentError("remote_error", msg("metadata_data"))
    if path.startswith("/tv/"):
        for season in _records(data, "seasons"):
            if type(season.get("season_number")) is not int:
                raise AgentError("remote_error", msg("metadata_data"))
        for episode in _records(data, "episodes"):
            if (type(episode.get("episode_number")) is not int
                    or "id" in episode and type(episode["id"]) is not int
                    or episode.get("air_date") is not None and not isinstance(episode["air_date"], str)):
                raise AgentError("remote_error", msg("metadata_data"))
        for group in _records(data, "groups"):
            if (type(group.get("order", 0)) is not int
                    or any(type(row.get("order", 0)) is not int for row in _records(group, "episodes"))):
                raise AgentError("remote_error", msg("metadata_data"))
        if path.endswith("/episode_groups"):
            if any(type(group.get("type")) is not int for group in _records(data, "results")):
                raise AgentError("remote_error", msg("metadata_data"))


def category_facts(kind, record):
    """Extract identifiers from verified work details. Keep empty lists distinct from missing data."""
    facts = {}
    genres = record.get("genres")
    if isinstance(genres, list) and all(isinstance(g, dict) and type(g.get("id")) is int and g["id"] > 0 for g in genres):
        facts["genres"] = [g["id"] for g in genres]
    countries = record.get("origin_country")
    if kind == "movie" and "production_countries" in record:
        rows = record["production_countries"]
        countries = [r.get("iso_3166_1") if isinstance(r, dict) else None for r in rows] if isinstance(rows, list) else None
    if isinstance(countries, list) and all(isinstance(c, str) and re.fullmatch("[A-Z]{2}", c) for c in countries):
        facts["countries"] = countries
    language = record.get("original_language")
    if isinstance(language, str) and re.fullmatch("[a-z]{2}", language):
        facts["languages"] = [language]
    return facts


class TMDB:
    def __init__(self, settings, language=None):
        self.http = HTTP(endpoint(settings, "https://api.themoviedb.org/3"))
        self.token = secret(settings, "token")
        self.headers = {"Authorization": f"Bearer {self.token}"}
        self.language = language or settings.get("language", "en-US")
        self.include_adult = settings.get("include_adult", False)
        if type(self.include_adult) is not bool:
            raise AgentError("configuration", msg("provider_adult_setting"))
        self.responses = {}

    def get(self, path, **query):
        # This adapter lives for one planning operation or tool call. Reuse the same
        # verified season data across per-file checks within a collection.
        key = (path, tuple(sorted(query.items())))
        if key in self.responses:
            return json.loads(self.responses[key])
        try:
            data = self.http.json(path, headers=self.headers, query={"language": self.language, **query})
            _check_response(data, path)
            # Scan keys and nested fields, including provider extensions, before exposing or caching them.
            payload = json.dumps(data, ensure_ascii=False, allow_nan=False)
            escaped = json.dumps(self.token, ensure_ascii=False)[1:-1]
            if contains_secret(payload, (self.token, escaped)):
                raise AgentError("remote_error", msg("metadata_data"))
            # An application caller may edit the returned record. Keep an immutable snapshot.
            self.responses[key] = payload.encode("utf-8")
        except (RecursionError, ValueError, TypeError):
            raise AgentError("remote_error", msg("metadata_data")) from None
        return data

    def poster(self, path):
        # An image reference can select a file only. Never forward the API credential to the CDN.
        if (not isinstance(path, str) or not re.fullmatch(r"/[A-Za-z0-9_-]{1,128}\.jpg", path)
                or contains_secret(path, [self.token])):
            raise AgentError("invalid_data", msg("metadata_image"))
        http = HTTP("https://image.tmdb.org/t/p/w500")
        http.response_limit = MAX_POSTER
        return http.request(path)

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
            rows = response.get("results", [])
            return [{key: row[key] for key in (*fields, "adult", "overview") if key in row}
                    for row in rows[:20] if isinstance(row, dict) and type(row.get("adult", False)) is bool
                    and type(row.get("id")) is int and row["id"] > 0
                    and isinstance(row.get(fields[1]), str) and row[fields[1]].strip()
                    and all(row.get(key) is None or isinstance(row[key], str) for key in (*fields[2:], "overview"))]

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
        record = self.get(f"/{kind}/{tmdb_id}")
        return (type(record.get("id")) is int and record["id"] == tmdb_id
                and record.get("media_type", kind) == kind and record.get("adult") is True)

    def episodes(self, tmdb_id, season):
        details = self.get(f"/tv/{int(tmdb_id)}/season/{int(season)}")
        if not matches_tmdb_season(details, tmdb_id, season) or not isinstance(details.get("episodes", []), list):
            raise AgentError("invalid_mapping", msg("correction_unverified"))
        return details.get("episodes", [])

    def episode_groups(self, tmdb_id):
        """Alternative orderings (absolute, DVD, production, ...) that TMDB knows for a show."""
        return self.get(f"/tv/{int(tmdb_id)}/episode_groups").get("results", [])

    def episode_group(self, group_id):
        return self.get(f"/tv/episode_group/{group_id}")
