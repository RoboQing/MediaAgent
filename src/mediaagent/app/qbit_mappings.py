"""Inspect download locations and suggest qBittorrent path mappings."""

import re
import time
from collections import defaultdict
from pathlib import Path, PureWindowsPath

from ..i18n import msg
from ..capabilities import capability
from ..config import AgentError
from ..config.catalog import SETTINGS_CATALOG, display
from ..config.file_service import CALL_AUDIENCE
from ..config.proposals import CREDENTIALS, subject_hash
from ..config.settings import mapping_warnings
from ..domain import MEDIA, VIDEO
from ..integrations.downloaders.qbittorrent import LOGIN_STOP, ready, selected_media
from ..integrations.http import REQUEST_DEADLINE, contains_secret, secret
from ..paths.pathspace import mapped_download_ref
from ..paths.topology import absolute, remote_key
from ..paths.validation import source_relative
from .downloads import torrent_summary
from .inspection import PROBE_ERRORS, TIME_LIMIT, subject_id
from .secrets import CHAT_CREDENTIALS


TORRENT_LIMIT = 50
FILE_LIMIT = 30
PROBE_LIMIT = 12000
MIN_VIDEO_BYTES = 1024 * 1024
SAMPLE_NAME = re.compile(r"(?:^|[^a-z0-9])samples?(?:$|[^a-z0-9])", re.IGNORECASE)


def _qualifying_video(filename, size):
    return (size >= MIN_VIDEO_BYTES and filename.suffix.lower() in VIDEO
            and not SAMPLE_NAME.search(filename.as_posix()))


class MappingProbe:
    def __init__(self, deadline=None, stop=None):
        self.stop = stop
        self.deadline = time.monotonic() + TIME_LIMIT
        if deadline is not None:
            self.deadline = min(self.deadline, deadline)
        self.attempts = 0
        self.credentials = CHAT_CREDENTIALS.get(set())

    def connect(self, service, instance):
        self.adapter = service.qbit(instance)
        settings = service.config.data["qbittorrent"][instance]
        self.credentials.update(secret(settings, field) for field in (*CREDENTIALS["qbittorrent"], "api_key", "key")
                                if settings.get(field + "_file") or settings.get(field + "_env"))
        self.collect_session()
        return self.adapter

    def collect_session(self):
        values = self.adapter.session_secrets() if hasattr(self.adapter, "session_secrets") else ()
        if isinstance(values, (tuple, list)):
            self.credentials.update(v for v in values if isinstance(v, str))

    def read(self, method, *args, **kwargs):
        try:
            return method(*args, **kwargs)
        finally:
            # A response can replace the SID even when the read fails.
            self.collect_session()

    def private_path(self, path):
        return contains_secret(path, self.credentials, reject_unresolved=False)

    def exhausted(self):
        return (self.stop is not None and self.stop.is_set() or
                self.attempts >= PROBE_LIMIT or time.monotonic() >= self.deadline)

    def matches(self, files, roots, save, filename, size, setup_roots):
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
        if setup_roots and hits:
            # A configured source may sit below a candidate mount. Count a physical
            # match once and prefer the already configured root for that file.
            configured_hits = {local for (_, name), local in hits.items() if name not in setup_roots}
            hits = {key: local for key, local in hits.items()
                    if key[1] not in setup_roots or local not in configured_hits}
        return hits, unverified


def _mapping_resolution(instance, save, filename, roots, mappings):
    try:
        return mapped_download_ref(f"qbit.{instance}", save, filename.parts, roots, mappings)
    except AgentError as exc:
        if exc.code == "unmapped_download":
            return None
        raise


DOWNLOADING = {"downloading", "forcedDL", "queuedDL", "stalledDL", "metaDL", "forcedMetaDL"}
FINISHED = {"uploading", "forcedUP", "queuedUP", "stalledUP", "pausedUP", "stoppedUP"}


def _inventory_state(torrent):
    state, progress = torrent.get("state"), torrent.get("progress")
    left = torrent.get("amount_left", 0)
    added = torrent.get("added_on", 0)
    if (not isinstance(state, str) or type(progress) not in (float, int) or not 0 <= progress <= 1
            or type(left) is not int or left < 0 or type(added) is not int or added < 0):
        return "unknown"
    if state in DOWNLOADING and progress < 1:
        return "active"
    if state in FINISHED and ready(torrent):
        return "finished"
    if state in {"pausedDL", "stoppedDL"} and progress < 1:
        return "unused"
    return "unknown"


