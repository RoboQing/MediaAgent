"""Match media server libraries and indexed files to local folders."""

import errno
import hashlib
import os
import stat
import time
from collections import defaultdict
from pathlib import Path

from ..i18n import msg
from ..capabilities import capability
from ..config import AgentError
from ..config.catalog import LIBRARY_MESSAGES
from ..config.file_service import PLEX_PROVISIONAL, require_confirmation
from ..config.libraries import PLEX_TYPES, default_sections
from ..config.proposals import effective_endpoint, plex_connection_stamp
from ..domain import valid_section_id
from ..integrations.http import REQUEST_DEADLINE, contains_secret, secret
from ..integrations.media_servers import SECTION_TYPES
from ..paths.directories import open_directory
from ..paths.topology import absolute, remote_key
from ..store.store import Store, encode
from .explanations import PAGE_MESSAGES
from .inspection import TIME_LIMIT


PLEX_INDEX_MATCH = "plex:indexed-library:v3:"


def section_roots(section, folder, *, exclude=()):
    """Plex roots implied by full named-library folder suffixes in this section."""
    roots = set()
    for value in section["locations"]:
        path = absolute(value)
        if path in exclude:
            continue
        suffix = type(path)(folder)
        if len(path.parts) > len(suffix.parts):
            root = path.parents[len(suffix.parts) - 1]
            if root / suffix == path:
                roots.add(str(root))
    return roots


def plex_projection(config, folder):
    """Only trust a deployed Plex path that resolves back to the local storage coordinate."""
    space = config.path_space
    try:
        remote = space.library_path("plex", config.library, folder, config.data["plex"].get("visible_root"))
        if space.has_view("plex"):
            local = space.locate("mediaagent", config.library / folder)
            if len(local) != 1 or space.locate("plex", remote) != local:
                return None
        return remote
    except AgentError:
        return None


def plex_mapped(config):
    return config.path_space.has_view("plex") or bool(config.data["plex"].get("visible_root"))


def accepts_plex_root(config, folder, root, owners):
    """Indexed evidence cannot override a mapping or another library's full path."""
    remote = absolute(root) / folder
    if plex_mapped(config):
        return remote == plex_projection(config, folder)
    return owners.get(remote, folder) == folder


def library_sections(service, catalog, endpoint, overrides=None):
    config = service.config
    if endpoint != plex_endpoint_stamp(config):
        raise AgentError("configuration_changed", LIBRARY_MESSAGES["sectionChanged"])
    rows = config.layout["libraries"]
    sections = {s["id"]: s for s in catalog["sections"]}
    locations = {key: {absolute(path) for path in s["locations"]} for key, s in sections.items()}
    stamp = hashlib.sha256(encode([endpoint, config.storage_version, config.layout, catalog["sections"],
                                   config.data["plex"].get("visible_root")]).encode()).hexdigest()
    selected, proofs = service.plex_library_records(endpoint)
    selected.update({row["name"]: row["plex_section"] for row in rows if "plex_section" in row})
    selected.update(overrides or {})
    omitted = [row["name"] for row in rows if selected.get(row["name"], False) is None]
    saved = {name: key for name, key in selected.items() if key}
    choices, matches, suggested = {}, {}, {}
    folders = {row["name"]: plex_projection(config, row["folder"]) for row in rows} if config.library else {}
    owners = {folders[row["name"]]: row["folder"] for row in rows if folders.get(row["name"])}
    hints = []
    for row in rows:
        name, kind = row["name"], PLEX_TYPES[row["type"]]
        choices[name] = [key for key, s in sections.items() if s["type"] == kind]
        if name in selected:
            key = selected[name]
            if key in choices[name]:
                matches[name] = {"section": key, "title": sections[key]["title"], "manual": True,
                                 "mismatch": False, "verification_pending": not locations[key] or not catalog["complete"]}
            continue
        remote = folders.get(name)
        if not catalog["complete"] or remote is None:
            continue
        proof = proofs.get(name)
        if proof and proof["stamp"] == stamp:
            match = proof["match"]
            key = str(match["section"])
            root = match["visible_root"]
            if key in choices[name] and (not root or accepts_plex_root(config, row["folder"], root, owners)):
                if root:
                    owners[absolute(root) / row["folder"]] = row["folder"]
                matches[name] = {**match, "section": key}
                continue
        exact = [key for key, paths in locations.items() if remote in paths]
        if len(exact) == 1 and exact[0] in choices[name]:
            key = suggested[name] = exact[0]
            matches[name] = {"section": key, "title": sections[key]["title"], "manual": False, "mismatch": False}
        elif not exact and not plex_mapped(config):
            hints.append(row)
    # Reserve full paths (including skipped libraries) before offering folder hints.
    for row in hints:
        name = row["name"]
        keys = [key for key in choices[name] if section_roots(sections[key], row["folder"], exclude=owners)]
        if len(keys) == 1:
            suggested[name] = keys[0]
    candidates = {name: ids for name, ids in choices.items()
                  if catalog["complete"] and ids and name not in matches and name not in omitted}
    return {"libraries": matches, "omitted": omitted, "candidates": candidates, "choices": choices,
            "saved": saved, "suggested": suggested, "endpoint": endpoint, "stamp": stamp,
            "revision": config.fingerprint[2]}, owners


