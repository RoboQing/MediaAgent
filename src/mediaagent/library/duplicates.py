"""Read-only checks for duplicate videos at different library paths."""

import os
import re
from collections import defaultdict
from functools import lru_cache

from .nfo import normalized, read_nfo
from .catalog import find_scopes
from ..paths.directories import open_directory
from ..paths.validation import relative
from ..errors import AgentError
from ..i18n import msg
from ..domain import VIDEO
from .files import media_files, reparse
from ..recognition.recognition import MOVIE


EPISODE = re.compile(
    r"(?<![a-z0-9])(?:S0*(?P<sxe>\d{1,2})[ ._]*E|0*(?P<cross>\d{1,2})x)"
    r"0*(?P<first>\d{1,3})(?:[ ._]*(?:-E?|-?E|x)0*(?P<last>\d{1,3}))?(?![a-z0-9])",
    re.IGNORECASE,
)
SEASON = re.compile(r"^(?:season[ ._-]*\d+|specials)$", re.IGNORECASE)
YEAR = re.compile(r"^(.*?)\s*\((\d{4})\)\s*$")
TMDB_TAG = re.compile(r"[\[{]tmdb-(\d+)[\]}]", re.IGNORECASE)


def tmdb_id(nfo):
    if nfo is not None:
        value = nfo.findtext("uniqueid[@type='tmdb']") or nfo.findtext("tmdbid") or ""
        if value.strip().isascii() and value.strip().isdigit():
            try:
                return int(value)
            except ValueError:  # Untrusted NFO exceeds Python's integer digit limit.
                return None
    return None


def episode_numbers(path, episode_nfo):
    numbers = set()
    for match in EPISODE.finditer(path.stem):
        season = int(match["sxe"] or match["cross"])
        start = int(match["first"])
        end = int(match["last"] or start)
        numbers.update((season, number) for number in range(start, max(start, end) + 1))
    if episode_nfo is not None and episode_nfo.tag == "episodedetails":
        season = episode_nfo.findtext("season", "").strip()
        episode = episode_nfo.findtext("episode", "").strip()
        if season.isdecimal() and episode.isdecimal():
            numbers.add((int(season), int(episode)))
    return numbers


def name_key(value):
    value = TMDB_TAG.sub("", value).strip()
    match = YEAR.match(value)
    return (normalized(match[1]), int(match[2])) if match else (normalized(value), None)


SEASON_NUMBER = re.compile(r"^(?:season|s)[ ._-]*0*(\d{1,3})$|^第\s*0*(\d{1,3})\s*季$", re.IGNORECASE)


def season_number(name):
    if name.casefold() == "specials":
        return 0
    match = SEASON_NUMBER.match(name)
    return int(match[1] or match[2]) if match else None


def existing_show_layout(directory, folders, nfo, *, known=False):
    """Recognize an identifiable show folder and its existing seasons."""
    if nfo is not None and nfo.tag != "tvshow":
        nfo = None
    identifiable = (TMDB_TAG.search(directory.name) or name_key(directory.name)[1] is not None
                    or tmdb_id(nfo) is not None)
    seasons = {}
    for folder in sorted(folders):
        if (number := season_number(folder)) is not None:
            seasons.setdefault(number, folder)
    if (known or identifiable) and (seasons or nfo is not None):
        return nfo, seasons
    return None


def existing_work_dirs(library, store, works, storage, listing=None):
    """Locate the library folder of each TV work so new episodes join it instead of a parallel folder.

    A folder belongs to a work when its tvshow.nfo or {tmdb-ID} tag carries the work's id, or,
    without any id, when its "Title (Year)" matches a TMDB title or alias and the year. A work
    with several candidate folders is left to the default layout and reported as ambiguous.
    """
    names = {}
    for work in works:
        if work["type"] == "tv":
            names[work["tmdb_id"]] = {(normalized(title), work["year"])
                                      for title in (work["title"], *work.get("aliases", []))}
    if not names:
        return {}, []

    def owners(name, nfo):
        ids = set()
        if (work := tmdb_id(nfo if nfo is not None and nfo.tag == "tvshow" else None)) is not None:
            ids.add(work)
        if tag := TMDB_TAG.search(name):
            ids.add(int(tag[1]))
        if ids:
            return ids & names.keys()
        key = name_key(name)
        return {work for work, titles in names.items() if key in titles}

    def matches(name, metadata):
        ids = {int(entry["id"]) for entry in metadata if entry["kind"] == "tv" and entry["id"].strip().isdigit()}
        return bool(ids & names.keys() if ids else owners(name, None))

    found = defaultdict(list)
    historical = defaultdict(set)
    for work, target in store.prior_show_targets(storage, names):
        path = relative(target)
        if len(path.parts) >= 3 and season_number(path.parent.name) is not None:
            historical[library / path.parent.parent].add(work)

    directories = find_scopes(library, store, matches, SEASON, YEAR, listing)
    for directory in directories.keys() | historical.keys():
        if directory == library:
            continue
        target = directory.relative_to(library).as_posix()
        try:
            with open_directory(directory) as handle, os.scandir(handle) as entries:
                folders = [child.name for child in entries if child.is_dir(follow_symlinks=False)]
        except (FileNotFoundError, NotADirectoryError):
            continue
        nfo = read_nfo(directory / "tvshow.nfo")
        layout = existing_show_layout(directory, folders, nfo, known=directory in historical)
        if layout is None:
            continue  # not a show folder, for example a movie with the same title
        nfo, seasons = layout
        ids = owners(directory.name, nfo)
        if tmdb_id(nfo) is None and not TMDB_TAG.search(directory.name):
            ids = historical.get(directory, ids)
        for work in ids:
            found[work].append({"path": target, "seasons": seasons})
    existing = {("tv", work): folders[0] for work, folders in found.items() if len(folders) == 1}
    ambiguous = sorted(folder["path"] for folders in found.values() if len(folders) > 1 for folder in folders)
    return existing, ambiguous