def _sample_file(entry, *, selected_only=False):
    name = entry.get("name")
    if not isinstance(name, str) or len(name) > 4096:
        raise ValueError
    filename = source_relative(name.replace("\\", "/"))
    if selected_only:
        if not name.isprintable() or PureWindowsPath(name).anchor:
            raise ValueError
        if filename.suffix.lower() not in MEDIA or not entry["priority"]:
            return None
    size = entry.get("size")
    if type(size) is not int or size < 0:
        raise ValueError
    return filename, size


def _media_impact(service, instance, save, entries, finished, budget, unreadable, pending_videos=None):
    if not isinstance(entries, list) or not entries:
        return "unknown", False
    complete = len(entries) <= FILE_LIMIT
    files = {}
    seen = set()
    for position, entry in enumerate(entries[:FILE_LIMIT]):
        if budget.exhausted():
            complete = False
            break
        try:
            # A second row can contradict selection even if it is itself unselected.
            index = entry.get("index", position) if isinstance(entry, dict) else None
            if type(index) is not int or index < 0:
                complete = False
                continue
            if index in seen:
                files.pop(index, None)
                complete = False
                continue
            seen.add(index)
            selected = selected_media(entry)
            sample = _sample_file(entry, selected_only=True)
            if not sample:
                continue
            # An active, selected video need not have reached 100% or have its final name on disk.
            if finished and not selected:
                complete = False
                continue
            files[index] = sample
        except PROBE_ERRORS:
            complete = False

    # No side of a conflicting index can establish a missing file.
    access = set()
    video = any(filename.suffix.lower() in VIDEO for filename, _ in files.values())
    for filename, size in files.values():
        if budget.exhausted():
            complete = False
            break
        budget.attempts += 1
        try:
            result = service._download_access(instance, save, filename, size, finished, unreadable,
                                              pending_videos=pending_videos)
            if result is not None:
                access.add(result)
        except PROBE_ERRORS:
            complete = False
    complete &= not budget.exhausted()
    if not video or not access:
        return "unused" if complete else "unknown", complete
    for problem in ("unmapped", "unreadable"):
        if problem in access:
            return problem, complete
    return "readable" if complete else "unknown", complete


def _download_impact(observations):
    """Keep positive evidence through gaps, but conflicting translations cannot prove impact."""
    states = {state for state, _ in observations} - {"unknown", "unused"}
    if len(states) > 1:
        return "unknown", False
    return next(iter(states), "unused"), all(complete for _, complete in observations)


