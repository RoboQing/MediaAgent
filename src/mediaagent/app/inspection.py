"""Read-only inspection of storage, paths, downloads, sources and TMDB metadata.

Relies on Service attributes: config, files, store, plus bounds(), tmdb() and qbit() from
ConfigurationService.
"""

import errno
import hashlib
import os
import re
import shutil
import stat
import time
from collections import defaultdict
from pathlib import Path

from ..config.proposals import effective_endpoint, subject_hash
from ..config.catalog import LIBRARY_MESSAGES, SETTINGS_CATALOG, display
from ..config.libraries import PLEX_TYPES, default_sections, library_layout
from ..capabilities import OFFSET, PAGE_100, TMDB_ID, capability
from ..config.file_service import CALL_AUDIENCE, PLEX_PROVISIONAL, require_confirmation
from ..integrations.media_servers.plex import SECTION_TYPES
from ..integrations.http import REQUEST_DEADLINE, contains_secret, secret, secret_directory
from ..config import AgentError
from ..paths.directories import open_directory
from ..paths.validation import relative, source_relative
from ..domain import VIDEO
from ..library.files import media_files
from ..recognition import anidb
from ..recognition.media_evidence import probe_video
from ..recognition.recognition import parse
from ..store.store import encode
from ..paths.topology import absolute, local_mounts, mount_for, remote_key, sample_signature
from ..paths.pathspace import PathSpace, mapped_download_ref


def mount_candidates(config, mounts=None):
    reserved = [Path(p) for p in ("/dev", "/proc", "/sys", "/etc", "/run", "/tmp", "/usr", "/boot")]
    reserved.extend((config.filename.parent, config.state, secret_directory()))
    return [row for row in (local_mounts() if mounts is None else mounts) if
        (path := Path(row["path"])) != Path("/") and not any(
            path == p or p in path.parents or path in p.parents for p in reserved) and os.path.isdir(path)]


# Kernel interfaces can be mounted at arbitrary paths inside a media share.
SPECIAL_FILESYSTEMS = frozenset("""
    proc sysfs devtmpfs devpts cgroup cgroup2 securityfs debugfs tracefs configfs
    pstore efivarfs bpf fusectl mqueue hugetlbfs rpc_pipefs binfmt_misc autofs
    nsfs selinuxfs smackfs resctrl functionfs usbfs
""".split())
FOLDER_LIMIT = 200
ENTRY_LIMIT = 1000
PREVIEW_LIMIT = 5


DOWNLOAD_NAMES = {"download", "downloads", "下载", "下載", "torrents"}
MEDIA_NAMES = {"media", "library", "媒体库", "媒體庫"}


def download_tree(path, sources):
    return path.name.casefold() in DOWNLOAD_NAMES or any(
        path.is_relative_to(source) or source.is_relative_to(path) for source in sources)


def guide_libraries(config, root, folders, occupied, language):
    if root.name.casefold() in DOWNLOAD_NAMES:
        return []
    layout = config.layout
    configured = ("libraries" in config.data.get("library", {}) or config.data.get("destinations"))
    keep = configured and (config.library or layout != library_layout({}))
    rows = list(layout["libraries"]) if keep else []
    names = {row["name"] for row in rows}
    paths = {row["folder"].casefold() for row in rows}

    def append(name, folder, kind):
        base = name
        index = 1
        while name in names:
            index += 1
            name = f"{base} ({index})"
        rows.append({"name": name, "folder": folder, "type": kind})
        names.add(name)
        paths.add(folder.casefold())

    for row in folders:
        path = row["folder"].casefold()
        if not any(path == existing or existing.startswith(path + "/") for existing in paths):
            append(row["name"], row["folder"], row["type"])
    for kind, chinese, english in (("movie", "电影", "Movies"), ("tv", "电视剧", "TV Shows")):
        if not any(row["type"] == kind for row in rows):
            base = chinese if language.startswith("zh") else english
            folder = base
            index = 1
            while folder.casefold() in paths or folder.casefold() in occupied:
                index += 1
                folder = f"{base} ({index})"
            if not download_tree(root / folder, config.roots.values()):
                append(folder, folder, kind)
    return rows


def classify_library(folder, blocked, deadline=None):
    """Count works one level down without following redirected directories."""
    from ..library.duplicates import EPISODE, YEAR, season_number
    counts = {"movie": 0, "tv": 0}
    truncated = False
    contains_download = False

    def children(path):
        nonlocal truncated, contains_download
        with open_directory(path) as directory, os.scandir(directory) as entries:
            for index, entry in enumerate(entries):
                if index >= ENTRY_LIMIT or deadline is not None and time.monotonic() >= deadline:
                    truncated = True
                    return
                child = path / entry.name
                if entry.name.startswith(".") or child in blocked:
                    continue
                is_folder = entry.is_dir(follow_symlinks=False)
                if is_folder and entry.name.casefold() in DOWNLOAD_NAMES:
                    contains_download = True
                    continue
                yield child, is_folder

    for child, directory in children(folder):
        if directory:
            movie = show = False
            for file, nested in children(child):
                if nested:
                    show |= season_number(file.name) is not None
                elif file.suffix.lower() in VIDEO:
                    show |= bool(EPISODE.search(file.stem))
                    movie |= bool(YEAR.match(child.name))
            if show or movie:
                counts["tv" if show else "movie"] += 1
        elif child.suffix.lower() in VIDEO:
            counts["tv" if EPISODE.search(child.stem) else "movie"] += 1
    series = folder.name.casefold() in {"tv", "tv shows", "剧集", "电视剧", "anime", "动画", "动漫"}
    kind = "tv" if counts["tv"] > counts["movie"] or counts["tv"] == counts["movie"] and series else "movie"
    return {"name": folder.name, "folder": folder.name, "type": kind, "counts": counts, "truncated": truncated,
            "contains_download": contains_download}