def validate_additions(library, videos, additions, store, full_scan=False, listing=None):
    if not additions:
        return {}

    def conflict(target, existing):
        first, second = target.relative_to(library), existing.relative_to(library)
        raise AgentError("duplicate_media", msg("fs_conflict", target=first, conflicts=second),
                         details={"conflicts": {first.as_posix(): [second.as_posix()]}})

    identities = {}
    by_source = {}
    for item, target in videos:
        device_inode = tuple(item["fingerprint"][:2])
        if device_inode[1]:
            if device_inode in by_source:
                conflict(target, by_source[device_inode])
            by_source[device_inode] = target
        if not item.get("tmdb_id"):
            continue
        kind, work = item["type"], item["tmdb_id"]
        segments = [(item["season"], ep) for ep in item["episodes"]] if kind == "tv" else [(None, None)]
        for season, episode in segments:
            key = (kind, work, season, episode)
            if key in identities:
                conflict(target, identities[key])
            identities[key] = target

    added_sources = {tuple(item["fingerprint"][:2]): target for item, target in additions
                     if item["fingerprint"][1]}
    by_id = defaultdict(list)
    by_name = defaultdict(list)
    for item, target in additions:
        if not item.get("tmdb_id"):
            continue
        kind = item["type"]
        entry = (item, target)
        by_id[kind, item["tmdb_id"]].append(entry)
        for name in {item["title"], *item.get("aliases", [])}:
            by_name[kind, normalized(name)].append(entry)

    def matches(name, metadata):
        tag = TMDB_TAG.search(name)
        if tag and any(int(tag[1]) == work for _, work in by_id):
            return True
        for entry in metadata:
            work = entry["id"].strip()
            if work.isascii() and work.isdigit() and (entry["kind"], int(work)) in by_id:
                return True
        for title, year in map(name_key, [name, *(title for entry in metadata for title in entry["titles"])]):
            for kind in ("tv", "movie"):
                if any(year is None or year == item["year"] for item, _ in by_name.get((kind, title), ())):
                    return True
        return False

    scopes = {library: True} if full_scan else find_scopes(library, store, matches, SEASON, YEAR, listing)
    conflicts = defaultdict(set)

    # A validation sees the live filesystem. Cache sidecars only for this pass.
    @lru_cache(maxsize=2048)
    def nfo(path):
        return read_nfo(path)

    for path, info in (entry for directory, recursive in scopes.items()
                       for entry in media_files(directory, recursive)):
        if path.suffix.lower() not in VIDEO:
            continue
        if reparse(info):
            try:
                info = path.stat()
            except FileNotFoundError:
                pass
        duplicate = added_sources.get((info.st_dev, info.st_ino))
        if duplicate is not None and duplicate != path:
            conflicts[duplicate].add(path)
        if not by_id:
            continue

        parents = path.relative_to(library).parents
        folders = [folder for folder in parents if folder.name]
        show_dir, show = next(((folder, data) for folder in folders
                               if (data := nfo(library / folder / "tvshow.nfo")) is not None and data.tag == "tvshow"),
                              (None, None))
        episode_match = EPISODE.search(path.stem)
        season_dir = next((folder for folder in folders if SEASON.match(folder.name)), None)
        looks_like_tv = show is not None or episode_match is not None or season_dir is not None
        movie_nfo = None
        if not looks_like_tv:
            movie_nfo = next((data for candidate in (path.with_suffix(".nfo"), path.parent / "movie.nfo")
                              if (data := nfo(candidate)) is not None and data.tag == "movie"), None)
        kinds = ("tv",) if looks_like_tv else ("movie",) if movie_nfo is not None else ("tv", "movie")
        for kind in kinds:
            directory = parents[0]
            if kind == "tv":
                directory = show_dir or (season_dir.parent if season_dir is not None else directory)
            metadata = show if kind == "tv" else movie_nfo
            work = tmdb_id(metadata)
            if work is None:
                tag = next((m for name in (path.stem, directory.name)
                            if (m := TMDB_TAG.search(name))), None)
                work = int(tag[1]) if tag else None
            if work is not None:
                candidates = by_id.get((kind, work), ())
            else:
                names = {name_key(directory.name)}
                if metadata is not None:
                    for tag_name in ("title", "originaltitle"):
                        if title := metadata.findtext(tag_name, "").strip():
                            names.add(name_key(title))
                if kind == "tv" and episode_match:
                    names.add(name_key(path.stem[:episode_match.start()].rstrip(" ._-")))
                if kind == "movie" and (movie := MOVIE.search(path.stem)):
                    names.add((normalized(movie["title"]), int(movie["year"])))
                candidates = [(item, target) for title, year in names
                              for item, target in by_name.get((kind, title), ())
                              if year is None or year == item["year"]]
            if not candidates:
                continue
            episodes = episode_numbers(path, nfo(path.with_suffix(".nfo"))) if kind == "tv" else set()
            for item, target in candidates:
                if path == target:
                    continue
                if kind == "movie" or not episodes or any((item["season"], ep) in episodes for ep in item["episodes"]):
                    conflicts[target].add(path)
    return conflicts
