"""Inspect source media, library files and TMDB metadata."""

import re
import stat
from itertools import islice

from ..i18n import msg
from ..capabilities import OFFSET, PAGE_100, TMDB_ID, capability
from ..config import AgentError
from ..config.catalog import SETTINGS_CATALOG
from ..config.preferences import default_ignore_rules, match_ignore, validate_ignore_rules
from ..domain import VIDEO
from ..library.files import media_files, reparse
from ..paths.validation import source_relative
from ..recognition import anidb
from ..recognition.media_evidence import probe_video
from ..recognition.recognition import parse
from .explanations import ignore_rule_text


def _library_matches(root, queries):
    """Search all candidate titles in one directory traversal."""
    for path, _ in media_files(root):
        name = path.relative_to(root).as_posix()
        folded = name.casefold()
        if any(query in folded for query in queries):
            yield path, name


class MediaQueryService:
    def _ignore_preview_paths(self, source, paths):
        root = self.files.root(source)
        if paths is None:
            for path, info in media_files(root):
                if path.suffix.lower() in VIDEO and stat.S_ISREG(info.st_mode) and not reparse(info):
                    yield source_relative(path.relative_to(root).as_posix()).as_posix()
            return

        if not isinstance(paths, list) or not 1 <= len(paths) <= 100 or not all(isinstance(p, str) for p in paths):
            raise AgentError("invalid_arguments", SETTINGS_CATALOG["ignoreRules"]["paths"])
        for name in dict.fromkeys(paths):
            relative = source_relative(name).as_posix()
            try:
                path = self.files.file(root, relative)
            except OSError as exc:
                raise AgentError("file_unavailable", msg("restore_access")) from exc
            if path.suffix.lower() not in VIDEO:
                raise AgentError("invalid_media", SETTINGS_CATALOG["ignoreRules"]["video"])
            yield relative

    @capability("read", limit=PAGE_100, offset=OFFSET, paths={"minItems": 1, "maxItems": 100},
                rules={"maxItems": 64})
    def preview_ignore_rules(self, source: str | None = None, rules: list[dict] | None = None, paths: list[str] | None = None,
                             limit: int = 50, offset: int = 0, expected_revision: str | None = None):
        """Check saved or draft rules against actual source videos without creating a job."""
        self.bounds(limit, offset, 100)
        if expected_revision is not None and expected_revision != self.config.fingerprint[2]:
            raise AgentError("configuration_changed", msg("revision"))
        if source is None and rules is None and paths is None:
            return {"rules": self.config.ignore_rules, "defaults": default_ignore_rules(),
                    "revision": self.config.fingerprint[2]}
        if source not in self.config.roots:
            raise AgentError("not_found", msg("app_source_root"))
        if rules is None:
            rules = self.config.ignore_rules
        else:
            validate_ignore_rules(rules, self.config.roots)
        filters = self.config.enabled_filters
        # Matches come first. Count the whole source but retain only the requested prefix.
        matches, others = [], []
        total = matched = 0
        for path in self._ignore_preview_paths(source, paths):
            rule = match_ignore(rules, source, path, filters=filters)
            total += 1
            if rule:
                matched += 1
            group = matches if rule else others
            if len(group) < offset + limit:
                group.append((path, rule))
        items = [{"path": path, "rule": rule, "reason_text": ignore_rule_text(rule)}
                 for path, rule in (matches + others)[offset:offset + limit]]
        return {"items": items, "total": total, "matched": matched, "defaults": default_ignore_rules()}

    @capability('read', audiences=('mcp', 'chat', 'goal'))
    def inspect_collection(self, source: str, directory: str = "", limit: int = 100, offset: int = 0):
        self.bounds(limit, offset)
        if source not in self.config.roots:
            raise AgentError("not_found", msg("app_source_root"))
        root = self.files.root(source)
        if directory:
            probe = self.files.path(root, source_relative(directory).as_posix() + "/probe")
            root = probe.parent
        files = []
        for index, (path, _) in enumerate(media_files(root)):
            if index < offset:
                continue
            files.append({"root": source, "path": path.relative_to(self.config.roots[source]).as_posix(),
                          "parsed": parse(path.stem)})
            if len(files) == limit:
                break
        return files

    @capability('read', audiences=('mcp', 'chat', 'planner'), paths={"minItems": 1, "maxItems": 4},
                description="Read duration, chapters and track labels for up to four known source video paths")
    def probe_source_media(self, source: str, paths: list[str], include_anidb: bool = False):
        if source not in self.config.roots or not isinstance(paths, list) or not 1 <= len(paths) <= 4:
            raise AgentError("invalid_arguments", msg("app_query_paths"))
        if include_anidb and len(paths) != 1:
            raise AgentError("invalid_arguments", msg("app_anidb_queries"))
        root = self.files.root(source)
        result = []
        for name in paths:
            try:
                path = self.files.file(root, name)
            except OSError:
                result.append({"path": name, "error": "file_unavailable"})
                continue
            if path.suffix.lower() not in VIDEO:
                raise AgentError("invalid_media", msg("app_missing_source_video"))
            extra = {}
            if include_anidb:
                extra["anidb"] = anidb.evidence(path, self.config.data.get("anidb", {}), self.store)
            try:
                evidence = probe_video(path, timeout=10)
            except (AgentError, OSError) as exc:
                # A successful release lookup remains usable when the container probe fails.
                error_key = "container_error" if extra.get("anidb", {}).get("status") == "matched" else "error"
                result.append({"path": name, **extra, error_key: getattr(exc, "code", "file_unavailable")})
                continue
            evidence["chapters_truncated"] = len(evidence["chapters"]) > 32
            evidence["chapters"] = evidence["chapters"][:32]
            evidence["streams"] = evidence["streams"][:24]
            result.append({"path": name, **evidence, **extra})
        return result

    @capability('read', audiences=('mcp', 'chat', 'planner'), limit={"minimum": 1, "maximum": 25})
    def mapping_history(self, source: str, query: str, limit: int = 20):
        self.bounds(limit, maximum=25)
        if source not in self.config.roots or not isinstance(query, str) or len(query) > 200 or not query.strip():
            raise AgentError("invalid_arguments", msg("app_search_source"))
        return self.store.mapping_history(source, query, limit)

    @capability('read', audiences=('mcp', 'chat', 'planner'), limit=PAGE_100, offset=OFFSET)
    def library_search(self, query: str = "", limit: int = 100, offset: int = 0):
        self.bounds(limit, offset)
        matches = _library_matches(self.files.root("library"), (query.casefold(),))
        return [{"target": name, "accessible": path.is_file()} for path, name in islice(matches, offset, offset + limit)]

    @capability('read', audiences=('mcp', 'chat', 'planner'), kind={"enum": ["movie", "tv"]})
    def search_metadata(self, title: str, kind: str = "movie", year: int | None = None):
        if not isinstance(title, str) or not 1 <= len(title) <= 300:
            raise AgentError("invalid_arguments", msg("app_title_length"))
        return self.tmdb().search(title, kind, year)

    @capability('read', audiences=('mcp', 'chat', 'planner'), tmdb_id=TMDB_ID,
                description="Get a candidate movie's original title, date and runtime to compare with source duration")
    def inspect_movie(self, tmdb_id: int):
        if type(tmdb_id) is not int or tmdb_id <= 0:
            raise AgentError("invalid_arguments", msg("app_tmdb_id"))
        item = self.tmdb().get(f"/movie/{tmdb_id}")
        return {key: item.get(key) for key in ("id", "title", "original_title", "release_date", "runtime")}

    @capability('read', audiences=('mcp', 'chat', 'planner'), tmdb_id=TMDB_ID)
    def list_seasons(self, tmdb_id: int):
        if type(tmdb_id) is not int or tmdb_id <= 0:
            raise AgentError("invalid_arguments", msg("app_tmdb_id"))
        show = self.tmdb().get(f"/tv/{tmdb_id}")
        return [{key: season.get(key) for key in ("season_number", "episode_count", "name", "air_date")}
                for season in show.get("seasons", [])]

    @capability('read', audiences=('mcp', 'chat', 'planner'), tmdb_id=TMDB_ID, seasons={"items": {"type": "integer", "minimum": 0}, "minItems": 1, "maxItems": 4})
    def inspect_series(self, tmdb_id: int, seasons: list[int]):
        if type(tmdb_id) is not int or tmdb_id <= 0 or not isinstance(seasons, list) or not 1 <= len(seasons) <= 4:
            raise AgentError("invalid_arguments", msg("app_season_query"))
        if any(type(season) is not int or season < 0 for season in seasons):
            raise AgentError("invalid_arguments", msg("app_season_number"))
        adapter = self.tmdb()
        show = adapter.get(f"/tv/{tmdb_id}")
        identities = [show.get("name"), show.get("original_name")]
        queries = {value.casefold() for value in identities if isinstance(value, str) and value.strip()}
        root = self.files.root("library")
        existing = [name for _, name in islice(_library_matches(root, queries), 100)] if queries else []
        episodes = {
            season: [{key: episode.get(key) for key in ("id", "episode_number", "name", "air_date", "runtime")}
                     for episode in adapter.episodes(tmdb_id, season)[:100]]
            for season in sorted(set(seasons))
            if season in {entry["season_number"] for entry in show.get("seasons", [])}
        }
        return {"titles": identities,
                "language": self.config.language,
                "seasons": [{key: entry.get(key) for key in ("season_number", "episode_count", "name")}
                            for entry in show.get("seasons", [])],
                "episodes": episodes, "library_paths": existing}

    @capability('read', audiences=('mcp', 'chat', 'planner'), tmdb_id=TMDB_ID)
    def get_episode_groups(self, tmdb_id: int):
        """Alternative TMDB orderings of a show, e.g. absolute, DVD or per-cour seasons."""
        if type(tmdb_id) is not int or tmdb_id <= 0:
            raise AgentError("invalid_arguments", msg("app_tmdb_id"))
        return [{key: group.get(key) for key in ("id", "name", "type", "episode_count", "group_count")}
                for group in self.tmdb().episode_groups(tmdb_id)[:50]]

    @capability('read', audiences=('mcp', 'chat', 'planner'))
    def get_episode_group(self, group_id: str):
        """One ordering: its groups with each episode's position and the TMDB season and episode it maps to."""
        if not isinstance(group_id, str) or not re.fullmatch(r"[0-9a-f]{24}", group_id):
            raise AgentError("invalid_arguments", msg("app_episode_group"))
        data = self.tmdb().episode_group(group_id)
        groups, budget = [], 400
        for group in sorted(data.get("groups", []), key=lambda entry: entry.get("order", 0))[:60]:
            episodes = [{"order": episode.get("order"), "season_number": episode.get("season_number"),
                         "episode_number": episode.get("episode_number"), "name": episode.get("name")}
                        for episode in sorted(group.get("episodes", []), key=lambda entry: entry.get("order", 0))]
            groups.append({"name": group.get("name"), "order": group.get("order"), "episodes": episodes[:budget]})
            budget = max(0, budget - len(episodes))
        return {"name": data.get("name"), "type": data.get("type"), "groups": groups, "truncated": budget == 0}

    @capability('read', audiences=('mcp', 'chat', 'planner'))
    def get_episodes(self, tmdb_id: int, season: int, limit: int = 100, offset: int = 0):
        self.bounds(limit, offset)
        return self.tmdb().episodes(tmdb_id, season)[offset:offset + limit]

    @capability('read', audiences=('mcp', 'chat', 'planner'), tmdb_id=TMDB_ID, limit={"minimum": 1, "maximum": 50},
                offset=OFFSET, description="Compare titles, dates and numbering across TMDB languages by episode ID")
    def compare_episode_titles(self, tmdb_id: int, season: int, alternate_language: str | None = None,
                               limit: int = 30, offset: int = 0):
        self.bounds(limit, offset, 50)
        if type(tmdb_id) is not int or tmdb_id <= 0 or type(season) is not int or season < 0:
            raise AgentError("invalid_arguments", SETTINGS_CATALOG["taskMessages"]["invalidTmdbSeason"])
        primary = self.config.language
        alternate = alternate_language if alternate_language is not None else ("ja-JP" if primary == "en-US" else "en-US")
        if not isinstance(alternate, str) or not re.fullmatch(r"[a-z]{2}(?:-[A-Z]{2})?", alternate) or alternate == primary:
            raise AgentError("invalid_arguments", msg("app_tmdb_language"))
        adapter = self.tmdb()
        records = adapter.episodes(tmdb_id, season)
        other = adapter.get(f"/tv/{tmdb_id}/season/{season}", language=alternate).get("episodes", [])
        alternate_by_id = {item["id"]: item for item in other if type(item.get("id")) is int}
        fields = ("episode_number", "name", "air_date", "runtime")
        return {"tmdb_id": tmdb_id, "season": season, "primary_language": primary, "alternate_language": alternate,
                "episodes": [{"id": item.get("id"), "primary": {key: item.get(key) for key in fields},
                              "alternate": ({key: counterpart.get(key) for key in fields}
                                            if (counterpart := alternate_by_id.get(item.get("id"))) else None)}
                             for item in records[offset:offset + limit]]}

    @capability('read', audiences=('mcp', 'goal'))
    def find_missing_episodes(self, tmdb_id: int, season: int, present: list[int]):
        from datetime import date
        if not isinstance(present, list) or any(type(number) is not int for number in present):
            raise AgentError("invalid_arguments", msg("app_episode_numbers"))
        today = date.today().isoformat()
        return [episode for episode in self.tmdb().episodes(tmdb_id, season)
                if episode.get("air_date") and episode["air_date"] <= today
                and episode["episode_number"] not in present]
