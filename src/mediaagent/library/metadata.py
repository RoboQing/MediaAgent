"""Prepare, preview and verify local TMDB sidecars under the executor's storage lock."""

import hashlib
import json
import os
import stat
import time
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as XML

from ..domain import VIDEO, matches_tmdb_season
from ..errors import AgentError
from ..i18n import msg
from ..integrations import ScrapeTarget
from ..integrations.metadata.tmdb import MAX_POSTER
from ..recognition.recognition import work_details
from .execution import seed_location, seed_stamp
from .nfo import language_mismatches, matching_nfos, scraped_nfo, seed_nfo
from .operations import WriteSidecar, directory_id, entry_id
from .uploads import classify


def invalid_data():
    return AgentError("scrape_unresolved", msg("metadata_data"), details={"hint": "builtin_metadata"})


def text(value, *, required=False):
    if value is None and not required:
        return ""
    if (not isinstance(value, str) or len(value) > 65536 or required and not value.strip()
            or any(ord(c) < 32 and c not in "\r\n\t" or 0xD800 <= ord(c) <= 0xDFFF
                   or c in "\ufffe\uffff" for c in value)):
        raise invalid_data()
    return value.strip()


def nfo(kind, identifier, title, plot, *, year=None, original=None, premiered=None, season=None, episodes=()):
    root = XML.Element(kind)
    for tag, value in (("title", title), ("originaltitle", original), ("year", year), ("plot", plot),
                       ("premiered", premiered), ("season", season)):
        if value is not None and value != "":
            XML.SubElement(root, tag).text = str(value)
    for number in episodes:
        XML.SubElement(root, "episode").text = str(number)
    XML.SubElement(root, "uniqueid", type="tmdb", default="true").text = str(identifier)
    XML.SubElement(root, "tmdbid").text = str(identifier)
    payload = XML.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"
    if len(payload) > 1024 * 1024:
        raise invalid_data()
    return payload


def episode_nfo(tmdb, item):
    identifier, season, numbers = item["tmdb_id"], item["season"], item["episodes"]
    entries = {}
    rows = tmdb.episodes(identifier, season)
    if not isinstance(rows, list):
        raise invalid_data()
    for row in rows:
        if not matches_tmdb_season(row, identifier, season) or type(row.get("episode_number")) is not int:
            raise invalid_data()
        number = row["episode_number"]
        if number in numbers:
            if number in entries or type(row.get("id")) is not int or row["id"] <= 0:
                raise invalid_data()
            entries[number] = row
    if not numbers or set(numbers) != entries.keys():
        raise invalid_data()
    names = [text(entries[number].get("name"), required=True) for number in numbers]
    plots = [text(entries[number].get("overview")) for number in numbers]
    return nfo("episodedetails", entries[numbers[0]]["id"], " / ".join(names), "\n\n".join(plots),
               season=season, episodes=numbers)