def _location_impact(service, instance, budget, adapter=None):
    settings = service.config.data["qbittorrent"][instance]
    setup = adapter is not None
    if adapter is None:
        if budget.exhausted():
            raise TimeoutError
        token = LOGIN_STOP.set(budget.stop)
        try:
            adapter = budget.connect(service, instance)
        finally:
            LOGIN_STOP.reset(token)

    if budget.exhausted():
        raise TimeoutError
    torrents = budget.read(adapter.torrents, filter="all", sort="added_on", reverse="true", limit=TORRENT_LIMIT + 1)
    if not isinstance(torrents, list):
        raise ValueError
    inventory_complete = len(torrents) <= TORRENT_LIMIT
    locations = {}

    def location(raw):
        save = absolute(raw)
        if not raw.isprintable() or "\\" in raw and not isinstance(save, PureWindowsPath):
            raise ValueError
        # Group Windows aliases for counting, but translate each torrent's own spelling.
        key = remote_key(save)
        previous, downloads = locations.setdefault(key, (save, defaultdict(list)))
        if str(save) < str(previous):
            locations[key] = save, downloads
        return save, downloads

    # Setup checks the default with its completed-file sample, even with active downloads.
    if not torrents and not setup and not budget.exhausted() and hasattr(adapter, "default_save_path"):
        default = budget.read(adapter.default_save_path)
        if default is not None:
            location(default)
    inventory_complete &= not budget.exhausted()
    inventory = defaultdict(list)
    finished = []
    for torrent in torrents[:TORRENT_LIMIT]:
        if budget.exhausted():
            inventory_complete = False
            break
        item = torrent_summary(torrent)
        if not item or not isinstance(torrent.get("category", ""), str):
            inventory_complete = False
            continue
        if settings.get("category") and torrent.get("category") != settings["category"]:
            if "category" not in torrent:
                inventory_complete = False
            continue
        try:
            save, downloads = location(torrent.get("save_path"))
        except PROBE_ERRORS:
            inventory_complete = False
            continue
        state = _inventory_state(torrent)
        if state == "finished":
            finished.append(item["hash"])
        inventory[item["hash"]].append((torrent, save, downloads, state))

    unreadable = defaultdict(set)
    jobs, videos = service.store.pending_download_work(instance, finished)
    for digest, records in inventory.items():
        # One file request per hash, with separate probes for distinct local translations.
        probes = {}
        for torrent, save, downloads, state in records:
            if state == "unused":
                continue
            if state == "unknown" or budget.exhausted():
                downloads[digest].append(("unknown", False))
                continue
            by_path = False
            if state == "finished":
                pending = service._awaiting_organization(jobs.get(digest, ()), torrent, settings.get("category"))
                if pending is None:
                    downloads[digest].append(("unknown", False))
                if not pending:
                    try:
                        if not service._may_contain_pending_video(instance, save, videos):
                            continue
                    except PROBE_ERRORS:
                        downloads[digest].append(("unknown", False))
                        continue
                    by_path = True
            probes[str(save), state == "finished", by_path] = downloads[digest], unreadable[save]
        if not probes:
            continue
        try:
            if budget.exhausted():
                raise TimeoutError
            entries = budget.read(adapter.files, digest)
        except PROBE_ERRORS:
            entries = None
        for (path, completed, by_path), (observations, sources) in probes.items():
            observations.append(_media_impact(
                service, instance, path, entries, completed, budget, sources, videos if by_path else None))

    # Setup checks these paths after sampling. Health findings can outlive the credentials.
    rows = []
    for key, (save, downloads) in sorted(locations.items()):
        results = [_download_impact(values) for values in downloads.values()]
        states = [value for value, _ in results]
        problems = [value for value in states if value in {"unmapped", "unreadable"}]
        state = ("unmapped" if "unmapped" in problems else "unreadable" if problems else
                 "readable" if "readable" in states else "unused")
        remote = str(save)
        if not setup and budget.private_path(remote):
            remote = None
        rows.append({"remote": remote, "location_id": subject_id(instance, key),
                     "state": state, "affected": len(problems),
                     "complete": all(verified for _, verified in results)})
        if len(unreadable[save]) == 1:
            rows[-1]["download_source"], = unreadable[save]
    # A gap in the torrent inventory affects every location. A file-list failure is local.
    for row in rows:
        row["complete"] &= inventory_complete
        if not row["complete"] and not row["affected"]:
            row["state"] = "unknown"
    complete = inventory_complete and all(row["complete"] for row in rows)
    return {"complete": complete, "locations": rows}


def _completed_samples(adapter, category, torrents, budget, result):
    """Read completed samples lazily so file requests and local checks share one budget."""
    for torrent in torrents[:TORRENT_LIMIT]:
        if budget.exhausted():
            result["complete"] = False
            break
        if (not torrent_summary(torrent) or type(torrent.get("progress")) not in (float, int)
                or torrent["progress"] != 1 or category and torrent.get("category") != category):
            result["complete"] = False
            continue
        try:
            save = absolute(torrent.get("save_path"))
        except AgentError:
            result["complete"] = False
            continue
        if "folders" in result:
            result["folders"].setdefault(str(save), set())
        try:
            entries = budget.read(adapter.files, torrent["hash"])
        except TimeoutError:
            result.update(complete=False, reason="time_budget")
            break
        except AgentError:
            if budget.exhausted():
                result["complete"] = False
                break
            raise
        if not isinstance(entries, list):
            raise AgentError("invalid_download_data", msg("invalid_download_files"))
        if len(entries) >= FILE_LIMIT:
            result["complete"] = False
        for file in entries[:FILE_LIMIT]:
            if not isinstance(file, dict) or type(file.get("progress")) not in (int, float) or file["progress"] != 1:
                continue
            try:
                filename, size = _sample_file(file)
            except PROBE_ERRORS:
                result["complete"] = False
                continue
            qbit_path = save.joinpath(*filename.parts)
            if not budget.private_path(str(qbit_path)):
                yield save, filename, size, qbit_path


