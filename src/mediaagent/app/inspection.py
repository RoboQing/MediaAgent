"""Read-only inspection of storage, paths, downloads, sources and TMDB metadata.

Relies on Service attributes: config, files, store, plus bounds(), tmdb() and qbit() from
ConfigurationService.
"""

import hashlib
import os
import re
import shutil
import time
from pathlib import Path
from ..capabilities import OFFSET, PAGE_100, TMDB_ID, capability
from ..config.file_service import CALL_AUDIENCE
from ..integrations.http import secret_directory
from ..config import AgentError
from ..paths.validation import relative, source_relative
from ..domain import VIDEO
from ..library.files import media_files
from ..recognition import anidb
from ..recognition.media_evidence import probe_video
from ..recognition.recognition import parse
from ..store.store import encode
from ..paths.topology import absolute, local_mounts, mount_for, sample_signature
from ..paths.pathspace import PathSpace


def mount_candidates(config):
    reserved = [Path(p) for p in ("/dev", "/proc", "/sys", "/etc", "/run", "/tmp", "/usr", "/boot")]
    reserved.extend((config.filename.parent, config.state, secret_directory()))
    return [row for row in local_mounts() if
        (path := Path(row["path"])) != Path("/") and not any(
            path == p or p in path.parents or path in p.parents for p in reserved) and os.path.isdir(path)]