PLEX_INDEX_MATCH = "plex:indexed-library:v3:"


def section_roots(section, folder):
    """Plex roots implied by full named-library folder suffixes in this section."""
    roots = set()
    for value in section["locations"]:
        path = absolute(value)
        suffix = type(path)(folder)
        if len(path.parts) > len(suffix.parts):
            root = path.parents[len(suffix.parts) - 1]
            if root / suffix == path:
                roots.add(str(root))
    return roots


def library_sections(config, catalog, visible_root=None):
    matches = {}
    if not config.library or not catalog["complete"]:
        return matches
    visible_root = visible_root or config.data.get("plex", {}).get("visible_root")
    for library in config.layout["libraries"]:
        try:
            remote = config.path_space.library_path("plex", config.library, library["folder"], visible_root)
        except AgentError:
            continue
        rows = [row for row in catalog["sections"] if str(remote) in row["locations"]]
        manual = [row for row in catalog["sections"] if row["id"] == str(library.get("plex_section"))
                  and any(remote.is_relative_to(absolute(location)) for location in row["locations"])]
        if len(rows) == 1 or len(manual) == 1:
            row = manual[0] if len(manual) == 1 else rows[0]
            matches[library["name"]] = {"section": int(row["id"]), "title": row["title"], "manual": rows != [row],
                                        "mismatch": row["type"] != PLEX_TYPES[library["type"]]}
    return matches


def folder_access(path):
    readable = os.access(path, os.R_OK | os.X_OK)
    return {"path": str(path), "readable": readable, "writable": readable and os.access(path, os.W_OK)}


TORRENT_LIMIT = 50
FILE_LIMIT = 30
PROBE_LIMIT = 12000
TIME_LIMIT = 10
MIN_VIDEO_BYTES = 1024 * 1024
SAMPLE_NAME = re.compile(r"(?:^|[^a-z0-9])samples?(?:$|[^a-z0-9])", re.IGNORECASE)


def _qualifying_video(filename, size):
    return (size >= MIN_VIDEO_BYTES and filename.suffix.lower() in VIDEO
            and not SAMPLE_NAME.search(filename.as_posix()))


class MappingProbeBudget:
    def __init__(self):
        self.deadline = time.monotonic() + TIME_LIMIT
        self.attempts = 0

    def exhausted(self):
        return self.attempts >= PROBE_LIMIT or time.monotonic() >= self.deadline

    def matches(self, files, roots, save, filename, size):
        hits = {}
        unverified = defaultdict(set)
        for remote in (*reversed(save.parents), save):
            relative = save.relative_to(remote).joinpath(*filename.parts).as_posix()
            for name, root in roots.items():
                if self.exhausted():
                    # An untested root could make this file ambiguous.
                    return None, unverified
                self.attempts += 1
                try:
                    local = files.file(root, relative)
                    if local.lstat().st_size == size:
                        hits[remote, name] = str(local)
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except (AgentError, ValueError):
                    # Unsafe paths and non-regular files are ineligible candidates.
                    continue
                except OSError:
                    unverified[remote].add(name)
        return hits, unverified


def _mapping_resolution(instance, save, filename, roots, mappings):
    try:
        return mapped_download_ref(f"qbit.{instance}", save, filename.parts, roots, mappings)
    except AgentError as exc:
        if exc.code == "unmapped_download":
            return None
        raise


def _session_secrets(adapter):
    cookies = adapter.session_secrets() if hasattr(adapter, "session_secrets") else ()
    return cookies if isinstance(cookies, (tuple, list)) else ()


def _private_download_path(path, credentials):
    return contains_secret(path, [v for v in credentials if isinstance(v, str) and len(v) >= 4],
                           reject_unresolved=False)