def plex_section_choices(sections, libraries):
    if not isinstance(sections, dict) or set(sections) - {row["name"] for row in libraries}:
        raise AgentError("invalid_arguments", LIBRARY_MESSAGES["sectionChoice"])
    choices = {}
    for name, value in sections.items():
        if value is None:
            choices[name] = None
            continue
        if not valid_section_id(str(value)):
            raise AgentError("invalid_arguments", LIBRARY_MESSAGES["sectionChoice"])
        choices[name] = str(value)
    return choices


def _plex_catalog(adapter, *, full=False):
    reply = adapter.libraries(details=True)
    if (not isinstance(reply, dict) or not isinstance(reply.get("sections"), list)
            or type(reply.get("complete")) is not bool):
        raise AgentError("remote_error", msg("invalid_sections"))
    # Different rows can describe locations of the same section. Conflicting
    # types make the ID unusable even for an explicit choice.
    by_id = {}
    conflicts = set()
    truncated = not full and len(reply["sections"]) > 128
    complete = reply["complete"] and not truncated
    limited = reply.get("reason") == "limit" or truncated
    for row in reply["sections"] if full else reply["sections"][:128]:
        if (not isinstance(row, dict) or not valid_section_id(row.get("id"))
                or not isinstance(row.get("type"), str) or row["type"] not in SECTION_TYPES
                or not isinstance(row.get("title"), str)):
            complete = False
            continue
        key = row["id"]
        title = "".join(c for c in row["title"][:160] if c.isprintable())
        section = by_id.setdefault(key, {"id": key, "type": row["type"], "title": title, "locations": {}})
        if section["type"] != row["type"]:
            conflicts.add(key)
            complete = False
            continue
        locations = section["locations"]
        reported = row.get("locations")
        if not isinstance(reported, list):
            reported = []
            complete = False
        limited |= len(reported) > 32
        complete &= len(reported) <= 32
        for value in reported[:32]:
            try:
                path = absolute(value)
                locations.setdefault(remote_key(path), str(path))
            except AgentError:
                complete = False
        limited |= len(locations) > 32
        complete &= len(locations) <= 32
    rows = [{**row, "locations": list(row["locations"].values())[:32]}
            for key, row in by_id.items() if key not in conflicts]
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
    if config.data.get("plex", {}).get("type", "plex") != "plex":
        return None
    return hashlib.sha256(encode(effective_endpoint(config.data, "plex:default")).encode()).hexdigest()


def plex_endpoint_stamp(config):
    return plex_connection_stamp(config.data)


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
    resolution, _ = library_sections(service, report, report["endpoint"], overrides)
    report["libraries"] = resolution["libraries"]
    if not report["complete"]:
        if "reason" in report:
            return report["reason"]
        raise AgentError("remote_error", msg("invalid_sections"))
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

    reviewed_sections = resolution["saved"] | {name: match["section"] for name, match in report["libraries"].items()}
    sections = {row["id"]: row for row in report["sections"]}
    # Keep inaccessible types configured, but never substitute another section.
    unavailable = resolution["saved"].keys() - report["libraries"].keys()
    if any(resolution["choices"][name] or reviewed_sections[name] in sections for name in unavailable):
        return "missing_sections"
    locations = {(row["type"], key): sections[key]["locations"] for row in service.config.layout["libraries"]
                 if (key := report["libraries"].get(row["name"], {}).get("section"))}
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
    if unavailable or not all(locations.values()):
        report["reason"] = "empty_section"
        return status
    try:
        all_locations = {location for values in locations.values() for location in values}
        included = [row for row in service.config.layout["libraries"] if row["name"] in reviewed_sections]
        suggestion = _plex_folder_suggestion(library, all_locations, deadline, included)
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