def _mapping_evidence(service, instance, budget, samples, setup_roots, current_by_prefix, result):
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
    saves = defaultdict(set)
    for save, filename, size, qbit_path in samples:
        hits, unverified = budget.matches(service.files, roots, save, filename, size, setup_roots)
        sample_unknown = set().union(*unverified.values())
        for prefix, names in unverified.items():
            unverified_prefixes[prefix].update(names)
        if sample_unknown:
            unverified_roots.update(sample_unknown)
            result["complete"] = False
        if hits is None:
            unchecked_prefixes.update((save, *save.parents))
            result["complete"] = False
            break
        if not hits:
            continue
        qualifies = _qualifying_video(qbit_path, size)
        compare = current_routes and result["mode"] == "mappings"
        before = None
        invalid_before = False
        if compare and not budget.exhausted():
            try:
                before = _mapping_resolution(instance, save, filename, service.config.roots, current_routes)
            except AgentError:
                invalid_before = True
        for key, local in hits.items():
            remote, name = key
            # Windows aliases may match distinct, case-sensitive local subfolders.
            saves[str(save)].add(key)
            if key not in evidence:
                evidence[key] = {"files": set(), "example": {"qbittorrent": str(qbit_path), "mediaagent": local},
                                 "videos": set(), "unverified": offline.copy(), "ambiguous": False,
                                 "shadowing": set(), "overrides": False, "invalid_resolution": False}
            hit = evidence[key]
            hit["ambiguous"] |= len(hits) > 1
            hit["files"].add(qbit_path)
            hit["unverified"].update(sample_unknown)
            if qualifies:
                hit["videos"].add(qbit_path)
            if not compare:
                continue
            if invalid_before or budget.exhausted():
                hit["invalid_resolution"] = True
                continue
            merged = [route for route in current_routes if route[0] != remote]
            merged.append((remote, name, ()))
            try:
                after = _mapping_resolution(instance, save, filename, roots, merged)
                if before is not None and before != after:
                    hit["overrides"] = True
            except AgentError:
                hit["invalid_resolution"] = True
            # A longer configured prefix still wins after adding this suggestion.
            for prefix, rows in current_by_prefix.items():
                if prefix != remote and prefix.is_relative_to(remote) and save.is_relative_to(prefix):
                    hit["shadowing"].update(row["remote"] for row in rows)

    result["unverified_roots"] = sorted(unverified_roots)
    for (remote, _), hit in evidence.items():
        hit["unverified"].update(unverified_prefixes[remote])
        hit["invalid_resolution"] |= remote in unchecked_prefixes
    return roots, saves, evidence


def _mapping_suggestions(current_by_prefix, saves, evidence):
    sources = defaultdict(set)
    for remote, name in evidence:
        sources[remote].add(name)
    # A proposed longer prefix can also divert another suggestion's sampled files.
    shadowed = set()
    for path, keys in saves.items():
        save = absolute(path)
        prefixes = [p for p in (save, *save.parents) if p in sources]
        for key in keys:
            for prefix in prefixes:
                if prefix != key[0] and prefix.is_relative_to(key[0]):
                    shadowed.add(key)
                    shadowed.update((prefix, source) for source in sources[prefix])
    for (remote, name), hit in evidence.items():
        matches = current_by_prefix.get(remote, [])
        conflicts = []
        if len(sources[remote]) > 1:
            conflicts.append("remote_multiple_sources")
        if hit["ambiguous"]:
            conflicts.append("file_multiple_locations")
        if (remote, name) in shadowed:
            conflicts.append("overlapping_suggestions")
        if hit["shadowing"]:
            conflicts.append("shadowed_by_current")
        if hit["unverified"]:
            conflicts.append("unverified_roots")
        if hit["invalid_resolution"]:
            conflicts.append("invalid_resolution")
        status = "overrides_current" if hit["overrides"] else "missing"
        if matches:
            same_route = len(matches) == 1 and matches[0]["source"] == name and not matches[0].get("subfolder")
            status = "matches_current" if same_route else "current_suspect"
        count = len(hit["files"])
        videos = len(hit["videos"])
        yield {
            "remote": str(remote), "remote_key": remote_key(remote), "source": name, "matched_files": count, "qualifying_files": videos,
            **({"example": hit["example"]} if CALL_AUDIENCE.get() in {"web", "operator"} else {}),
            "confidence": "high" if videos >= 3 else "low", "status": status, "current": matches,
            "conflicts": conflicts, "shadowing": sorted(hit["shadowing"]), "unverified_roots": sorted(hit["unverified"]),
        }