def _detect_mappings(service, instance, budget, setup_roots=None, credentials=None):
    settings = service.config.data.get("qbittorrent", {}).get(instance)
    if settings is None:
        raise AgentError("not_found", "找不到指定的 qBittorrent 实例。")
    current = settings.get("mappings", [])
    current_by_prefix = defaultdict(list)
    current_keys = {}
    for row in current:
        prefix = absolute(row["remote"])
        current_keys[row["remote"]] = remote_key(prefix)
        current_by_prefix[prefix].append(row)
    result = {
        "mode": "pathspace" if service.config.path_space.has_view(f"qbit.{instance}") else "mappings",
        "revision": service.config.fingerprint[2], "key": display(("qbittorrent", instance, "mappings")),
        "connection": subject_hash(service.config.data, f"qbittorrent:{instance}"),
        "current_mappings": current, "current_keys": current_keys, "unverified_roots": [], "complete": True, "reason": None, "suggestions": [],
    }
    try:
        adapter = service.qbit(instance)
        if credentials is None:
            credentials = set()
        credentials.update(secret(settings, field) for field in ("password", "api_key", "key")
                           if settings.get(field + "_file") or settings.get(field + "_env"))
        credentials.update(_session_secrets(adapter))
        if budget.exhausted():
            return {**result, "complete": False, "reason": "time_budget"}
        torrents = adapter.torrents(filter="completed", sort="completion_on", reverse="true", limit=TORRENT_LIMIT)
    except TimeoutError:
        return {**result, "complete": False, "reason": "time_budget"}
    except AgentError:
        if budget.exhausted():
            return {**result, "complete": False, "reason": "time_budget"}
        raise
    credentials.update(_session_secrets(adapter))
    if not isinstance(torrents, list):
        raise AgentError("invalid_download_data", "下载器返回的种子列表无效。")
    result["complete"] = len(torrents) < TORRENT_LIMIT and not budget.exhausted()
    if setup_roots is not None:
        result["folders"] = {}
    if not torrents:
        if setup_roots is not None and hasattr(adapter, "default_save_path"):
            try:
                default = absolute(adapter.default_save_path())
                credentials.update(_session_secrets(adapter))
                result["folders"][str(default)] = set()
            except (AgentError, TimeoutError):
                pass
        result["reason"] = "no_completed_torrents"
        return result

    roots = {}
    offline = set()
    for name in service.config.roots:
        if budget.exhausted():
            result["complete"] = False
            break
        try:
            roots[name] = service.files.root(name)
        except (AgentError, OSError):
            offline.add(name)
            result["complete"] = False
    if setup_roots is not None:
        roots.update(setup_roots)
    unverified_roots = offline.copy()
    current_routes = [(prefix, row["source"], Path(row.get("subfolder", "")).parts)
                      for prefix, rows in current_by_prefix.items() for row in rows]
    unverified_prefixes = defaultdict(set)
    unchecked_prefixes = set()
    evidence = {}
    sources = defaultdict(set)
    ambiguous = set()
    saves = defaultdict(set)
    for torrent in torrents[:TORRENT_LIMIT]:
        if budget.exhausted():
            result["complete"] = False
            break
        if (not isinstance(torrent, dict) or not isinstance(torrent.get("hash"), str)
                or not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", torrent["hash"])
                or type(torrent.get("progress")) not in (float, int) or torrent["progress"] != 1
                or settings.get("category") and torrent.get("category") != settings["category"]):
            result["complete"] = False
            continue
        try:
            save = absolute(torrent.get("save_path"))
        except AgentError:
            result["complete"] = False
            continue
        if setup_roots is not None:
            result["folders"].setdefault(str(save), set())
        try:
            entries = adapter.files(torrent["hash"])
            credentials.update(_session_secrets(adapter))
        except TimeoutError:
            result.update(complete=False, reason="time_budget")
            break
        except AgentError:
            if budget.exhausted():
                result["complete"] = False
                break
            raise
        if not isinstance(entries, list):
            raise AgentError("invalid_download_data", "下载器返回的文件列表无效。")
        if len(entries) >= FILE_LIMIT:
            result["complete"] = False
        for file in entries[:FILE_LIMIT]:
            if not isinstance(file, dict) or type(file.get("progress")) not in (int, float) or file["progress"] != 1:
                continue
            if (type(file.get("size")) is not int or file["size"] < 0
                    or not isinstance(file.get("name"), str) or len(file["name"]) > 4096):
                result["complete"] = False
                continue
            try:
                filename = source_relative(file["name"].replace("\\", "/"))
            except AgentError:
                result["complete"] = False
                continue
            qbit_path = save.joinpath(*filename.parts)
            if _private_download_path(str(qbit_path), credentials):
                continue
            hits, unverified = budget.matches(service.files, roots, save, filename, file["size"])
            if setup_roots and hits:
                # A configured source may sit below a candidate mount. Count a physical
                # match once and prefer the already configured root for that file.
                configured_hits = {local for (_, name), local in hits.items() if name not in setup_roots}
                hits = {key: local for key, local in hits.items()
                        if key[1] not in setup_roots or local not in configured_hits}
            sample_unknown = set()
            for prefix, names in unverified.items():
                unverified_prefixes[prefix].update(names)
                sample_unknown.update(names)
            if sample_unknown:
                unverified_roots.update(sample_unknown)
                result["complete"] = False
            if hits is None:
                unchecked_prefixes.update((save, *save.parents))
                result["complete"] = False
                break
            if len(hits) > 1:
                ambiguous.update(hits)
            qualifies = _qualifying_video(qbit_path, file["size"])
            compare = hits and current_routes and result["mode"] == "mappings"
            before = None
            invalid_before = False
            if compare and not budget.exhausted():
                try:
                    before = _mapping_resolution(instance, save, filename, service.config.roots, current_routes)
                except AgentError:
                    invalid_before = True
            for key, local in hits.items():
                if _private_download_path(local, credentials):
                    continue
                remote, name = key
                sources[remote].add(name)
                saves[save].add(key)
                if key not in evidence:
                    evidence[key] = {"files": set(), "example": {"qbittorrent": str(qbit_path), "mediaagent": local},
                                     "videos": set(), "unverified": offline.copy(),
                                     "shadowing": set(), "overrides": False, "invalid_resolution": False}
                evidence[key]["files"].add(qbit_path)
                evidence[key]["unverified"].update(sample_unknown)
                if qualifies:
                    evidence[key]["videos"].add(qbit_path)
                if compare:
                    if invalid_before or budget.exhausted():
                        evidence[key]["invalid_resolution"] = True
                        continue
                    merged = [route for route in current_routes if route[0] != remote]
                    merged.append((remote, name, ()))
                    try:
                        after = _mapping_resolution(instance, save, filename, roots, merged)
                        if before is not None and before != after:
                            evidence[key]["overrides"] = True
                    except AgentError:
                        evidence[key]["invalid_resolution"] = True
                    # A longer configured prefix still wins after adding this suggestion.
                    for prefix, rows in current_by_prefix.items():
                        if prefix != remote and prefix.is_relative_to(remote) and save.is_relative_to(prefix):
                            evidence[key]["shadowing"].update(row["remote"] for row in rows)

    result["unverified_roots"] = sorted(unverified_roots)
    # A proposed longer prefix can also divert another suggestion's sampled files.
    shadowed = set()
    for save, keys in saves.items():
        prefixes = [p for p in (save, *save.parents) if p in sources]
        for key in keys:
            for prefix in prefixes:
                if prefix != key[0] and prefix.is_relative_to(key[0]):
                    shadowed.add(key)
                    shadowed.update((prefix, source) for source in sources[prefix])
    for (remote, name), hit in evidence.items():
        matches = current_by_prefix.get(remote, [])
        hit["unverified"].update(unverified_prefixes[remote])
        conflicts = []
        if len(sources[remote]) > 1:
            conflicts.append("remote_multiple_sources")
        if (remote, name) in ambiguous:
            conflicts.append("file_multiple_locations")
        if (remote, name) in shadowed:
            conflicts.append("overlapping_suggestions")
        if hit["shadowing"]:
            conflicts.append("shadowed_by_current")
        if hit["unverified"]:
            conflicts.append("unverified_roots")
        if hit["invalid_resolution"] or remote in unchecked_prefixes:
            conflicts.append("invalid_resolution")
        status = "overrides_current" if hit["overrides"] else "missing"
        if matches:
            same_route = len(matches) == 1 and matches[0]["source"] == name and not matches[0].get("subfolder")
            status = "matches_current" if same_route else "current_suspect"
        count = len(hit["files"])
        videos = len(hit["videos"])
        result["suggestions"].append({
            "remote": str(remote), "remote_key": remote_key(remote), "source": name, "matched_files": count, "qualifying_files": videos,
            **({"example": hit["example"]} if CALL_AUDIENCE.get() in {"web", "operator"} else {}),
            "confidence": "high" if videos >= 3 else "low", "status": status, "current": matches,
            "conflicts": conflicts, "shadowing": sorted(hit["shadowing"]), "unverified_roots": sorted(hit["unverified"]),
        })
    if setup_roots is not None:
        suggestions = {(row["remote"], row["source"]): row for row in result["suggestions"]}
        for save, keys in saves.items():
            for prefix, source in keys:
                row = suggestions[str(prefix), source]
                if not row["conflicts"] and row["status"] in {"missing", "matches_current"}:
                    result["folders"][str(save)].add(str(roots[source].joinpath(*save.relative_to(prefix).parts)))
    if not evidence and result["reason"] is None:
        result["reason"] = "unverified_roots" if unverified_roots else "no_matches"
    if budget.exhausted():
        result["complete"] = False
    return result