class PlexPathService:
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
            if mark["library_stamp"] != stamp:
                # Older receipts hashed the original TOML rows, including integer IDs.
                rows = config.data.get("library", {}).get("libraries")
                if not rows or mark["library_stamp"] != hashlib.sha256(encode(rows).encode()).hexdigest():
                    return
                mark["library_stamp"] = stamp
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
            predecessors = [old] if old else removed
            if any(r.get("plex_section") == str(row["plex_section"]) and (root_changed or r["folder"] != row.get("folder"))
                   for r in predecessors):
                changed.append(row)
        if not changed:
            return
        candidate = parsed.candidate(target)
        sections = {}
        if parsed.data.get("plex"):
            try:
                catalog = self._plex_sections(self.integrations.media_server(parsed.data["plex"], parsed.path_space))
                if catalog["complete"]:
                    sections = {(s["type"], s["id"]): s["locations"] for s in catalog["sections"]}
            except (AgentError, OSError):
                pass  # A carried selection needs current evidence for the new folder.
        cleared = set()
        for row in changed:
            paths = sections.get((PLEX_TYPES[row["type"]], str(row["plex_section"])), [])
            remote = plex_projection(candidate, row["folder"]) if paths else None
            if not remote or not any(remote.is_relative_to(absolute(path)) for path in paths):
                cleared.add(row["name"])
        target["library"]["libraries"] = [{k: v for k, v in row.items() if k != "plex_section"}
                                          if row["name"] in cleared else row for row in rows]

    def plex_adapter(self):
        settings = self.config.data.get("plex")
        if not settings:
            raise AgentError("not_found", msg("add_plex"))
        return self.integrations.media_server(settings, self.config.path_space)

    def plex_library_records(self, endpoint):
        layout = self.config.layout

        def recall(prefix):
            if self.store is None:
                return Store.recall_existing(self.config.state, prefix, prefix=True)
            return self.store.recall_all(prefix)

        records = {}
        for scope, stamp, _ in recall(PLEX_OMITTED):
            key = scope.removeprefix(PLEX_OMITTED)
            # recall_all returns newest first when a type and a name map to the same library.
            records.setdefault(layout["defaults"].get(key, key), stamp)
        records.update({scope.removeprefix(PLEX_LIBRARY_OMITTED): stamp
                        for scope, stamp, _ in recall(PLEX_LIBRARY_OMITTED)})
        # Older releases remembered the choice to skip a section for this server URL.
        valid_stamps = (endpoint, legacy_plex_endpoint_stamp(self.config))
        omitted = {name: None for name, stamp in records.items() if stamp and stamp in valid_stamps}
        proofs = {scope.removeprefix(PLEX_INDEX_MATCH): proof for scope, proof, _ in recall(PLEX_INDEX_MATCH)}
        return omitted, proofs

    @capability('read')
    def list_plex_sections(self):
        """Read section IDs, names, types and locations without scanning any files."""
        return self.plex_catalog()[0]

    def plex_catalog(self, *, full=False):
        endpoint = plex_endpoint_stamp(self.config)
        catalog = self._plex_sections(self.plex_adapter(), full=full)
        resolution, owners = library_sections(self, catalog, endpoint)
        return {**catalog, **resolution}, owners

    def preview_plex_sections(self, url, token, type="plex"):
        require_confirmation()
        if (type not in ("plex", "jellyfin", "emby") or not isinstance(url, str)
                or not isinstance(token, str) or not 0 < len(token.encode()) <= 8192):
            raise AgentError("invalid_arguments", msg("plex_credentials"))
        adapter = self.integrations.media_server({"url": url, "type": type}, self.config.path_space, token=token)
        return self._plex_sections(adapter)

    @staticmethod
    def _plex_sections(adapter, *, full=False):
        token = REQUEST_DEADLINE.set(time.monotonic() + TIME_LIMIT)
        try:
            return _plex_catalog(adapter, full=full)
        except TimeoutError:
            raise AgentError("remote_unavailable", msg("plex_timeout")) from None
        finally:
            REQUEST_DEADLINE.reset(token)

    @capability('read', audiences=('mcp', 'chat'))
    def detect_plex_paths(self, sections: dict | None = None, endpoint: str | None = None):
        """Check indexed videos or suggest a provisional root from empty library folders."""
        settings = self.config.data.get("plex")
        if not settings:
            raise AgentError("not_found", msg("connect_plex"))
        current = plex_endpoint_stamp(self.config)
        if endpoint is not None and endpoint != current:
            raise AgentError("configuration_changed", PAGE_MESSAGES["plex_connection"])
        choices = plex_section_choices(sections, self.config.layout["libraries"]) if sections is not None else {}
        adapter = self.integrations.media_server(settings, self.config.path_space)
        report = {"sections": [], "complete": True, "visible_root": None, "same_path": False,
                  "current": settings.get("visible_root"), "matched_files": 0, "endpoint": current,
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
        report.setdefault("libraries", {})
        report["status"] = status
        report["complete"] = report.get("reason") != "timeout" and status not in {
            "limit", "storage_unavailable", "sensitive_location"}
        return report
