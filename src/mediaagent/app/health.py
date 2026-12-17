"""Read-only storage checks and the current unresolved health snapshot."""

import logging
import os
import shlex
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from ..capabilities import capability
from ..config.catalog import display, setting_page
from ..config.document import require_current
from ..config.file_service import file_error
from ..config.libraries import TYPES
from ..config.settings import mapping_warnings
from ..errors import AgentError
from ..jobs.job_steps import job_failure_code
from ..paths import topology
from ..store.store import AUDIT_INTERFACE
from .explanations import HEALTH_MESSAGES, explain_health
from .inspection import PROBE_ERRORS, TIME_LIMIT, link_checks, subject_id


HEALTH = "health:current"
SEQUENCE = "health:sequence"
SCHEDULE = "health:schedule"
INTERVAL = 300
LEASE = 3 * TIME_LIMIT
STORAGE_ERRORS = {"storage_unavailable", "file_unavailable", "io_error", "storage_changed"}
DOWNLOAD_ERRORS = STORAGE_ERRORS | {"unmapped_download", "qbittorrent_file_missing"}
MAX_FINDINGS = 256
OBSERVATION_FIELDS = ("code", "subject", "source", "library", "instance", "remote", "download_source",
                      "affected", "evidence")
ADVICE = {
    "source_inside_library": "separate_download_directory",
    "hardlink_cross_mount": "shared_writable_mount",
    "plex_unreachable_source": "expose_downloads_to_plex_in_same_layout",
}


def check_stop(stop):
    if stop is not None and stop.is_set():
        raise InterruptedError


def health_revision(config):
    # The file fingerprint alone does not identify the process's effective PathSpace.
    return [config.fingerprint[2], config.storage_version]


def local_subject(config, name, folder):
    # The configured directories remain identifiable while their mounts are offline.
    return subject_id(name, [str(config.roots[name]), str(config.library), folder])


def local_repair(config, code, name):
    field, advice = "library.link_mode", ADVICE[code]
    if code == "source_inside_library":
        if name in config.data.get("pathspace", {}).get("roots", {}):
            field = display(("pathspace", "roots", name, "path"))
            advice = "separate_pathspace_root"
        else:
            field = display(("sources", name))
    return {"advice": advice, "settings": {"page": setting_page(field), "field": field}}


def upgrade_subjects(record, config):
    """Older snapshots identified local findings by source name and target folder."""
    if not record or not isinstance(record["revision"], str):
        return record
    aliases = {subject_id(name, folder): local_subject(config, name, folder)
               for name, targets in library_targets(config) for folder, _, _ in targets}
    return {**record, "findings": [
        dict(row, subject=aliases.get(row["subject"], row["subject"])) if "source" in row else row
        for row in record["findings"]]}


def finding_key(row):
    return row["code"], row["subject"]


def scope_key(row):
    return "source:" + row["source"] if "source" in row else "qbit:" + row["instance"]


def observation(row, previous, checked):
    # Settings and repair advice belong to the current configuration, never the observation.
    complete = row.get("complete", True)
    return {**{key: row[key] for key in OBSERVATION_FIELDS if key in row},
            "first_seen": previous.get("first_seen", checked), "last_seen": checked,
            "last_checked": checked, "last_success": checked if complete else previous.get("last_success"),
            "complete": complete}


def link_targets(config, source):
    """Include named libraries and reachable legacy destinations, once per folder."""
    folders = {None: None}
    folders.update((row["folder"], row["name"]) for row in config.layout["libraries"])
    # Planning uses the first rule matching source, media type and optional TMDB ID.
    covered = set()
    for rule in config.destinations:
        if "library" in rule or rule.get("source", source) != source:
            continue
        for kind in (rule["type"],) if "type" in rule else TYPES:
            selector = kind, rule.get("tmdb_id")
            if (kind, None) in covered or selector in covered:
                continue
            covered.add(selector)
            label = rule.get("name", "").strip()
            folders.setdefault(rule["path"], label if label.isprintable() and label else rule["path"])
    return folders


def library_targets(config):
    """Check containment against every active folder, but only link along applicable routes."""
    routes = {name: link_targets(config, name) for name in sorted(config.roots)}
    folders = {folder: label for route in routes.values() for folder, label in route.items()}
    for name, route in routes.items():
        yield name, [(folder, route.get(folder, label), folder in route) for folder, label in folders.items()]


