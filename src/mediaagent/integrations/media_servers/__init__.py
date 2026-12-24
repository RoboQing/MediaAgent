"""Common library types and local file evidence for media server clients."""

from pathlib import Path

from ...domain import VIDEO
from ...errors import AgentError
from ...paths.topology import absolute


SECTION_TYPES = {"movie", "show", "artist", "photo"}
MAX_PAGES = 10_000


def library_catalog(rows, sensitive, *, complete=True):
    """Bound display data and reject credential echoes before returning it to the application."""
    sections = []
    reason = None
    for kind, key, raw_title, paths in rows:
        if not isinstance(raw_title, str):
            raw_title = ""
        title = "".join(char for char in raw_title[:160] if char.isprintable())
        if sensitive(raw_title) or sensitive(title):
            title = ""
        if not isinstance(paths, list):
            paths = []
            complete = False
        if len(paths) > 32 and not reason:
            reason = "limit"
        locations = []
        for raw in paths[:32]:
            if isinstance(raw, str) and sensitive(raw):
                reason = "sensitive_location"
                continue
            try:
                path = str(absolute(raw))
            except AgentError:
                complete = False
                continue
            if sensitive(path):
                reason = "sensitive_location"
                continue
            locations.append(path)
        sections.append({"id": key, "type": kind, "title": title, "locations": locations})
    if reason:
        return {"sections": sections, "complete": False, "reason": reason}
    return {"sections": sections, "complete": complete}


def verification_targets(server, items, library, locations):
    """Index projected paths or, for a manually selected library, full relative targets."""
    roots = None if locations is None else [absolute(location) for location in locations]
    grid = {"movie": {}, "tv": {}}
    for item in items:
        target = Path(item["target"])
        if target.suffix.lower() not in VIDEO:
            continue
        if roots is None:
            paths = {server.path_space.library_path("plex", library, item["target"], server.visible_root)}
        else:
            paths = {type(root)(*target.parts) for root in roots}
            item = {**item, "expected_bytes": item["fingerprint"][2]}
        for path in paths:
            grid[item.get("type", "movie")].setdefault(path, []).append(item)
    for kind, candidates in grid.items():
        if candidates:
            wanted = {item["target"] for group in candidates.values() for item in group}
            yield kind, candidates, roots, wanted


def matching_targets(candidates, roots, path, size):
    if roots is None:
        matches = candidates.get(path, ())
    elif any(path.is_relative_to(root) for root in roots):
        matches = (item for parent in path.parents for item in candidates.get(path.relative_to(parent), ()))
    else:
        return
    for item in matches:
        if "expected_bytes" not in item or str(item["expected_bytes"]) == str(size):
            yield item
