"""Directory catalogue for work-scoped live library checks."""

import os
import stat
import time
from pathlib import Path

from .nfo import read_nfo
from ..domain import VIDEO
from .files import reparse

RACY_NS = 2_000_000_000


def find_scopes(library, store, matches, season_pattern, work_pattern, listing=None):
    key = f"work_directories:{library}"
    saved = listing or store.recall(key) or {}
    now = time.time()
    entries = {}
    scopes = {}

    def visit(directory):
        label = directory.relative_to(library).as_posix()
        entry = saved.get(label)
        if entry and entry["work"] and now - entry["checked"] < 300 and not matches(directory.name, entry["metadata"]):
            entries[label] = entry
            return
        try:
            info = directory.lstat()
        except FileNotFoundError:  # renamed or removed since a cached listing that shared its parent's stamp
            return
        if reparse(info) or not stat.S_ISDIR(info.st_mode):
            return
        stamp = [info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns]
        # A listing taken within the filesystem's timestamp granularity of the last change can miss a
        # later change that leaves the same mtime (racy-clean); list such directories again.
        racy = entry and entry["stamp"][2] >= int(entry["checked"] * 1e9) - RACY_NS
        if not entry or entry["stamp"] != stamp or now - entry["checked"] >= 300 or (racy and saved is not listing):
            metadata = []
            if directory != library:
                for filename, tags in (("tvshow.nfo", ("tvshow", "tv")), ("movie.nfo", ("movie", "movie"))):
                    data = read_nfo(directory / filename)
                    if data is not None and data.tag == tags[0]:
                        metadata.append({"kind": tags[1],
                                         "id": data.findtext("uniqueid[@type='tmdb']") or data.findtext("tmdbid") or "",
                                         "titles": [data.findtext(tag, "") for tag in ("title", "originaltitle")]})
            work = directory != library and (metadata or work_pattern.search(directory.name))
            folders, flat = [], False
            if not work:
                try:
                    with os.scandir(directory) as children:
                        for child in children:
                            if child.is_dir(follow_symlinks=False):
                                folders.append(child.name)
                            elif Path(child.name).suffix.lower() in VIDEO:
                                flat = True
                except FileNotFoundError:
                    return
            entry = {"stamp": stamp, "checked": now, "folders": sorted(folders),
                     "flat": flat and not any(season_pattern.match(x) for x in folders), "metadata": metadata,
                     "work": bool(work or any(season_pattern.match(x) for x in folders))}
        entries[label] = entry
        if directory != library and matches(directory.name, entry["metadata"]):
            scopes[directory] = True
            return
        if not entry["work"]:
            if entry["flat"]:
                scopes[directory] = False
            for name in entry["folders"]:
                visit(directory / name)

    visit(library)
    if listing is not None:
        listing.update(entries)
    elif entries != saved:
        store.remember(key, entries)
    return scopes