def active_scopes(config):
    """Enumerate configured subjects even when a probe cannot reach the library."""
    active = {"qbit:" + name: None for name in config.data.get("qbittorrent", {})}
    if not config.library:
        return active
    codes = [code for code, (status, _) in pair_checks(config, None, [], None, None)
             if status != "inapplicable"]
    for name, targets in library_targets(config):
        active["source:" + name] = {(code, local_subject(config, name, folder))
                                    for folder, _, links in targets for code in codes
                                    if links or code == "source_inside_library"}
    return active


def finding_order(row):
    return row["code"], scope_key(row), row.get("library") or "", row["subject"]


def reconcile(previous, revision, active, outcomes, sequence, checked):
    """Merge by source or instance. Even a clear scope needs a watermark against late replies."""
    previous = previous or {}
    changed = previous.get("revision") != revision
    scopes = {key: dict(value, complete=False, inconclusive=[]) if changed else value.copy()
              for key, value in previous.get("scopes", {}).items() if key in active}
    accepted = {key: rows for key, rows in outcomes.items()
                if sequence > scopes.get(key, {}).get("sequence", 0)}
    if not accepted and not changed:
        return previous

    old = {finding_key(row): row for row in previous.get("findings", [])}
    findings, inherited, conclusive = {}, set(), {}
    for scope, rows in accepted.items():
        if rows is None:  # Skipped before probing, unlike a failed attempt.
            scopes[scope] = {**scopes.get(scope, {}), "complete": False}
            continue
        complete = bool(rows) and all(r.get("complete", True) for r in rows)
        scopes[scope] = {"sequence": sequence, "last_checked": checked, "complete": complete}
        for row in rows:
            key = finding_key(row)
            conclusive[key] = row["status"] != "inconclusive"
            if not conclusive[key] and row.get("complete", True):
                scopes[scope].setdefault("inconclusive", []).append(row)
            if conclusive[key] and "source" in row and row["library"] is None:
                inherited.add((scope, row["code"]))
            if row["status"] == "finding":
                findings[key] = observation(row, old.get(key, {}), checked)

    for key, row in old.items():
        scope = scope_key(row)
        if key in findings or scope not in active or (active[scope] is not None and key not in active[scope]):
            continue
        if accepted.get(scope) is None:
            findings[key] = dict(row, complete=False) if changed or scope in accepted else row
        elif not scopes[scope]["complete"]:
            # Local checks omit named targets that inherit the primary result.
            # An incomplete downloader inventory cannot retire absent locations.
            if not conclusive.get(key, (scope, row["code"]) in inherited):
                findings[key] = dict(row, last_checked=checked, complete=False)

    # Prefer existing unresolved subjects when successive partial inventories introduce new paths.
    if len(findings) > MAX_FINDINGS:
        for key in sorted(findings, key=lambda k: (k not in old, k))[MAX_FINDINGS:]:
            scopes[scope_key(findings.pop(key))]["complete"] = False
    complete = bool(active) and scopes.keys() == active.keys() and all(s["complete"] for s in scopes.values())
    last_success = previous.get("last_success")
    if complete:
        last_success = min(s["last_checked"] for s in scopes.values())
    if any(rows is not None for rows in accepted.values()):
        # A concurrent check of another scope may have finished later and published first.
        checked = max(s["last_checked"] for s in scopes.values() if "last_checked" in s)
    else:
        checked = previous.get("last_checked")
    return {"revision": revision, "scopes": scopes, "findings": sorted(findings.values(), key=finding_order),
            "complete": complete, "last_checked": checked, "last_success": last_success}


def snapshot(record):
    if not record:
        return {"last_checked": None, "last_success": None, "complete": False, "findings": [], "inconclusive": []}
    report = {key: record[key] for key in ("last_checked", "last_success", "complete", "findings")}
    report["inconclusive"] = sorted((row for scope in record["scopes"].values()
                                     for row in scope.get("inconclusive", ())), key=finding_order)
    return report


@dataclass(frozen=True)
class Directory:
    path: Path
    locations: list | None
    mount: dict | None


def unverified_storage(source, library):
    # A failed lookup returns None. A successful lookup can have zero or several matches.
    failed = source.locations is None or library.locations is None
    return ("failed" if failed else "inconclusive"), "unverified_storage"