def _detect_mappings(service, instance, budget, setup_roots=None, adapter=None):
    settings = service.config.data.get("qbittorrent", {}).get(instance)
    if settings is None:
        raise AgentError("not_found", msg("unknown_qbit"))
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
        if adapter is None:
            adapter = budget.connect(service, instance)
        if budget.exhausted():
            return {**result, "complete": False, "reason": "time_budget"}
        torrents = budget.read(adapter.torrents, filter="completed", sort="completion_on", reverse="true", limit=TORRENT_LIMIT)
    except TimeoutError:
        return {**result, "complete": False, "reason": "time_budget"}
    except AgentError:
        if budget.exhausted():
            return {**result, "complete": False, "reason": "time_budget"}
        raise
    if not isinstance(torrents, list):
        raise AgentError("invalid_download_data", msg("invalid_torrents"))
    result["complete"] = len(torrents) < TORRENT_LIMIT and not budget.exhausted()
    if setup_roots is not None:
        result["folders"] = {}
    if not torrents:
        if setup_roots is not None and not budget.exhausted() and hasattr(adapter, "default_save_path"):
            default = budget.read(adapter.default_save_path)
            if default is not None:
                result["folders"][str(absolute(default))] = set()
        result["reason"] = "no_completed_torrents"
        return result

    samples = _completed_samples(adapter, settings.get("category"), torrents, budget, result)
    roots, saves, evidence = _mapping_evidence(service, instance, budget, samples, setup_roots, current_by_prefix, result)
    result["suggestions"] = list(_mapping_suggestions(current_by_prefix, saves, evidence))
    if setup_roots is not None:
        suggestions = {(row["remote_key"], row["source"]): row for row in result["suggestions"]}
        for path, keys in saves.items():
            save = absolute(path)
            for prefix, source in keys:
                row = suggestions.get((remote_key(prefix), source))
                if row and not row["conflicts"] and row["status"] in {"missing", "matches_current"}:
                    result["folders"][path].add(str(roots[source].joinpath(*save.relative_to(prefix).parts)))
    if not evidence and result["reason"] is None:
        result["reason"] = "unverified_roots" if result["unverified_roots"] else "no_matches"
    if budget.exhausted():
        result["complete"] = False
    return result