def plex_section_choices(sections, libraries):
    if not isinstance(sections, dict) or set(sections) - {row["name"] for row in libraries}:
        raise AgentError("invalid_arguments", LIBRARY_MESSAGES["sectionChoice"])
    choices = {}
    for name, value in sections.items():
        if value is None:
            choices[name] = None
            continue
        if type(value) not in (int, str) or not re.fullmatch(r"[1-9][0-9]{0,17}", str(value)):
            raise AgentError("invalid_arguments", LIBRARY_MESSAGES["sectionChoice"])
        choices[name] = int(value)
    return choices


def _plex_catalog(adapter):
    reply = adapter.libraries(details=True)
    if (not isinstance(reply, dict) or not isinstance(reply.get("sections"), list)
            or type(reply.get("complete")) is not bool):
        raise AgentError("remote_error", "Plex 返回的分区列表无效。")
    rows = []
    complete = reply["complete"] and len(reply["sections"]) <= 128
    limited = reply.get("reason") == "limit" or len(reply["sections"]) > 128
    for row in reply["sections"][:128]:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                or not re.fullmatch(r"[1-9][0-9]{0,17}", row["id"])
                or not isinstance(row.get("type"), str) or row["type"] not in SECTION_TYPES
                or not isinstance(row.get("title"), str)):
            complete = False
            continue
        locations = []
        reported = row.get("locations")
        if not isinstance(reported, list):
            reported = []
            complete = False
        limited |= len(reported) > 32
        complete &= len(reported) <= 32
        for value in reported[:32]:
            try:
                locations.append(str(absolute(value)))
            except AgentError:
                complete = False
        title = "".join(c for c in row["title"][:160] if c.isprintable())
        rows.append({"id": row["id"], "type": row["type"], "title": title, "locations": locations})
    if reply.get("reason") == "sensitive_location":
        return {"sections": rows, "complete": False, "reason": "sensitive_location"}
    if not complete and limited:
        return {"sections": rows, "complete": False, "reason": "limit"}
    return {"sections": rows, "complete": complete}


def _plex_file_prefix(library, path, size, deadline):
    """Return the remote prefix for the longest matching folder/file suffix."""
    parts = path.parts
    for start in range(1, len(parts) - 1):
        if time.monotonic() >= deadline:
            raise TimeoutError
        suffix = Path(*parts[start:])
        if suffix.anchor or suffix.parts != parts[start:] or ".." in suffix.parts:
            continue
        try:
            local = (library / suffix).resolve(strict=True)
            if not local.is_relative_to(library):
                continue
            info = local.stat()
        except (FileNotFoundError, NotADirectoryError, RuntimeError):
            continue
        except OSError as exc:
            if exc.errno in {errno.ELOOP, errno.ENAMETOOLONG}:
                continue
            raise
        if stat.S_ISREG(info.st_mode) and info.st_size == size:
            return path.parents[len(suffix.parts) - 1]
    return None


PLEX_OMITTED = "path_detection:plex:omitted:"
PLEX_LIBRARY_OMITTED = "path_detection:plex:library_omitted:"
PLEX_RECHECK_LIMIT = 3


def legacy_plex_endpoint_stamp(config):
    return hashlib.sha256(encode(effective_endpoint(config.data, "plex:default")).encode()).hexdigest()