def containment(source, library):
    if source.path.is_relative_to(library.path):
        return "finding", "local_path"
    if source.locations == library.locations == []:
        return "clear", "separate_local_paths"
    if len(source.locations or ()) != 1 or len(library.locations or ()) != 1:
        return unverified_storage(source, library)
    origin, path = source.locations[0]
    target, parent = library.locations[0]
    if origin == target and path.is_relative_to(parent):
        return "finding", "storage_coordinate"
    return "clear", "separate_storage_paths"


def hardlink(source, library, mounts):
    if not source.mount or not library.mount:
        return "inconclusive", "unverified_mount"
    if source.mount == library.mount:
        return "clear", "same_mount_requires_write_check"
    # Use the same directory check as hardlink_storage_error, independent of st_dev.
    if topology.different_mounts(source.path, library.path, mounts):
        return "finding", "different_mounts"
    return "inconclusive", "unverified_mount"


def plex_symlink(space, source, library):
    if len(source.locations or ()) != 1 or len(library.locations or ()) != 1:
        return unverified_storage(source, library)
    try:
        views = link_checks(space, source.path, library.path, ("plex",))["symlink_in_consumer"]
        projection = views.get("plex") if isinstance(views, dict) else None
    except (AgentError, OSError, ValueError):
        return "failed", "unverified_projection"
    if projection == "same_layout":
        return "clear", projection
    if projection == "unreachable_source":
        return "finding", projection
    return "inconclusive", "unverified_projection"


def pair_checks(config, space, mounts, source, target, *, links=True):
    unknown = ("failed", "unverified_directory") if config.library else ("inapplicable", "no_library")
    available = source is not None and target is not None
    yield "source_inside_library", containment(source, target) if available else unknown
    if not links:
        return
    if config.link_mode == "hardlink":
        yield "hardlink_cross_mount", hardlink(source, target, mounts) if available else unknown
        yield "plex_unreachable_source", ("inapplicable", "hardlink")
    else:
        yield "hardlink_cross_mount", ("inapplicable", "symlink")
        plex = config.data.get("plex", {})
        if plex.get("url") or plex.get("url_env"):
            yield "plex_unreachable_source", plex_symlink(space, source, target) if available else unknown
        else:
            yield "plex_unreachable_source", ("inapplicable", "no_plex")