def valid_poster(data):
    """Check JPEG framing, dimensions and a nonempty scan without decoding arbitrary remote pixels."""
    if (not isinstance(data, bytes) or not 32 <= len(data) <= MAX_POSTER
            or not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9")):
        return False
    offset, frame = 2, False
    while offset + 4 < len(data) and data[offset] == 255:
        marker = data[offset + 1]
        length = int.from_bytes(data[offset + 2:offset + 4], "big")
        end = offset + 2 + length
        if length < 2 or end >= len(data) - 2:
            return False
        if marker in (0xC0, 0xC1, 0xC2):
            height = int.from_bytes(data[offset + 5:offset + 7], "big")
            width = int.from_bytes(data[offset + 7:offset + 9], "big")
            frame = length >= 11 and 0 < width <= 4096 and 0 < height <= 4096
        if marker == 0xDA:
            return frame and length >= 8
        offset = end
    return False


def existing_nfo(path, item, tag):
    node = scraped_nfo(path)
    if node is None or node.tag != tag or not node.findtext("title", "").strip():
        return False
    if tag == "episodedetails":
        return (node.findtext("season") == str(item["season"])
                and [n.text for n in node.findall("episode")] == [str(n) for n in item["episodes"]])
    ids = {n.text for n in node.findall("tmdbid") + node.findall("uniqueid[@type='tmdb']")}
    return ids == {str(item["tmdb_id"])}


def existing_poster(folder, video):
    stems = {"poster", "folder", "cover", video.stem.casefold(), video.stem.casefold() + "-poster"}
    for path in folder.iterdir():
        if path.stem.casefold() in stems and path.suffix.lower() in {".jpg", ".png", ".jpeg", ".webp"}:
            return path


def stamp(path):
    try:
        return entry_id(path.lstat(), path)
    except FileNotFoundError:
        return None


class MetadataFiles:
    """One work folder. Episodes share the work NFO and the poster."""

    def __init__(self, executor, library, items):
        self.executor, self.library, self.items = executor, library, items
        self.files = []
        self.operations = {}
        self.retry = False
        self.evidence = self.video_evidence()

    def video_evidence(self):
        result = []
        for item in self.items:
            video = self.executor.files.path(self.library, item["target"])
            result.append((entry_id(video.lstat(), video), entry_id(video.stat(), video), directory_id(video.parent)))
        return result

    def add(self, path, kind, content=None, *, replace=None, status="create", reason=None):
        target = path.relative_to(self.library).as_posix()
        row = {"target": target, "kind": kind, "status": status}
        if reason:
            row["reason"] = msg(reason)
        if content is not None:
            operation = WriteSidecar(path, content)
            row["bytes"] = operation.preview()["bytes"]
            self.operations[target] = (operation, replace, stamp(path), directory_id(path.parent))
        self.files.append(row)

    def prepare_nfo(self, item, path, tag, data):
        if not os.path.lexists(path):
            self.add(path, tag, data)
            return True
        if existing_nfo(path, item, tag):
            self.add(path, tag, status="kept", reason="metadata_kept")
            return True
        if tag != "episodedetails" and path == self.library / seed_location(item):
            seed = WriteSidecar(path, seed_nfo(item["type"], item["tmdb_id"], item["title"], item["year"]))
            owned = self.executor.store.seed_owner(self.executor.config.storage_version,
                                                   path.relative_to(self.library).as_posix(), seed_stamp(path))
            if owned and seed.verify():
                self.add(path, tag, data, replace=seed, status="replace_seed")
                return True
        self.add(path, tag, status="conflict", reason="metadata_conflict")
        return False

    def prepare(self, tmdb):
        first = self.items[0]
        kind, identifier = first["type"], first["tmdb_id"]
        work, record = work_details(tmdb, kind, identifier, respect_content_filter=True)
        if work.year != first["year"]:
            raise invalid_data()
        tag = "movie" if kind == "movie" else "tvshow"
        key = "title" if kind == "movie" else "name"
        data = nfo(tag, identifier, text(record[key], required=True), text(record.get("overview")),
                   year=work.year, original=text(record.get("original_" + key)),
                   premiered=text(record["release_date" if kind == "movie" else "first_air_date"]))
        path = self.library / seed_location(first)
        if kind == "movie":
            alternate = (self.library / first["target"]).with_suffix(".nfo")
            if os.path.lexists(alternate):
                path = alternate
        if not self.prepare_nfo(first, path, tag, data):
            return
        if kind == "tv":
            for item in self.items:
                episode = (self.library / item["target"]).with_suffix(".nfo")
                self.prepare_nfo(item, episode, "episodedetails", episode_nfo(tmdb, item))

        existing = existing_poster(path.parent, Path(first["target"]))
        if existing:
            status = "conflict"
            if stat.S_ISREG(existing.lstat().st_mode):
                with existing.open("rb") as image:
                    if classify(image.read(32)) == "image":
                        status = "kept"
            self.add(existing, "poster", status=status, reason="metadata_" + status)
            return
        destination = path.parent / "poster.jpg"
        if not record.get("poster_path"):
            self.add(destination, "poster", status="unavailable", reason="metadata_no_poster")
            return
        try:
            poster = tmdb.poster(record["poster_path"])
        except AgentError as exc:
            if exc.code not in {"invalid_data", "remote_error", "remote_unavailable"}:
                raise
            self.retry = exc.code != "invalid_data"
            reason = "metadata_download" if self.retry else "metadata_image"
            self.add(destination, "poster", status="unavailable", reason=reason)
            return
        if not valid_poster(poster):
            self.add(destination, "poster", status="unavailable", reason="metadata_image")
            return
        self.add(destination, "poster", poster)

    def digest(self):
        config = self.executor.config
        evidence = []
        for row in self.files:
            key = row["target"]
            data = self.operations.get(key)
            content = hashlib.sha256(data[0].content).hexdigest() if data else None
            evidence.append((row, content, stamp(self.library / key)))
        payload = [config.fingerprint, config.storage_version, config.language, self.items, self.evidence, evidence]
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    def apply(self):
        self.executor.check_configuration()
        self.executor.config.require("scrape_metadata")
        if self.executor.files.root("library") != self.library or self.video_evidence() != self.evidence:
            raise AgentError("target_changed", msg("metadata_changed"))
        for row in self.files:
            target = row["target"]
            if target not in self.operations:
                continue
            operation, seed, original, folder = self.operations[target]
            path = self.executor.files.path(self.library, target)
            if stamp(path) != original or directory_id(path.parent) != folder:
                raise AgentError("target_changed", msg("metadata_changed"))
            if seed is not None:
                owner = self.executor.store.seed_owner(self.executor.config.storage_version, target, seed_stamp(path))
                if not owner or not seed.verify():
                    raise AgentError("target_changed", msg("metadata_changed"))
                seed.rollback()
            try:
                operation.apply()
            except OSError:
                # Create-only writes leave an intervening user file untouched, even on recovery.
                if seed and not os.path.lexists(path) and directory_id(path.parent) == folder:
                    if seed.apply() and (restored := seed_stamp(path)):
                        self.executor.store.remember(owner, restored)
                raise
            if not operation.verify():
                raise AgentError("scrape_failed", msg("metadata_partial"), details={"hint": "builtin_metadata"})
            row["status"] = "written"
            self.executor.store.remember(f"metadata:{self.executor.config.storage_version}:{target}", stamp(path))


def builtin_metadata(executor, tmdb, items, *, preview=False, expected_digest=None):
    if executor.config.metadata_mode != "builtin":
        raise AgentError("configuration", msg("metadata_mode"))
    library = executor.files.root("library")
    groups = defaultdict(list)
    for item in items:
        if Path(item["target"]).suffix.lower() in VIDEO:
            groups[ScrapeTarget.from_record(item).folder].append(item)
    rows, missing = [], []
    retry = False
    result = {"files": rows, "missing": missing, "language": executor.config.language}
    for folder, group in groups.items():
        first = group[0]
        if any((r["type"], r["tmdb_id"]) != (first["type"], first["tmdb_id"]) for r in group):
            raise invalid_data()
        sidecars = MetadataFiles(executor, library, group)
        try:
            sidecars.prepare(tmdb)
        except AgentError as exc:
            if exc.code == "invalid_mapping":
                raise invalid_data() from None
            raise
        if len(items) == 1:
            result.update(item=first["target"], title=first["title"], digest=sidecars.digest())
        if expected_digest is not None and expected_digest != result.get("digest"):
            raise AgentError("target_changed", msg("metadata_changed"))
        if not preview:
            owner = executor.store.reserve_scrape([str(library / folder)], time.time(), 30)
            if not owner:
                raise AgentError("busy", msg("metadata_busy"), details={"hint": "builtin_metadata"})
            try:
                sidecars.apply()
            finally:
                executor.store.finish_scrape(owner, 0)
        rows.extend(sidecars.files)
        retry |= sidecars.retry
        incomplete = any(row["status"] not in {"kept", "written"} for row in sidecars.files)
        missing.extend(item["target"] for item in group if incomplete or not matching_nfos(item, library))
    verified = not missing
    result.update(verified=verified, status="preview" if preview else "verified" if verified else "partial",
                  language_mismatches=language_mismatches(items, library))
    if not verified and not preview:
        result.update(exhausted=not retry, details={"hint": "builtin_metadata", "message": msg("metadata_partial")})
    return result