def plex_endpoint_stamp(config):
    try:
        fingerprint = hashlib.sha256(secret(config.data.get("plex", {}), "token").encode()).hexdigest()
    except AgentError:
        fingerprint = None
    connection = [effective_endpoint(config.data, "plex:default"), fingerprint]
    return hashlib.sha256(encode(connection).encode()).hexdigest()


def plex_layout_stamp(config):
    return hashlib.sha256(encode(config.layout["libraries"]).encode()).hexdigest()


def provisional_record(config, suggestion):
    return {**suggestion, "endpoint": plex_endpoint_stamp(config), "library_stamp": plex_layout_stamp(config)}


def _plex_folder_suggestion(library, locations, deadline, libraries):
    names = {absolute(location).name for location in locations}
    candidates = defaultdict(list)
    candidates[library.name].append(library)
    with open_directory(library) as directory, os.scandir(directory) as entries:
        for entry in entries:
            if time.monotonic() >= deadline:
                raise TimeoutError
            if entry.name in names and entry.is_dir(follow_symlinks=False):
                candidates[entry.name].append(library / entry.name)
    for row in libraries:
        folder = library / row["folder"]
        if "/" in row["folder"] and folder.name in names:
            try:
                with open_directory(folder):
                    candidates[folder.name].append(folder)
            except OSError:
                continue
    roots = set()
    for location in locations:
        remote = absolute(location)
        scores = []
        for folder in candidates[remote.name]:
            score = 0
            for left, right in zip(reversed(remote.parts[1:]), reversed(folder.parts[1:])):
                if left != right:
                    break
                score += 1
            depth = len(folder.relative_to(library).parts)
            if score and score >= depth:
                scores.append((score, location if not depth else str(remote.parents[depth - 1])))
        if not scores:
            return None
        longest = max(score for score, _ in scores)
        best = [root for score, root in scores if score == longest]
        if len(best) != 1:
            return None
        roots.add(best[0])
    if len(roots) == 1:
        return {"visible_root": roots.pop(), "library": str(library), "basis": "folder_names"}


def _detect_plex_paths(service, adapter, report, deadline, overrides):
    report.update(_plex_catalog(adapter))
    if not report["complete"]:
        if "reason" in report:
            return report["reason"]
        raise AgentError("remote_error", "Plex 返回的分区列表无效。")
    if not service.config.library:
        return "no_library"
    try:
        library = service.files.root("library").resolve(strict=True)
    except (AgentError, OSError):
        return "storage_unavailable"
    space = service.config.path_space
    if space.has_view("plex"):
        try:
            space.to_service("plex", library)
        except AgentError:
            return "pathspace_incomplete"
        return "pathspace"

    matches = library_sections(service.config, report)
    selected = {}
    reviewed_sections = {}
    for row in service.config.layout["libraries"]:
        kind, name = row["type"], row["name"]
        match = matches.get(name)
        section = overrides.get(name, row.get("plex_section"))
        if name in overrides and section is None:
            continue
        if not section and match and not match["mismatch"]:
            section = match["section"]
        if section:
            selected[kind, section] = None
            reviewed_sections[name] = str(section)
    locations = {}
    for kind, value in selected:
        section_type = PLEX_TYPES[kind]
        section_id = str(value)
        rows = [row for row in report["sections"] if row["id"] == section_id]
        if not rows and not any(row["type"] == section_type for row in report["sections"]):
            continue  # Keep an inaccessible selection in settings, but never query its index.
        if len(rows) != 1 or rows[0]["type"] != section_type:
            return "missing_sections"
        locations[kind, value] = rows[0]["locations"]
    if not locations:
        return "missing_sections"

    examples = {}
    matched = set()
    has_items = False
    has_empty_section = False
    limited = False
    try:
        for kind, section in locations:
            index = adapter.indexed_files(kind, section)
            if index.sensitive:
                return "sensitive_location"
            has_empty_section |= not index.has_items
            has_items |= index.has_items
            limited |= index.limited
            for raw, size in index.files:
                if type(size) is not int or size < 0:
                    continue
                try:
                    path = absolute(raw)
                except AgentError:
                    continue
                if (raw, size) in matched:
                    continue
                try:
                    prefix = _plex_file_prefix(library, path, size, deadline)
                except TimeoutError:
                    raise
                except OSError:
                    return "storage_unavailable"
                if prefix is not None:
                    matched.add((raw, size))
                    examples.setdefault(prefix, raw)

        if time.monotonic() >= deadline:
            raise TimeoutError
    except TimeoutError:
        report["reason"] = "timeout"
    report["matched_files"] = len(matched)
    if len(examples) > 1:
        report["conflicts"] = [{"visible_root": str(root), "example": file} for root, file in examples.items()]
        return "conflict"
    if report.get("reason") == "timeout":
        return "limit"
    if examples:
        root = next(iter(examples))
        report.update(visible_root=str(root), same_path=root == library)
        return "matched"
    if limited:
        return "limit"
    status = "not_indexed" if has_items else "no_items"
    if not has_empty_section:
        return status
    if locations.keys() != selected.keys() or not all(locations.values()):
        report["reason"] = "empty_section"
        return status
    try:
        all_locations = {location for values in locations.values() for location in values}
        suggestion = _plex_folder_suggestion(library, all_locations, deadline, service.config.layout["libraries"])
    except TimeoutError:
        raise
    except OSError:
        return "storage_unavailable"
    if suggestion:
        token = secret(service.config.data["plex"], "token")
        if any(contains_secret(suggestion[key], [token]) for key in ("library", "visible_root")):
            return "sensitive_location"
        report["suggestion"] = suggestion
        report["reviewed_sections"] = reviewed_sections
    report["reason"] = "empty_section"
    return status