class HealthService:
    def health_signals(self, code, *, job=None, source=None, instance=None):
        """Use only configured scopes. A task error is a reason to inspect, never a finding."""
        scopes = set()
        if not isinstance(code, str):
            return scopes
        if job:
            task = job.task
            instance = (task.download or task.added or {}).get("instance")
            if not instance and task.request:
                instance = task.request.instance
        if code in DOWNLOAD_ERRORS and instance in self.config.data.get("qbittorrent", {}):
            scopes.add("qbit:" + instance)
        if code in STORAGE_ERRORS or code in {"hardlink_cross_mount", "plex_pending", "verification_failed"}:
            roots = {ref.root for ref in job.task.files} if job else {source}
            if job and not roots and not instance:
                roots = set(self.config.roots)
            scopes.update("source:" + name for name in roots if name in self.config.roots)
        return scopes

    def queue_health(self, signals, *, startup=False, config=None):
        """Record scopes only. Approval and recovery must never wait for a probe."""
        if not signals and not startup:
            return

        def enqueue(state):
            state = state or {}
            # Persist the startup request even if a targeted check owns the scanner.
            if startup and (state.get("last_full") == self._initial_health or state.get("revision") != revision):
                state = {**state, "due": 0}
            return {**state, "pending": sorted(set(state.get("pending", ())).union(signals))}

        try:
            config = config or self._health_config()[0]
            if config is None:
                return
            revision = health_revision(config) if startup else None
            self.store.merge_memory(SCHEDULE, enqueue)
        except Exception:
            logging.getLogger(__name__).warning("Health signal deferred")

    def job_health_signals(self, job, exc):
        if (getattr(exc, "details", None) or {}).get("recognition_failed"):
            return set()
        return self.health_signals(job_failure_code(exc), job=job)

    def _health_config(self, *, loaded=False):
        if self.store is None or loaded and self.settings_file.error:
            return None, self.settings_file.error
        try:
            return self.settings_file.inspection_config(loaded=loaded), None
        except AgentError as exc:
            if exc.code == "configuration_changed":
                return None, {"restart_required": True}
            return None, file_error(self.config.filename, exc)

    def check_health_due(self, signals=(), *, periodic=True, clock=None, stop=None, force=False, startup=False, config=None):
        """Queue before competing for ownership, so even a losing caller records its failures."""
        clock = clock or time.time
        try:
            config = config or self._health_config()[0]
            if config is None:
                return
            self.queue_health(signals, startup=startup, config=config)
            # A separate, process-owned lock outlives a blocked mount lookup or a clock jump.
            # It releases on process exit and never locks the job or scheduling database.
            with self.store.lock("health", timeout=0):
                result = self._health_pass(config, clock, stop, periodic=periodic, force=force)
                if result is not None and not periodic:
                    # Manual ticks have no resident monitor. Drain arrivals during the
                    # follow-up too, without letting a continuous stream hold the lock forever.
                    until = time.monotonic() + TIME_LIMIT
                    while time.monotonic() < until:
                        if self._health_pass(config, clock, stop, periodic=False) is None:
                            break
                return result
        except InterruptedError:
            return
        except AgentError as exc:
            if exc.code != "busy":
                logging.getLogger(__name__).warning("Health check deferred")
        except Exception:
            # A failed maintenance check must not change job results or expose provider data.
            logging.getLogger(__name__).warning("Health check deferred")

    def _health_pass(self, config, clock, stop, *, periodic, force=False):
        token = uuid.uuid4().hex

        def due(state):
            return force or periodic and (state.get("full") or clock() >= state.get("due", 0))

        def claim(previous):
            state = previous or {}
            pending = set(state.get("pending", ()))
            if state.get("until", 0) > clock():
                return previous
            pending.update(state.get("running", ()))  # Recover an expired owner's work.
            if not pending and not due(state):
                return previous
            return {**state, "owner": token, "until": clock() + LEASE,
                    "running": sorted(pending), "pending": [], "full": due(state)}

        def guard():
            check_stop(stop)
            if clock() + TIME_LIMIT >= claimed["until"]:
                renewed = self.store.merge_memory(SCHEDULE, lambda s: {**s, "until": clock() + LEASE}
                                                  if s.get("owner") == token else s)
                if renewed.get("owner") != token:
                    raise InterruptedError
                claimed["until"] = renewed["until"]

        def release(state):
            if state.get("owner") != token:
                return state
            pending = set(state["pending"])
            if not success:
                pending.update(state["running"])
            else:
                pending.update(skipped.intersection(state["running"]))
            result = {key: state[key] for key in ("due", "last_full", "revision") if key in state}
            if state["full"] and success and not skipped:
                result.update(due=clock() + INTERVAL, last_full=token, revision=health_revision(self.settings_file.config))
            return {**result, "pending": sorted(pending)}

        state = self.store.recall(SCHEDULE) or {}
        if state.get("until", 0) > clock() or not (due(state) or state.get("pending") or state.get("running")):
            return
        claimed = self.store.merge_memory(SCHEDULE, claim)
        if not claimed or claimed.get("owner") != token:
            return
        success = False
        skipped = set()
        try:
            selection = {}
            if force:
                selection["deadline"] = time.monotonic() + TIME_LIMIT
                selection["deadline_skips"] = skipped
            if not claimed["full"]:
                selection = {group: [s.removeprefix(prefix) for s in claimed["running"] if s.startswith(prefix)]
                             for group, prefix in (("sources", "source:"), ("instances", "qbit:"))}
            guard()
            result = self.refresh_health(config=config, **selection, guard=guard, stop=stop)
            success = result is not None
            return result
        finally:
            self.store.merge_memory(SCHEDULE, release)

    def health_snapshot(self):
        """Project the last snapshot onto validated settings without probing providers."""
        return self._current_health()[0]

    def _current_health(self, refresh=False):
        config, error = self._health_config()
        deferred = config is None or refresh and self.check_health_due(force=True, config=config) is None
        # Only a running service has a previously validated store when the file is invalid.
        record = self.store.recall(HEALTH) if self.store else None
        if record and config:
            revision = health_revision(config)
            if record["revision"] != revision:
                record = reconcile(upgrade_subjects(record, config), revision, active_scopes(config), {}, None, None)
        report = snapshot(record)
        if deferred:
            report["complete"] = False
            for row in report["findings"]:
                row["complete"] = False
        return report, config, error

    @capability("read")
    def health_report(self, refresh: bool = False):
        """Read unresolved findings. An explicit recheck shares the resident scheduler's claim."""
        report, config, error = self._current_health(refresh)
        cutoff = time.time() - INTERVAL
        if report["last_success"] is None or report["last_success"] <= cutoff:
            report["complete"] = False
        for row in report["findings"]:
            if row["last_checked"] <= cutoff:
                row["complete"] = False
            if "instance" in row:
                row.update(self._download_repair(config, row))
            else:
                row.update(local_repair(config or self.config, row["code"], row["source"]))
        cli = "mediaagent"
        if AUDIT_INTERFACE.get() == "cli":
            cli = shlex.join([cli, "--config", str(self.config.filename)])
        space = (config or self.config).path_space
        report["findings"] = [explain_health(row, cli, space) for row in report["findings"]]
        if not report["complete"]:
            status = "incomplete" if report["last_checked"] is not None or refresh or error else "unchecked"
        else:
            status = "issues" if report["findings"] else "clean"
        summary = HEALTH_MESSAGES["summary"][status]
        if error and error.get("restart_required"):
            summary = HEALTH_MESSAGES["restartRequired"]
        elif error:
            location, message = error["location"], error["message"].removesuffix("。")
            if not message.startswith(location):
                message = f"{location} · {message}"
            summary = HEALTH_MESSAGES["invalidConfig"].format(message=message, cli=cli)
        return {**report, "status": status, "summary": summary, "recheck": cli + " health"}

    def refresh_health(self, *, sources=None, instances=None, guard=None, deadline=None, stop=None,
                       deadline_skips=None, config=None):
        """Check all configured scopes by default. An empty selection skips that group."""
        config = config or self._health_config()[0]
        if config is None:
            return
        active = active_scopes(config)
        # Reserve order before probing, independently of wall clock changes and process restarts.
        sequence = self.store.merge_memory(SEQUENCE, lambda n: (n or 0) + 1) if active else None
        binding = self.call_config.bound.set(config)
        try:
            local = set(config.roots) if config.library else set()
            downloaders = set(config.data.get("qbittorrent", {}))
            selected = local if sources is None else local.intersection(sources)
            outcomes = {"source:" + name: [] for name in selected}
            if selected:
                try:
                    for row in self.local_health_checks(selected, stop=stop):
                        outcomes[scope_key(row)].append(row)
                except PROBE_ERRORS:
                    check_stop(stop)  # Otherwise the empty scope records a failed attempt.
            queue = sorted(downloaders if instances is None else downloaders.intersection(instances))
            if deadline is not None:
                # Prioritize skipped instances across invocations, even after a CLI process exits.
                scopes = (self.store.recall(HEALTH) or {}).get("scopes", {})
                queue.sort(key=lambda name: scopes.get("qbit:" + name, {}).get("sequence", 0))
            for name in queue:
                if guard:
                    guard()
                settings = config.data["qbittorrent"][name]
                now = time.monotonic() if deadline is not None else None
                configured = settings.get("url") or settings.get("url_env")
                if not configured or (deadline is not None and now >= deadline):
                    if configured and deadline_skips is not None:
                        deadline_skips.add("qbit:" + name)
                    outcomes["qbit:" + name] = None
                    continue
                # Inventories vary in cost. Each can use the remaining shared time, and
                # a skipped peer retains its older sequence for the next invocation.
                try:
                    rows = self.qbit_health_checks([name], deadline=deadline, stop=stop)
                except PROBE_ERRORS:
                    rows = []
                outcomes["qbit:" + name] = rows
        finally:
            self.call_config.bound.reset(binding)

        check_stop(stop)
        checked = time.time()
        revision = health_revision(config)

        def publish(previous):
            return reconcile(upgrade_subjects(previous, config), revision, active, outcomes, sequence, checked)

        if guard:
            guard()
        with self.store.lock("setup"):
            require_current(config.filename, config.fingerprint)
            return snapshot(self.store.merge_memory(HEALTH, publish))

    def _download_repair(self, config, row):
        source = row.get("download_source")
        instance = row["instance"]
        service = "qbit." + instance
        field = ("qbittorrent", instance, "mappings")
        if config is None:
            advice = "recheck_mapping"
        elif config.path_space.has_view(service):
            roots = config.data["pathspace"]["roots"]
            storages = {roots[name]["storage"] for name in ([source] if source in roots else config.roots)}
            field = ("path_evidence", "mounts")
            if len(storages) == 1:
                storage, = storages
                prefix = ("pathspace", "storages", storage)
                views = config.data["pathspace"]["storages"][storage].get("views", {})
                field = (*prefix, "views", service, "visible") if service in views else (*prefix, "local")
            advice = "deployment_pathspace"
        elif field in self.settings_file.locked_paths():
            advice = "locked_mapping"
        else:
            mappings = config.data["qbittorrent"][instance].get("mappings", [])
            if mapping_warnings(mappings):
                advice = "merge_duplicate_mappings"
            elif row["complete"] and row["evidence"] == "unreadable":
                advice = "check_mapping_and_access"
            else:
                advice = "configure_mapping"
        setting = display(field)
        return {"advice": advice, "settings": {"page": setting_page(setting), "field": setting}}

    def qbit_health_checks(self, instances=None, *, deadline=None, stop=None):
        """Keep instance completeness even when an empty or failed inventory has no paths."""
        results = []
        for instance in sorted(self.config.data.get("qbittorrent", {}) if instances is None else instances):
            report = self.qbit_location_impact(instance, deadline=deadline, stop=stop)
            empty = {"state": "unused" if report["complete"] else "unknown",
                     "affected": 0, "location_id": subject_id(instance, None)}
            for location in report["locations"] or [empty]:
                state = location["state"]
                status = {"unused": "inapplicable", "readable": "clear"}.get(state, "inconclusive")
                result = {"code": "qbittorrent_path", "instance": instance, "subject": location["location_id"],
                          "status": status, "evidence": state,
                          "affected": location["affected"], "complete": location.get("complete", report["complete"])}
                if location["affected"]:
                    result.update(status="finding", remote=location["remote"])
                    if "download_source" in location:
                        result["download_source"] = location["download_source"]
                results.append(result)
        return results

    def local_health_checks(self, sources=None, *, stop=None):
        """Return one outcome per check and subject. Never export mount paths or exceptions."""
        check_stop(stop)
        config = self.config
        space = self._path_inspection()
        hardlinks = config.link_mode == "hardlink"
        check_stop(stop)
        mounts = topology.local_mounts() if hardlinks else []

        def directory(key, parent=None, folder=None):
            check_stop(stop)
            try:
                if parent is None:
                    # Validate every component and the marker before collapsing any "..".
                    root = Path(os.path.normpath(self.files.root(key)))
                else:
                    # Validate every existing component, allowing a yet-to-be-created destination.
                    root = self.files.path(parent.path, folder + "/sample.mkv").parent
            except (AgentError, OSError, ValueError):
                return None
            check_stop(stop)
            try:
                locations = space.locate("mediaagent", root)
            except (AgentError, OSError, ValueError):
                locations = None  # View evidence is independent of the local mount ID.
            check_stop(stop)
            mount = topology.mount_for(root, mounts, nearest=bool(folder)) if hardlinks else None
            return Directory(root, locations, mount)

        base = directory("library")
        targets = {None: base}
        results = []
        for name, folders in library_targets(config):
            if sources is not None and name not in sources:
                continue
            source = directory(name)
            primary = {}
            for folder, label, links in folders:
                check_stop(stop)
                if folder not in targets:
                    targets[folder] = directory("library", base, folder) if base else None
                target = targets[folder]
                subject = local_subject(config, name, folder)
                for code, outcome in pair_checks(config, space, mounts, source, target, links=links):
                    # Ordinary subfolders inherit the root check. Keep distinct submounts and views.
                    if not folder:
                        primary[code] = outcome
                    elif outcome == primary[code] and not (
                            code == "hardlink_cross_mount" and target and target.mount != base.mount):
                        continue
                    status, evidence = outcome
                    result = {"code": code, "subject": subject, "source": name, "library": label,
                              "status": status, "evidence": evidence}
                    if status == "failed":
                        result.update(status="inconclusive", complete=False)
                    elif status == "finding":
                        result.update(local_repair(config, code, name))
                    results.append(result)
        return results