class QbitMappingService:
    def qbit_location_impact(self, instance, *, deadline=None, stop=None):
        """Bound current inventory separately from the historical mapping suggestion sample."""
        budget = MappingProbe(deadline, stop)
        token = REQUEST_DEADLINE.set(budget.deadline)
        try:
            return _location_impact(self, instance, budget)
        except PROBE_ERRORS:
            return {"complete": False, "locations": []}
        finally:
            REQUEST_DEADLINE.reset(token)

    @capability('read', audiences=('mcp', 'chat'))
    def detect_qbit_mappings(self, instance: str, setup: bool = False):
        """Compare completed torrent files with configured source roots to suggest path mappings."""
        budget = MappingProbe()
        token = REQUEST_DEADLINE.set(budget.deadline)
        try:
            if not setup:
                return _detect_mappings(self, instance, budget)
            if CALL_AUDIENCE.get() not in {"web", "operator"}:
                raise AgentError("permission_denied", msg("app_admin_required"), details={"reason": "administrator"})
            if instance not in self.config.data.get("qbittorrent", {}):
                raise AgentError("not_found", msg("unknown_qbit"))
            impact = {"complete": False, "locations": []}
            try:
                adapter = budget.connect(self, instance)
            except PROBE_ERRORS:
                report = {"reason": "unavailable"}
            else:
                # Spend the shared budget on current work before searching for historical matches.
                try:
                    impact = _location_impact(self, instance, budget, adapter)
                except PROBE_ERRORS as error:
                    impact["reason"] = "time_budget" if isinstance(error, TimeoutError) or budget.exhausted() else "unavailable"
                try:
                    if budget.exhausted():
                        raise TimeoutError
                    configured = set(self.config.roots.values()) | {self.config.library}
                    mounts = {row["path"]: Path(row["path"]) for row in self.browse_storage()["folders"]
                              if row["readable"] and Path(row["path"]) not in configured}
                    report = _detect_mappings(self, instance, budget, mounts, adapter)
                    if budget.exhausted():
                        report.update(complete=False, reason="time_budget")
                except PROBE_ERRORS as error:
                    timed_out = isinstance(error, TimeoutError) or budget.exhausted()
                    report = {"reason": "time_budget" if timed_out else "unavailable"}

            # Preserve the adoption records. Match current work by path identity, including
            # active locations which have never appeared in a completed-file sample.
            paths = {}
            samples = defaultdict(set)
            for remote, matches in report.get("folders", {}).items():
                key = remote_key(absolute(remote))
                if key not in paths or matches and not samples[key]:
                    paths[key] = remote
                samples[key].update(matches)
            current = {remote_key(absolute(row["remote"])): row for row in impact["locations"]}
            for key, row in current.items():
                paths.setdefault(key, row["remote"])
            mappings = self.config.data["qbittorrent"][instance].get("mappings", [])
            managed = self.config.path_space.has_view("qbit." + instance)
            locked = ("qbittorrent", instance, "mappings") in self.settings_file.locked_paths()
            messages = SETTINGS_CATALOG["healthMessages"]["locations"]
            folders, assessments = [], {}
            for key, remote in paths.items():
                matches = samples[key]
                if budget.private_path(remote):
                    impact["complete"] = False
                    folders.append({"hidden": True, "reason": "contains_secret"})
                    continue
                local = next(iter(matches)) if len(matches) == 1 else None
                # A user can pair an empty folder before the first download finishes.
                # Distinguish an existing configuration from a sampled file match.
                paired = None
                try:
                    name, relative = self.config.path_space.download_folder(
                        "qbit." + instance, remote, self.config.roots, mappings)
                    paired = str(self.files.root(name) / relative)
                except (AgentError, OSError):
                    pass
                visible = local or paired
                if visible:
                    try:
                        self.browse_storage(visible)
                    except AgentError:
                        visible = None
                location_id = subject_id(instance, key)
                folders.append({"remote": remote, "local": visible,
                                "adopted": bool(visible and paired == visible),
                                "matched": bool(visible and local == visible)})
                row = current.get(key) or {"state": "unused" if impact["complete"] else "unknown", "affected": 0}
                state, count = row["state"], row["affected"]
                advice = "managed_" + state if count and (managed or locked) else state
                if locked and not managed and advice == "managed_unmapped":
                    save = absolute(remote)
                    if mapping_warnings([m for m in mappings if save.is_relative_to(absolute(m["remote"]))]):
                        advice = "managed_duplicate"
                # Display spelling can follow the matched sample. Drafts belong to the normalized location.
                assessments[remote] = {
                    "location_id": location_id, "state": state, "affected": count,
                    "message": messages[advice].format(affected=count)}
            sampled = report.get("complete", False)
            reason = impact.get("reason") or report["reason"]
            if not sampled and reason in {None, "no_matches", "no_completed_torrents"}:
                reason = "incomplete_sample"
            return {"revision": self.config.fingerprint[2], "folders": folders, "reason": reason,
                    "pathspace": managed, "assessments": assessments,
                    "inventory_complete": impact["complete"], "sample_complete": sampled,
                    "complete": impact["complete"] and sampled}
        finally:
            REQUEST_DEADLINE.reset(token)

    @capability('read', audiences=('mcp', 'chat'))
    def inspect_qbit_paths(self, instance: str, torrent_hash: str):
        if not isinstance(torrent_hash, str) or not re.fullmatch(r"[a-fA-F0-9]{40,64}", torrent_hash):
            raise AgentError("invalid_arguments", msg("app_torrent_hash"))
        adapter = self.qbit(instance)
        torrent = adapter.torrent(torrent_hash.lower())
        if not torrent:
            raise AgentError("not_found", msg("app_missing_torrent"))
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