class InspectionService:
    """Read-only inspection of storage, media, and metadata."""

    @capability("read")
    def browse_storage(self, path: str | None = None):
        """List visible storage roots or preview the immediate children of one directory."""
        mounts = local_mounts()
        detected = {Path(row["path"]) for row in mount_candidates(self.config, mounts)}
        candidates = detected.union(self.config.roots.values())
        if self.config.library:
            candidates.add(self.config.library)
        blocked = {Path(row["path"]) for row in mounts if row.get("filesystem") in SPECIAL_FILESYSTEMS}
        blocked.update(map(Path, ("/dev", "/proc", "/sys")))
        blocked.update((self.config.state, secret_directory()))
        # A configured folder can start on the host filesystem. It cannot grant access to
        # a mount at or below that folder which candidate detection excluded.
        for row in mounts:
            mount = Path(row["path"])
            if mount not in detected and any(mount.is_relative_to(root) for root in candidates):
                blocked.add(mount)

        def allowed(folder):
            return folder != Path(folder.anchor) and not any(folder.is_relative_to(p) for p in blocked)

        def visible_child(folder, entry):
            return allowed(folder / entry.name) and not entry.is_symlink()

        def may_have_writable_child(root):
            try:
                with open_directory(root) as directory, os.scandir(directory) as entries:
                    for index, entry in enumerate(entries):
                        if index >= ENTRY_LIMIT:
                            return True  # An incomplete scan cannot justify a Compose repair.
                        if (visible_child(root, entry) and entry.is_dir(follow_symlinks=False)
                                and folder_access(root / entry.name)["writable"]):
                            return True
            except OSError:
                pass
            return False

        roots = sorted(p for p in candidates if allowed(p) and ".." not in p.parts)
        if path is None:
            folders = []
            for root in roots[:FOLDER_LIMIT]:
                try:
                    with open_directory(root):
                        folders.append(folder_access(root))
                except OSError:
                    folders.append({"path": str(root), "readable": False, "writable": False})
            truncated = len(roots) > FOLDER_LIMIT
            needs_mount = (not truncated and not any(row["writable"] for row in folders)
                           and not any(may_have_writable_child(Path(row["path"])) for row in folders if row["readable"]))
            writable = [Path(row["path"]) for row in folders if row["writable"]
                        and Path(row["path"]) not in self.config.roots.values()]
            media = [p for p in writable if p.name.casefold() in MEDIA_NAMES and not download_tree(p, self.config.roots.values())]
            recommendation = media[0] if len(media) == 1 else None
            if len(writable) == 1 and not self.config.library:
                parent = writable[0]
                listing = self.browse_storage(str(parent))
                children = [Path(row["path"]) for row in listing["folders"]]
                downloads = any(download_tree(p, self.config.roots.values()) for p in children)
                if downloads or download_tree(parent, self.config.roots.values()):
                    media = [Path(row["path"]) for row in listing["folders"] if row["writable"]
                             and Path(row["path"]).name.casefold() in MEDIA_NAMES
                             and not download_tree(Path(row["path"]), self.config.roots.values())]
                    recommendation = media[0] if len(media) == 1 else None
                elif not listing["truncated"]:
                    recommendation = parent
            return {"path": None, "folders": folders, "truncated": truncated, "needs_writable_mount": needs_mount,
                    "recommended_library": str(recommendation) if recommendation and not truncated else None}

        folder = Path(path)
        if (not folder.is_absolute() or ".." in folder.parts or not allowed(folder)
                or not any(folder.is_relative_to(root) for root in roots)):
            raise AgentError("invalid_path", "请选择挂载目录内的文件夹。")
        folders, examples = [], []
        count, truncated = 0, False
        try:
            with open_directory(folder) as directory, os.scandir(directory) as entries:
                for index, entry in enumerate(entries):
                    if index >= ENTRY_LIMIT:
                        truncated = True
                        break
                    child = folder / entry.name
                    if not visible_child(folder, entry):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if len(folders) < FOLDER_LIMIT:
                            folders.append(folder_access(child))
                        else:
                            truncated = True
                    elif child.suffix.lower() in VIDEO and entry.is_file(follow_symlinks=False):
                        count += 1
                        if len(examples) < PREVIEW_LIMIT:
                            examples.append(entry.name)
        except (OSError, ValueError):
            raise AgentError("storage_unavailable", "无法打开此文件夹，请检查挂载和读取权限。") from None
        return {**folder_access(folder), "folders": sorted(folders, key=lambda row: row["path"]),
                "video_count": count, "examples": sorted(examples), "truncated": truncated}

    @capability("read")
    def inspect_library_folders(self, path: str, links_only: bool = False, language: str | None = None):
        listing = self.browse_storage(path)
        root = Path(path)
        blocked = {Path(row["path"]) for row in local_mounts()} | {self.config.state, secret_directory()}
        rows = []
        deadline = time.monotonic() + TIME_LIMIT
        for item in [] if links_only else listing["folders"]:
            if time.monotonic() >= deadline:
                listing["truncated"] = True
                break
            child = Path(item["path"])
            if child.name.startswith(".") or not item["readable"] or download_tree(child, self.config.roots.values()):
                continue
            try:
                row = classify_library(child, blocked, deadline)
                if not row["contains_download"]:
                    rows.append(row)
            except (FileNotFoundError, PermissionError, NotADirectoryError):
                continue
        counts = {row["folder"]: row["counts"] for row in rows}
        partial = [row["folder"] for row in rows if row["truncated"]]
        if not links_only and root == self.config.library:
            for library in self.config.layout["libraries"]:
                folder = library["folder"]
                if "/" not in folder or time.monotonic() >= deadline:
                    continue
                child = root / folder
                try:
                    self.browse_storage(str(child))
                    result = classify_library(child, blocked, deadline)
                    counts[folder] = result["counts"]
                    if result["truncated"]:
                        partial.append(folder)
                except (AgentError, OSError):
                    continue
        checks = {}
        for name, source in self.config.roots.items():
            check = {"hardlink": "unverified", "symlink_in_consumer": "unverified"}
            try:
                source = self.files.root(name)
            except AgentError:
                pass
            else:
                check = self.config.path_space.link_feasibility(source / "sample.mkv", root / "sample.mkv")
            checks[name] = {"source": str(source), **check}
        occupied = {Path(item["path"]).name.casefold() for item in listing["folders"]}
        return {"path": path, "folders": rows, "counts": counts, "truncated": listing["truncated"], "link_checks": checks,
                "partial_counts": partial, "suggestions": [] if links_only else guide_libraries(self.config, root, rows, occupied, language or self.config.language)}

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

    def provisional_plex_path(self, config=None):
        config = config or self.config
        mark = self.store.recall(PLEX_PROVISIONAL)
        plex = config.data.get("plex", {})
        if (mark and config.library and mark["library"] == str(config.library.resolve())
                and mark["visible_root"] == plex.get("visible_root")):
            endpoint = plex_endpoint_stamp(config)
            if mark["endpoint"] != endpoint:
                # URL-only receipts predate credential binding. Recheck before adopting any result.
                if mark["endpoint"] != legacy_plex_endpoint_stamp(config):
                    return
                mark.update(endpoint=endpoint, attempts=0)
                mark.pop("detected", None)
                mark.pop("note", None)
            stamp = plex_layout_stamp(config)
            if "library_stamp" not in mark:
                # Bind an older receipt to the current rows only if its recorded choices still agree.
                others = {row["folder"]: row.get("plex_section") for row in config.layout["libraries"]
                          if row["name"] != config.layout["defaults"][row["type"]]}
                if mark.pop("named_folders", {}) != others:
                    return
                if "sections" in mark:
                    if mark.pop("sections") != default_sections(config.layout):
                        return
                else:
                    mark.pop("detected", None)
                mark["library_stamp"] = stamp
            if mark["library_stamp"] == stamp:
                return mark

    def confirm_plex_path(self):
        mark = self.provisional_plex_path()
        if not mark or "detected" in mark or "note" in mark:
            return
        try:
            report = self.detect_plex_paths()
        except (AgentError, OSError):
            report = {}
        if report.get("status") != "matched":
            attempts = mark.get("attempts", 0) + 1
            mark["attempts"] = attempts
            if attempts >= PLEX_RECHECK_LIMIT:
                mark["note"] = LIBRARY_MESSAGES["acceptedPlexUnchecked"].format(attempts=attempts)
            self.store.remember(PLEX_PROVISIONAL, mark)
            return
        root = report["visible_root"]
        if root == mark["visible_root"]:
            self.store.remember_many([], forget=[PLEX_PROVISIONAL])
        else:
            self.store.remember(PLEX_PROVISIONAL, {**mark, "detected": root})

    def recheck_library_sections(self, parsed, target):
        rows = target.get("library", {}).get("libraries")
        if not isinstance(rows, list):
            return
        previous = {row["name"]: row for row in parsed.layout["libraries"]}
        current_names = {row["name"] for row in rows if isinstance(row, dict) and isinstance(row.get("name"), str)}
        removed = [row for name, row in previous.items() if name not in current_names]
        root_changed = parsed.base.get("library", {}).get("path") != target["library"].get("path")
        changed = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not row.get("plex_section"):
                continue
            old = previous.get(row["name"])
            predecessors = [old] if old else [r for r in removed if r.get("plex_section") == row["plex_section"]]
            if any(root_changed or r["folder"] != row.get("folder") for r in predecessors):
                changed.append(row)
        if not changed:
            return
        candidate = parsed.candidate(target)
        matches = {}
        if parsed.data.get("plex"):
            try:
                catalog = self._plex_sections(self.integrations.media_server(parsed.data["plex"], parsed.path_space))
                matches = library_sections(candidate, catalog)
            except (AgentError, OSError):
                pass  # A carried selection needs current evidence for the new folder.
        cleared = {row["name"] for row in changed if matches.get(row["name"], {}).get("section") != row["plex_section"]}
        target["library"]["libraries"] = [{k: v for k, v in row.items() if k != "plex_section"}
                                          if row["name"] in cleared else row for row in rows]

    def plex_adapter(self):
        settings = self.config.data.get("plex")
        if not settings:
            raise AgentError("not_found", "请先添加 Plex 服务。")
        return self.integrations.media_server(settings, self.config.path_space)

    @capability('read')
    def list_plex_sections(self):
        """Read section IDs, names, types and locations without scanning any files."""
        catalog = self._plex_sections(self.plex_adapter())
        endpoint = plex_endpoint_stamp(self.config)
        layout = self.config.layout
        records = {}
        for scope, stamp, _ in self.store.recall_all(PLEX_OMITTED):
            key = scope.removeprefix(PLEX_OMITTED)
            # recall_all returns newest first when a type and a name map to the same library.
            records.setdefault(layout["defaults"].get(key, key), stamp)
        records.update({scope.removeprefix(PLEX_LIBRARY_OMITTED): stamp
                        for scope, stamp, _ in self.store.recall_all(PLEX_LIBRARY_OMITTED)})
        # Older releases remembered the choice to skip a section for this server URL.
        valid_stamps = (endpoint, legacy_plex_endpoint_stamp(self.config))
        omitted = [row["name"] for row in layout["libraries"] if records.get(row["name"]) in valid_stamps]
        matches = library_sections(self.config, catalog)
        candidates = {}
        # Receipts expire when the server, its folders or the configured library layout changes.
        stamp = hashlib.sha256(encode([endpoint, self.config.storage_version, layout, catalog["sections"],
                                       self.config.data.get("plex", {}).get("visible_root")]).encode()).hexdigest()
        for row in layout["libraries"]:
            name = row["name"]
            sections = [s for s in catalog["sections"] if s["type"] == PLEX_TYPES[row["type"]]]
            selected = next((s for s in sections if s["id"] == str(row.get("plex_section"))), None)
            if selected:
                matches[name] = {"section": int(selected["id"]), "title": selected["title"],
                                 "manual": True, "mismatch": False,
                                 "verification_pending": not selected["locations"] or not catalog["complete"]}
            elif catalog["complete"]:
                match = matches.get(name)
                if match and match["mismatch"] and match["section"] != row.get("plex_section"):
                    del matches[name]
                if name not in matches and sections:
                    proof = self.store.recall(PLEX_INDEX_MATCH + name)
                    if proof and proof["stamp"] == stamp:
                        matches[name] = proof["match"]
                    else:
                        candidates[name] = [s["id"] for s in sections]
        return {**catalog, "libraries": matches, "omitted": omitted, "candidates": candidates,
                "stamp": stamp, "revision": self.config.fingerprint[2]}

    def preview_plex_sections(self, url, token):
        require_confirmation()
        if not isinstance(url, str) or not isinstance(token, str) or not 0 < len(token.encode()) <= 8192:
            raise AgentError("invalid_arguments", "请填写 Plex 地址和令牌。")
        adapter = self.integrations.media_server({"url": url}, self.config.path_space, token=token)
        return self._plex_sections(adapter)

    @staticmethod
    def _plex_sections(adapter):
        token = REQUEST_DEADLINE.set(time.monotonic() + TIME_LIMIT)
        try:
            return _plex_catalog(adapter)
        except TimeoutError:
            raise AgentError("remote_unavailable", "读取 Plex 分区超时。") from None
        finally:
            REQUEST_DEADLINE.reset(token)

    @capability('read', audiences=('mcp', 'chat'))
    def detect_plex_paths(self, sections: dict | None = None):
        """Check indexed Plex files or suggest a provisional root from empty section folders."""
        settings = self.config.data.get("plex")
        if not settings:
            raise AgentError("not_found", "请先连接 Plex。")
        choices = plex_section_choices(sections, self.config.layout["libraries"]) if sections is not None else {}
        adapter = self.integrations.media_server(settings, self.config.path_space)
        report = {"sections": [], "complete": True, "visible_root": None, "same_path": False,
                  "current": settings.get("visible_root"), "matched_files": 0, "endpoint": plex_endpoint_stamp(self.config),
                  "revision": self.config.fingerprint[2]}
        deadline = time.monotonic() + TIME_LIMIT
        token = REQUEST_DEADLINE.set(deadline)
        try:
            status = _detect_plex_paths(self, adapter, report, deadline, choices)
        except TimeoutError:
            report["reason"] = "timeout"
            status = "limit"
        finally:
            REQUEST_DEADLINE.reset(token)
        report["libraries"] = library_sections(self.config, report, report.get("visible_root"))
        report["status"] = status
        report["complete"] = report.get("reason") != "timeout" and status not in {
            "limit", "storage_unavailable", "sensitive_location"}
        return report

    @capability('read', audiences=('mcp', 'chat'))
    def detect_qbit_mappings(self, instance: str, setup: bool = False):
        """Compare completed torrent files with configured source roots to suggest path mappings."""
        budget = MappingProbeBudget()
        token = REQUEST_DEADLINE.set(budget.deadline)
        try:
            if not setup:
                return _detect_mappings(self, instance, budget)
            if CALL_AUDIENCE.get() not in {"web", "operator"}:
                raise AgentError("permission_denied", "Administrator access required")
            configured = set(self.config.roots.values())
            mounts = {row["path"]: Path(row["path"]) for row in self.browse_storage()["folders"]
                      if row["readable"] and Path(row["path"]) not in configured | {self.config.library}}
            credentials = set()
            report = _detect_mappings(self, instance, budget, mounts, credentials)
            folders = []
            for remote, matches in report.get("folders", {}).items():
                if _private_download_path(remote, credentials):
                    folders.append({"hidden": True, "reason": "contains_secret"})
                    continue
                local = next(iter(matches)) if len(matches) == 1 else None
                # A user can pair an empty folder before the first download finishes.
                # Distinguish an existing configuration from a sampled file match.
                paired = None
                try:
                    name, relative = self.config.path_space.download_ref("qbit." + instance, remote, "sample.mkv",
                                                                         self.config.roots, report["current_mappings"])
                    paired = str((self.files.root(name) / relative).parent)
                except (AgentError, OSError):
                    pass
                visible = local or paired
                if visible:
                    try:
                        self.browse_storage(visible)
                    except AgentError:
                        visible = None
                if visible and _private_download_path(visible, credentials):
                    folders.append({"hidden": True, "reason": "contains_secret"})
                    continue
                folders.append({"remote": remote, "local": visible, "adopted": bool(visible and paired == visible),
                                "matched": bool(visible and local == visible)})
            return {"revision": report["revision"], "folders": folders, "reason": report["reason"],
                    "pathspace": report["mode"] == "pathspace"}
        finally:
            REQUEST_DEADLINE.reset(token)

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
            raise AgentError("invalid_arguments", SETTINGS_CATALOG["taskMessages"]["invalidTmdbSeason"])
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