class InspectionService:
    """Read-only inspection of storage, media, and metadata."""

    @capability('read', audiences=('mcp', 'chat', 'goal'))
    def list_sources(self):
        return [{"id": key} for key in self.config.roots]

    @capability('read', audiences=('mcp', 'chat', 'planner'))
    def storage_status(self):
        result = {}
        for key in ["library", *self.config.roots]:
            try:
                root = self.files.root(key)
                result[key] = {"online": True, "status": "online", "free_bytes": shutil.disk_usage(root).free}
            except (AgentError, OSError) as exc:
                status = "not_configured" if key == "library" and self.config.library is None else "offline"
                result[key] = {"online": False, "status": status, "reason": getattr(exc, "code", "storage_unavailable")}
        return result

    def _path_inspection(self):
        """The configured path space extended with operator-supplied mount evidence."""
        evidence = self.config.data.get("path_evidence", {}).get("mounts", [])
        return PathSpace((*self.config.path_space.mounts, *PathSpace.declared(evidence).mounts))

    @capability('read', audiences=('mcp', 'chat'))
    def inspect_paths(self):
        """Suggest translations using operator-supplied evidence and the current mount namespace."""
        space = self.config.path_space
        inspection = self._path_inspection()
        result = {"roots": {}, "link_checks": {}, "declared_mounts": inspection.evidence()}
        if CALL_AUDIENCE.get() in {"web", "operator"}:
            result["mount_candidates"] = mount_candidates(self.config)
        for name in [*self.config.roots, *(["library"] if self.config.library else [])]:
            try:
                root = self.files.root(name)
            except AgentError as exc:
                result["roots"][name] = {"error": exc.code}
                continue
            candidates = inspection.candidates(root)
            for candidate in candidates:
                key = hashlib.sha256(encode([name, str(root), candidate]).encode()).hexdigest()
                receipt = self.store.recall(f"path_sample:{key}")
                if receipt:
                    candidate["path_sample"] = receipt
            result["roots"][name] = {"local": str(root), "mount": mount_for(root), "candidates": candidates}
        library = result["roots"].get("library")
        if library:
            for name in self.config.roots:
                source = result["roots"][name]
                result["link_checks"][name] = (
                    space.link_feasibility(Path(source["local"]) / "sample.mkv", Path(library["local"]) / "sample.mkv")
                    if "local" in source and "local" in library
                    else {"hardlink": "unverified", "symlink_in_consumer": "unverified"})
        return result

    def _resolve_sample(self, base, file):
        local_path = self.files.path(base, file)
        if local_path.suffix.lower() not in VIDEO or not local_path.is_file():
            raise AgentError("invalid_media", "Expected a readable video sample")
        actual = local_path.resolve(strict=True)
        if not any(actual.is_relative_to(path) for path in [base, *self.config.roots.values()]):
            raise AgentError("unsafe_path", "Video resolves outside authorized storage")
        return actual

    @capability('mutate')
    def verify_path_sample(self, root: str, file: str, consumer: str, receipt: dict):
        if root != "library" and root not in self.config.roots:
            raise AgentError("not_found", "Unknown storage root")
        if not isinstance(receipt, dict) or set(receipt) != {"path", "size", "sample_sha256"}:
            raise AgentError("invalid_arguments", "Expected a path sample receipt from the consumer environment")
        base = self.files.root(root)
        candidate_path = absolute(receipt["path"])
        actual = self._resolve_sample(base, file)
        candidates = self.inspect_paths()["roots"][root]["candidates"]
        found = [candidate for candidate in candidates if candidate["service"] == consumer
                 and absolute(candidate["visible_path"]).joinpath(*relative(file, portable=self.files.portable(base)).parts) == candidate_path]
        if len(found) != 1:
            raise AgentError("configuration", "Sample path does not uniquely match the proposed consumer mapping")
        if sample_signature(actual) != {key: receipt[key] for key in ("size", "sample_sha256")}:
            raise AgentError("target_changed", "Consumer path resolves to different content")
        candidate = {key: value for key, value in found[0].items() if key != "path_sample"}
        key = hashlib.sha256(encode([root, str(base), candidate]).encode()).hexdigest()
        proof = {"sample": file, "consumer_path": receipt["path"], "verified_at": time.time()}
        self.store.remember(f"path_sample:{key}", proof)
        return proof

    @capability('read', audiences=('mcp', 'chat'))
    def inspect_qbit_paths(self, instance: str, torrent_hash: str):
        if not isinstance(torrent_hash, str) or not re.fullmatch(r"[a-fA-F0-9]{40,64}", torrent_hash):
            raise AgentError("invalid_arguments", "Expected a torrent hash")
        adapter = self.qbit(instance)
        torrent = adapter.torrent(torrent_hash.lower())
        if not torrent:
            raise AgentError("not_found", "Torrent was not found in this downloader")
        files = adapter.files(torrent_hash)
        save = absolute(torrent["save_path"])
        candidates = []
        for name, root in self.inspect_paths()["roots"].items():
            if name == "library":
                continue
            for entry in root.get("candidates", []):
                if entry["service"] != f"qbit.{instance}":
                    continue
                remote = absolute(entry["visible_path"])
                if not save.is_relative_to(remote):
                    continue
                verified = 0
                for file in (file for file in files[:30] if file.get("progress") == 1):
                    filename = source_relative(file["name"].replace("\\", "/"))
                    mapped = Path(*save.relative_to(remote).parts, *filename.parts).as_posix()
                    try:
                        local = self.files.file(self.files.root(name), mapped)
                        verified += local.stat().st_size == file["size"]
                    except (AgentError, OSError):
                        continue
                    if verified >= 3:
                        break
                candidates.append({"remote": str(remote), "source": name, "matching_samples": verified})
        return {"save_path": str(save), "candidates": candidates}

    @capability('read', audiences=('mcp', 'chat', 'goal'))
    def inspect_collection(self, source: str, directory: str = "", limit: int = 100, offset: int = 0):
        self.bounds(limit, offset)
        if source not in self.config.roots:
            raise AgentError("not_found", "Unknown source root")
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
            raise AgentError("invalid_arguments", "Provide a configured source and one to four paths")
        if include_anidb and len(paths) != 1:
            raise AgentError("invalid_arguments", "Request one video per AniDB lookup")
        root = self.files.root(source)
        result = []
        for name in paths:
            try:
                path = self.files.file(root, name)
            except OSError:
                result.append({"path": name, "error": "file_unavailable"})
                continue
            if path.suffix.lower() not in VIDEO:
                raise AgentError("invalid_media", "Media evidence requires a source video")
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
            raise AgentError("invalid_arguments", "Provide a known source and a non-empty search term")
        return self.store.mapping_history(source, query, limit)

    @capability('read', audiences=('mcp', 'chat', 'planner'), limit=PAGE_100, offset=OFFSET)
    def library_search(self, query: str = "", limit: int = 100, offset: int = 0):
        self.bounds(limit, offset)
        root = self.files.root("library")
        items = ({"target": path.relative_to(root).as_posix(), "accessible": path.is_file()}
                 for path, _ in media_files(root) if query.casefold() in path.relative_to(root).as_posix().casefold())
        from itertools import islice
        return list(islice(items, offset, offset + limit))

    @capability('read', audiences=('mcp', 'chat', 'planner'), kind={"enum": ["movie", "tv"]})
    def search_metadata(self, title: str, kind: str = "movie", year: int | None = None):
        if not isinstance(title, str) or not 1 <= len(title) <= 300:
            raise AgentError("invalid_arguments", "Expected a title of 1–300 characters")
        return self.tmdb().search(title, kind, year)

    @capability('read', audiences=('mcp', 'chat', 'planner'), tmdb_id=TMDB_ID,
                description="Get a candidate movie's original title, date and runtime to compare with source duration")
    def inspect_movie(self, tmdb_id: int):
        if type(tmdb_id) is not int or tmdb_id <= 0:
            raise AgentError("invalid_arguments", "Expected a positive TMDB identifier")
        item = self.tmdb().get(f"/movie/{tmdb_id}")
        return {key: item.get(key) for key in ("id", "title", "original_title", "release_date", "runtime")}

    @capability('read', audiences=('mcp', 'chat', 'planner'), tmdb_id=TMDB_ID)
    def list_seasons(self, tmdb_id: int):
        if type(tmdb_id) is not int or tmdb_id <= 0:
            raise AgentError("invalid_arguments", "Expected a positive TMDB identifier")
        show = self.tmdb().get(f"/tv/{tmdb_id}")
        return [{key: season.get(key) for key in ("season_number", "episode_count", "name", "air_date")}
                for season in show.get("seasons", [])]

    @capability('read', audiences=('mcp', 'chat', 'planner'), tmdb_id=TMDB_ID, seasons={"items": {"type": "integer", "minimum": 0}, "minItems": 1, "maxItems": 4})
    def inspect_series(self, tmdb_id: int, seasons: list[int]):
        if type(tmdb_id) is not int or tmdb_id <= 0 or not isinstance(seasons, list) or not 1 <= len(seasons) <= 4:
            raise AgentError("invalid_arguments", "Provide a series identifier and one to four seasons")
        if any(type(season) is not int or season < 0 for season in seasons):
            raise AgentError("invalid_arguments", "Season numbers must be nonnegative integers")
        adapter = self.tmdb()
        show = adapter.get(f"/tv/{tmdb_id}")
        identities = [show.get("name"), show.get("original_name")]
        # Search the library for the metadata titles with one directory traversal.
        queries = {value.casefold() for value in identities if isinstance(value, str) and value.strip()}
        root = self.files.root("library")
        existing = []
        if queries:
            for path, _ in media_files(root):
                relative_name = path.relative_to(root).as_posix()
                if any(query in relative_name.casefold() for query in queries):
                    existing.append(relative_name)
                    if len(existing) == 100:
                        break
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
            raise AgentError("invalid_arguments", "Expected a positive TMDB identifier")
        return [{key: group.get(key) for key in ("id", "name", "type", "episode_count", "group_count")}
                for group in self.tmdb().episode_groups(tmdb_id)[:50]]

    @capability('read', audiences=('mcp', 'chat', 'planner'))
    def get_episode_group(self, group_id: str):
        """One ordering: its groups with each episode's position and the TMDB season and episode it maps to."""
        if not isinstance(group_id, str) or not re.fullmatch(r"[0-9a-f]{24}", group_id):
            raise AgentError("invalid_arguments", "Expected a TMDB episode group identifier")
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
            raise AgentError("invalid_arguments", "Expected a positive TMDB ID and nonnegative season")
        primary = self.config.language
        alternate = alternate_language if alternate_language is not None else ("ja-JP" if primary == "en-US" else "en-US")
        if not isinstance(alternate, str) or not re.fullmatch(r"[a-z]{2}(?:-[A-Z]{2})?", alternate) or alternate == primary:
            raise AgentError("invalid_arguments", "Provide a different TMDB language, such as en-US")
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
            raise AgentError("invalid_arguments", "Present episodes must be a list of integers")
        today = date.today().isoformat()
        return [episode for episode in self.tmdb().episodes(tmdb_id, season)
                if episode.get("air_date") and episode["air_date"] <= today
                and episode["episode_number"] not in present]
