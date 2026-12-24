"""Link plans against the library: validation, apply, rollback, migration, scraping and server refresh.

Relies on Service attributes: config, store, files, executor and integrations, plus settings() and bounds()
from ConfigurationService and _job_policy() from TaskService.
"""

import os
import shutil
import stat
import time
from collections import defaultdict
from contextlib import closing, contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp

from ..i18n import CatalogSection, language, msg
from ..config.libraries import PLEX_TYPES, owner_for, requires_legacy_routing
from .explanations import TASK_MESSAGES, explain
from .plex_paths import PLEX_INDEX_MATCH, accepts_plex_root, plex_mapped, plex_projection, section_roots
from ..paths.topology import absolute
from ..jobs.job_steps import policy_changed
from ..domain import ConversionBody, LinkItem, VIDEO
from ..paths.directories import open_directory
from ..paths.validation import relative
from ..integrations import ScrapeTarget
from ..integrations.http import REQUEST_DEADLINE
from ..library.execution import seed_location, seed_stamp
from ..library.files import Files, stage_library_folders
from ..library.metadata import builtin_metadata
from ..library.nfo import seed_nfo, language_mismatches, matching_nfos, missing_metadata
from ..capabilities import capability
from ..errors import AgentError, SettingError


TMM_SETTLE_SECONDS = 15
TMM_SUBMISSIONS = 3
TMM_TEST_SECONDS = 30
TMM_POLL_SECONDS = 0.5
TMM_TEST_MESSAGES = CatalogSection("scrapeTestMessages")


@dataclass
class SectionProbe:
    matching_roots: list[str | None]
    missing: set[str]
    complete: bool


def explain_mount_warning(report):
    if warning := report.get("mount_warning"):
        return {**report, "mount_explanation": explain(warning["code"])}
    return report


def raise_walk_error(error):
    raise error


def has_existing_nfo(folder, record, seed_path=None):
    """Leave sidecars in a work folder alone, including NFOs with missing or nonmatching IDs."""
    seed = seed_nfo(record["type"], record["tmdb_id"], record["title"], record["year"]) if seed_path is not None else None
    try:
        for directory, _, names in os.walk(folder, onerror=raise_walk_error):
            for name in names:
                if not name.lower().endswith(".nfo"):
                    continue
                path = Path(directory) / name
                if path != seed_path or path.is_symlink() or not path.is_file():
                    return True
                with path.open("rb") as stream:
                    if stream.read(len(seed) + 1) != seed:
                        return True
    except OSError:
        return True
    return False


def time_left(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise AgentError("busy", msg("scrape_test_timeout"))
    return remaining


def submission_record(record):
    if isinstance(record, (int, float)):
        record = {"at": record, "count": 1}
    if record and "targets" not in record:
        return {**record, "unknown_targets": True, "targets": [], "folders": []}
    return record


def scrape_failure(submissions, pending, *, videos=(), local=False):
    """Only diagnose submissions we can account for, including earlier rounds and media kinds."""
    submitted = {path for record in submissions for path in record.get("targets", ())}
    result = {"verified": False, "missing": pending}
    unknown = any("targets" not in record or record.get("unknown_targets") for record in submissions)
    evidence = set(videos) if unknown else submitted
    if evidence and evidence.issubset(pending):
        folders = sorted({folder for record in submissions for folder in record.get("folders", ())})[:5]
        details = {"hint": "tmm_path", "message": TASK_MESSAGES["tmmFailure"]}
        if local:
            details["message"] += (" " if language() == "en" else "") + msg("command_full_scan")
        else:
            details["folders"] = folders
        result["details"] = details
    return result


@contextmanager
def scrape_marker(library, entry, leftovers, moved):
    with stage_library_folders(library, [entry], temporary=True):
        folder = Path(mkdtemp(prefix="MediaAgent-", dir=library / entry["folder"]))
        created = folder.stat()
        video = None
        title, year, tmdb_id = ("Breaking Bad", 2008, 1396) if entry["type"] == "tv" else ("Big Buck Bunny", 2008, 10378)
        try:
            mode = stat.S_IMODE(folder.parent.stat().st_mode)
            ignore = folder / ".plexignore"
            ignore.write_text("*\n*/*\n", encoding="ascii")
            ignore.chmod(mode & 0o666)
            if entry["type"] == "tv":
                (folder / "Season 01").mkdir()
                (folder / "Season 01").chmod(mode)
                video = folder / "Season 01/Breaking Bad S01E01.mkv"
                seed = folder / "tvshow.nfo"
            else:
                video = folder / "Big Buck Bunny (2008).mkv"
                seed = video.with_suffix(".nfo")
            video.touch(exist_ok=False)
            with seed.open("xb") as stream:
                stream.write(seed_nfo(entry["type"], tmdb_id, title, year))
            # TMM may run as another user. Give it the same directory access as the data source.
            seed.chmod(mode & 0o666)
            folder.chmod(mode)
            yield {"target": video.relative_to(library).as_posix(), "type": entry["type"], "tmdb_id": tmdb_id,
                   "title": title, "year": year, "season": 1, "episodes": [1]}
        finally:
            for attempt in range(3):
                try:
                    if not os.path.samestat(created, folder.lstat()):
                        moved.append(TASK_MESSAGES["markerMoved"].format(title=title, library=folder.parent))
                        break
                    if video and video.parent.exists():
                        with open_directory(video.parent) as parent:
                            fd = parent if isinstance(parent, int) else None
                            try:
                                os.unlink(video.name if fd is not None else video, dir_fd=fd)
                            except FileNotFoundError:
                                pass
                    shutil.rmtree(folder)
                    break
                except FileNotFoundError:
                    if not folder.exists():
                        moved.append(TASK_MESSAGES["markerMoved"].format(title=title, library=folder.parent))
                        break
                except OSError:
                    pass
                if attempt < 2:
                    time.sleep(0.15)
            else:
                leftovers.append(str(folder))


class LibraryService:
    """Execute link plans and coordinate scraper and library verification."""

    @capability('propose', audiences=('mcp',), to={"enum": ["symlink", "hardlink"]},
                targets={"maxItems": 2000, "items": {"type": "string"}})
    def migrate_links(self, limit: int = 100, to: str = "symlink", targets: list[str] | None = None):
        return self._propose_conversion(to, targets, limit=limit)

    def _propose_conversion(self, to, targets, *, limit=100, goal_id=None):
        self.bounds(limit, maximum=2000)
        if to not in {"symlink", "hardlink"}:
            raise AgentError("invalid_arguments", msg("app_link_type"))
        if targets is not None and (not isinstance(targets, list) or not 1 <= len(targets) <= 2000
                                    or not all(isinstance(value, str) for value in targets)
                                    or len({value.casefold() for value in targets}) != len(targets)):
            raise AgentError("invalid_arguments", msg("app_library_targets"))
        items, skipped = self.files.migration(limit, to, targets)
        if not items:
            return {"status": "empty", "items": [], "skipped": skipped}
        body = ConversionBody(self.config.policy_version, self.config.storage_version, approval_required=True,
                              skipped=skipped, goal_id=goal_id)
        return self.executor.review_mounts(self.store.save_plan("migration", body.record(items)))

    def _check_plan_policy(self, plan_id):
        self.executor.check_configuration()
        if policy_changed(self.store.plan(plan_id), self.config):
            raise AgentError("policy_changed", msg("app_plan_policy"))

    @capability('read', audiences=('mcp',))
    def validate_plan(self, plan_id: str, full_scan: bool = False, preview: bool = False):
        if type(full_scan) is not bool:
            raise AgentError("invalid_arguments", msg("app_full_scan"))
        report = self.executor.validate(self.store.plan(plan_id), full_scan=full_scan, preview=preview)
        return explain_mount_warning(report)

    @capability('read', audiences=('mcp',))
    def get_plan(self, plan_id: str):
        plan = self._review_conflicts(self.store.plan(plan_id), listing={})
        if plan["kind"] == "migration" and (proposals := self.store.plan_proposals(plan_id)):
            plan["proposals"] = proposals
        return explain_mount_warning(self.executor.review_mounts(plan))

    @capability('mutate')
    def apply_plan(self, plan_id: str):
        return self._apply_plan(plan_id)

    def _apply_plan(self, plan_id, *, goal_id=None):
        # A v0.3.0 plan can be shared by jobs with different execution policies.
        # Keep their plan references stable through the explicit apply.
        with self.store.lock("worker"):
            plan = self.store.plan(plan_id)
            if goal_id is not None:
                if plan["kind"] != "migration" or plan.get("goal_id", goal_id) != goal_id:
                    raise AgentError("permission_denied", msg("app_goal_conversion"))
            elif plan["kind"] == "migration" and (plan.get("goal_id") or self.store.plan_proposals(plan_id)):
                raise AgentError("permission_denied", msg("app_goal_conversion"))
            jobs = self.store.jobs_for_plan(plan_id)
            if any(self._job_policy(job).execution == "dry_run" for job in jobs):
                raise AgentError("permission_denied", msg("dry_run_only"))
            # A revised task can drop its old plan ID entirely. The policy in the
            # immutable plan still identifies it as a task, not a standalone request.
            if plan.get("task_policy") or jobs:
                if any(item.get("mode") == "move" for item in plan["items"]):
                    raise AgentError("permission_denied", msg("move_approval"))
                if not any(job.status not in {"CANCELLED", "COMPLETED"} and
                           (not plan.get("task_policy") or job.step == "apply" and job.status in {"NEEDS_APPROVAL", "READY"})
                           for job in jobs):
                    raise AgentError("plan_changed", msg("execution_changed"))
            return self.executor.apply(plan_id)

    @capability('read', audiences=('mcp',))
    def check_links(self, limit: int = 100, offset: int = 0):
        self.bounds(limit, offset)
        return self.files.check(limit, offset, self.store.managed_links(self.config.storage_version))

    @capability("read")
    def preview_rollback(self, plan_id: str, job_id: str | None = None):
        return self.executor.rollback(plan_id, preview=True, job_id=job_id)

    @capability('mutate')
    def rollback(self, plan_id: str, expected_digest: str | None = None, job_id: str | None = None):
        return self.executor.rollback(plan_id, expected_digest, job_id=job_id)

    @capability('mutate')
    def scrape_media(self, plan_id: str):
        return self._scrape_media(plan_id, job_id=None)

    @capability("read")
    def preview_metadata(self, item: str | None = None):
        """Preview built-in NFO and poster writes for an organized video."""
        return self._metadata_sample(item)

    @capability("mutate")
    def test_builtin_scrape(self, item: str, expected_digest: str):
        """Write the sidecars shown for one previously reviewed library video."""
        if not item or not isinstance(expected_digest, str) or not expected_digest:
            raise AgentError("invalid_arguments", msg("metadata_changed"))
        self.config.require("scrape_metadata")
        return self._metadata_sample(item, expected_digest)

    def _metadata_sample(self, item, expected_digest=None):
        if self.config.metadata_mode != "builtin":
            raise AgentError("configuration", msg("metadata_mode"))
        with self.store.lock():
            self.executor.check_configuration(integration=True)
            # Close the SQLite-backed iterator on this request thread before any network calls.
            with closing(self._organized_videos(item)) as candidates:
                sample = next((row for row in candidates
                               if item is not None or row[2] == self.config.storage_version), None)
            if not sample:
                if item is not None:
                    raise AgentError("not_found", msg("video_missing"))
                return {"status": "no_items", "verified": False, "files": [], "missing": []}
            record, _, storage = sample
            if storage != self.config.storage_version:
                raise AgentError("storage_changed", msg("metadata_changed"))
            token = REQUEST_DEADLINE.set(time.monotonic() + TMM_TEST_SECONDS)
            try:
                return builtin_metadata(self.executor, self.tmdb(), [record], preview=expected_digest is None,
                                        expected_digest=expected_digest)
            except TimeoutError:
                raise AgentError("remote_unavailable", msg("metadata_timeout")) from None
            finally:
                REQUEST_DEADLINE.reset(token)

    def _scrape_media(self, plan_id, job_id, *, wait_deadline=None):
        with self.store.lock():
            self.executor.check_configuration(integration=True)
            self.config.require("scrape_metadata")
            plan = self._verified_organization(plan_id)
            if self.config.metadata_mode == "builtin":
                return builtin_metadata(self.executor, self.tmdb(), plan["items"])
            if self.config.metadata_mode == "off":
                raise AgentError("invalid_state", msg("metadata_off"))
            library = self.files.root("library")
            pending = missing_metadata(plan["items"], library)
            if pending:
                adapter = self.tmm_scraper(self.settings("tmm"))
                targets_by_kind = defaultdict(list)
                for item in plan["items"]:
                    if item["target"] in pending:
                        targets_by_kind[item["type"]].append(ScrapeTarget.from_record(item))
                records = {}
                for kind in ("movie", "tv"):
                    record = submission_record(self.store.recall(f"tmm:{plan_id}:{kind}"))
                    if record:
                        records[kind] = record
                expired = wait_deadline is not None and time.time() >= wait_deadline
                submitted = [r for r in records.values() if r.get("count") and r.get("owner", plan.get("executing_job")) == job_id]
                if expired and submitted:
                    settle_until = max(r["at"] for r in submitted) + TMM_SETTLE_SECONDS
                    if time.time() < settle_until:
                        return {"verified": False, "missing": pending, "waiting": True, "settle_until": settle_until}
                busy = adapter.asynchronous and adapter.busy()
                if expired and (busy or submitted):
                    details = {"wait_expired": True, "hint": "tmm_busy"}
                    if submitted and not busy:
                        videos = [item["target"] for item in plan["items"] if Path(item["target"]).suffix.lower() in VIDEO]
                        failure = scrape_failure(submitted, pending, videos=videos)
                        details.update(failure.get("details", {"hint": "tmm_missing_metadata"}))
                        if "details" in failure and not self.tmm_path_confirmed():
                            details.update(hint="tmm_data_source", library_locations=self._scrape_library_locations(pending))
                    return {"verified": False, "wait_expired": True, "details": details}
                if busy:
                    return {"verified": False, "missing": pending, "waiting": True}
                for kind, targets in sorted(targets_by_kind.items()):
                    # If time ran out before this job submitted, make one attempt while TMM is idle.
                    # A receipt from another job is not evidence about this attempt.
                    record = {} if expired else records.get(kind, {})
                    count = record.get("count", 0)
                    if adapter.asynchronous:
                        if count and time.time() - record["at"] < TMM_SETTLE_SECONDS:
                            return {"verified": False, "missing": pending, "waiting": True}
                        if count >= TMM_SUBMISSIONS:
                            continue
                        owner = self.store.reserve_scrape(
                            (str(library / target.folder) for target in targets), time.time(), TMM_SETTLE_SECONDS,
                            owner=job_id)
                        if owner is None:
                            if expired:
                                return {"verified": False, "wait_expired": True,
                                        "details": {"wait_expired": True, "hint": "tmm_folder_reserved"}}
                            return {"verified": False, "missing": pending, "waiting": True, "reserved": True}
                        try:
                            folders = adapter.submit(kind, targets, library, retry=count > 0)
                        finally:
                            self.store.finish_scrape(owner, TMM_SETTLE_SECONDS)
                    else:
                        folders = adapter.submit(kind, targets, library, retry=False)
                    updated = dict(record)
                    if adapter.asynchronous:
                        updated.update(at=time.time(), count=count + 1, owner=job_id)
                    updated["targets"] = sorted(set(record.get("targets", ())).union(t.path for t in targets))
                    updated["folders"] = sorted(set(record.get("folders", ())).union(folders or ()))[:5]
                    self.store.remember(f"tmm:{plan_id}:{kind}", updated)
                    records[kind] = updated
                    if adapter.asynchronous:
                        return {"verified": False, "missing": pending, "waiting": True}
                videos = [item["target"] for item in plan["items"] if Path(item["target"]).suffix.lower() in VIDEO]
                if adapter.asynchronous:
                    failure = scrape_failure(records.values(), pending, videos=videos)
                    if "details" in failure and not self.tmm_path_confirmed():
                        failure["details"].update(hint="tmm_data_source", library_locations=self._scrape_library_locations(pending))
                    return {**failure, "exhausted": True}
                pending = missing_metadata(plan["items"], library)
                if pending:
                    return scrape_failure(records.values(), pending, videos=videos, local=True)
            result = {"verified": not pending, "missing": pending}
            if not pending:
                result["language_mismatches"] = language_mismatches(plan["items"], library)
            return result

    def _scrape_library_locations(self, pending):
        libraries = self.config.layout["libraries"]
        folders = {entry["folder"]: entry for path in pending if (entry := owner_for(path, libraries))}
        local = [str(self.config.library / folder) for folder in sorted(folders)]
        locations = {"local": local or [str(self.config.library)], "plex": []}
        if self.config.data.get("plex"):
            try:
                catalog = self.list_plex_sections()
            except (AgentError, OSError):
                return locations
            sections = {row["id"]: row["locations"] for row in catalog["sections"]}
            for entry in folders.values():
                match = catalog["libraries"].get(entry["name"], {})
                locations["plex"].extend(sections.get(match.get("section"), []))
        return locations

    def _organized_videos(self, item=None):
        if item is not None:
            relative(item)
        if not self.config.library:
            return
        library = self.files.root("library")
        for record, operation, storage in self.store.organized_items(item):
            if (Path(record["target"]).suffix.lower() in VIDEO
                    and self.files.organized_link_matches(library, LinkItem.from_record(operation))):
                yield record, library, storage

    def _scrape_candidate(self, item, *, entry=None):
        active_folders = {ScrapeTarget.from_record(planned).folder: owner for owner, planned in self.store.active_organization_items()
                          if Path(planned["target"]).suffix.lower() in VIDEO}
        found = False
        busy = None
        checked = set()
        for record, library, storage in self._organized_videos(item):
            if entry and (record["type"] != entry["type"]
                          or owner_for(record["target"], self.config.layout["libraries"]) != entry):
                continue
            found = True
            folder = library / ScrapeTarget.from_record(record).folder
            if folder in checked:
                continue
            checked.add(folder)
            seed = seed_location(record)
            seed_path = library / seed if seed else None
            if has_existing_nfo(folder, record, seed_path):
                continue
            if (seed_path and seed_path.exists()
                    and not self.store.seed_owner(storage, seed.as_posix(), seed_stamp(seed_path))):
                continue
            if owner := active_folders.get(ScrapeTarget.from_record(record).folder):
                busy = {"status": "busy", "owner": owner, "item": record["target"]}
                continue
            return record, library, None
        if busy:
            return None, None, busy
        if item is not None and not found:
            raise AgentError("not_found", msg("video_missing"))
        return None, None, {"status": "already_scraped" if found else "no_items"}

    def verify_tmm_sources(self, candidate, mappings):
        """Called under the settings, worker and execution locks before committing a candidate."""
        try:
            candidate.require("scrape_metadata")
        except AgentError as exc:
            raise SettingError(exc.code, "tmm.visible_root", TASK_MESSAGES["sourcePermission"]) from None
        settings = candidate.data.get("tmm", {})
        if not (settings.get("url") or settings.get("url_env")):
            raise SettingError("configuration", "tmm.visible_root", TMM_TEST_MESSAGES["unsupported"])
        library = Files(candidate).root("library")
        moved = []
        leftovers = []
        used_marker = False
        for mapping in mappings:
            entry = next(row for row in candidate.layout["libraries"] if row["name"] == mapping["library"])
            record, _, _ = self._scrape_candidate(None, entry=entry)
            probe_record = nullcontext(record) if record else scrape_marker(library, entry, leftovers, moved)
            marker = record is None
            used_marker |= marker
            with probe_record as record:
                target = ScrapeTarget.from_record(record)
                deadline = time.monotonic() + TMM_TEST_SECONDS
                adapter = self.integrations.scraper({**settings, "request_deadline": deadline, "folder_scope": True}, candidate.path_space)
                local = library / target.folder
                remote = candidate.path_space.library_path("tmm", library, target.folder, settings.get("visible_root"))
                owner = None
                token = REQUEST_DEADLINE.set(deadline)
                try:
                    if not adapter.busy():
                        owner = self.store.reserve_scrape([str(local)], time.time(), TMM_TEST_SECONDS + TMM_SETTLE_SECONDS)
                    if owner is None:
                        raise SettingError("tmm_busy", "tmm.visible_root", TASK_MESSAGES["sourceBusy"])
                    before = {path: path.stat().st_mtime_ns for path in matching_nfos(record, library)}
                    adapter.submit_one(target, library)
                    status = self._await_test_nfo(adapter, record, library, before,
                                                  time.monotonic() + TMM_SETTLE_SECONDS, deadline)
                except SettingError as exc:
                    status = "failed"
                    failure = exc
                except (AgentError, TimeoutError):
                    status = "unavailable"
                finally:
                    REQUEST_DEADLINE.reset(token)
                    if owner is not None:
                        self.store.finish_scrape(owner, TMM_SETTLE_SECONDS)
            if status != "ok":
                message = (TMM_TEST_MESSAGES["unreachable"] if status == "unavailable" else
                           TASK_MESSAGES["sourceProbe"].format(remote=mapping["source"] if marker else remote,
                                                               local=library / entry["folder"] if marker else local))
                if status == "failed":
                    if not moved and not leftovers:
                        raise failure
                    message = str(failure).removeprefix(f"{failure.location}: ")
                elif status == "still_busy":
                    message = TMM_TEST_MESSAGES["still_busy"]
                message += "".join(moved)
                if leftovers:
                    message += TASK_MESSAGES["markerCleanup"].format(paths="、".join(leftovers))
                raise SettingError(failure.code if status == "failed" else "verification_failed", "tmm.visible_root", message)
        return {"marker_used": used_marker, "cleanup_paths": leftovers, "cleanup_notices": moved}

    @capability("mutate")
    def test_tmm_scrape(self, item: str | None = None):
        self.config.require("scrape_metadata")
        if self.config.metadata_mode != "tmm":
            return {"status": "unavailable", "message": TMM_TEST_MESSAGES["unavailable"]}
        key = "scrape-test:" + (item or "")
        with self.store.lock("scrape-tests"):
            stamp = self.tmm_scrape_test_stamp()
            pending = self.store.recall("queued:" + key)
            if pending and pending.get("stamp") == stamp:
                return pending["result"]
            result = self._scrape_test_result(item)
            record = {"stamp": stamp, "result": result}
            records = [(key, record)]
            if result["status"] == "queued":
                records.append(("queued:" + key, record))
            self.store.remember_many(records, forget=["queued:" + key])
            return result

    def _scrape_test_result(self, item):
        result = self._test_tmm_scrape(item)
        if result["status"] == "busy":
            title = self.get_job_status(result["owner"])["title"] if result.get("owner") else None
            message = TASK_MESSAGES["queued"].format(title=title) if title else TASK_MESSAGES["queuedExternal"]
            return {**result, "status": "queued", "message": message}
        return {**result, "message": TMM_TEST_MESSAGES[result["status"]]}

    @capability("read")
    def scrape_test_status(self, item: str | None = None):
        if self.config.metadata_mode != "tmm":
            return None
        record = self.store.recall("scrape-test:" + (item or ""))
        if record and record.get("stamp") == self.tmm_scrape_test_stamp():
            return record["result"]

    def run_queued_scrape_tests(self):
        for scope, _, _ in self.store.recall_all("queued:scrape-test:"):
            with self.work_unit(), self.store.lock("scrape-tests", timeout=0):
                pending = self.store.recall(scope)
                if not pending:
                    continue
                key = scope.removeprefix("queued:")
                if self.config.metadata_mode != "tmm" or pending.get("stamp") != self.tmm_scrape_test_stamp():
                    self.store.remember_many([], forget=[scope, key])
                    continue
                try:
                    self.config.require("scrape_metadata")
                    result = self._scrape_test_result(pending["result"]["item"])
                except (AgentError, OSError):
                    result = {"status": "unavailable", "message": TASK_MESSAGES["testStopped"]}
                record = {**pending, "result": result}
                if result["status"] != "queued":
                    self.store.remember_many([(key, record)], forget=[scope])
                elif record != pending:
                    self.store.remember_many([(key, record), (scope, record)])

    def _test_tmm_scrape(self, item):
        settings = self.config.data.get("tmm", {})
        if settings.get("executable") and not (settings.get("url") or settings.get("url_env")):
            return {"status": "unsupported"}
        deadline = time.monotonic() + TMM_TEST_SECONDS
        result = {}
        owner = None
        settle_until = 0
        try:
            with self.store.lock(timeout=time_left(deadline)):
                record, library, status = self._scrape_candidate(item)
            if status:
                return status
            result["item"] = record["target"]
            if not settings:
                return {**result, "status": "unavailable"}
            adapter = self.tmm_scraper(
                {**settings, "request_timeout": min(settings.get("request_timeout", 20), 5),
                 "request_deadline": deadline})
            if not adapter.asynchronous:
                return {"status": "unsupported"}

            while True:
                time_left(deadline)
                checked_at = time.time()
                if adapter.busy():
                    return {**result, "status": "busy", "owner": self.store.scraping_job()}
                # Hold the worker lock through submission so a retry or replan cannot
                # acquire the folder after the final ownership check.
                with (self.store.lock("worker", timeout=time_left(deadline)),
                      self.store.lock(timeout=time_left(deadline))):
                    self.executor.check_configuration(integration=True)
                    self.config.require("scrape_metadata")
                    record, library, status = self._scrape_candidate(item)
                    if status:
                        return status
                    target = ScrapeTarget.from_record(record)
                    result["item"] = target.path
                    before = {path: path.stat().st_mtime_ns for path in matching_nfos(record, library)}
                    if item is None and before:
                        continue
                    owner = self.store.reserve_scrape([str(library / target.folder)], checked_at,
                                                      time_left(deadline) + TMM_SETTLE_SECONDS)
                    if owner is not None:
                        time_left(deadline)
                        # Bound the whole request, including a slowly streamed reply, while the
                        # execution lock is held so a permission change is not delayed.
                        token = REQUEST_DEADLINE.set(deadline)
                        try:
                            result["folder"] = adapter.submit_one(target, library)
                        except TimeoutError:
                            settle_until = time.monotonic() + TMM_SETTLE_SECONDS
                            raise AgentError("busy", msg("scrape_test_timeout")) from None
                        except SettingError:
                            raise  # Translation failed before any request was sent.
                        except AgentError:
                            # A lost HTTP reply can still leave a request queued.
                            settle_until = time.monotonic() + TMM_SETTLE_SECONDS
                            raise
                        finally:
                            REQUEST_DEADLINE.reset(token)
                        settle_until = time.monotonic() + TMM_SETTLE_SECONDS
                        break
                time.sleep(min(TMM_POLL_SECONDS, time_left(deadline)))

            result["status"] = self._await_test_nfo(adapter, record, library, before, settle_until, deadline)
            return result
        except SettingError:
            raise
        except AgentError as exc:
            if exc.code not in {"busy", "configuration", "scrape_failed", "remote_error", "remote_unavailable", "remote_quota"}:
                raise
            return {**result, "status": "unavailable"}
        finally:
            if owner is not None:
                self.store.finish_scrape(owner, settle_until - time.monotonic())

    @staticmethod
    def _await_test_nfo(adapter, record, library, before, settle, deadline):
        saw_busy = False
        while True:
            if time.monotonic() >= deadline and saw_busy:
                return "still_busy"
            time_left(deadline)
            busy = adapter.busy()
            if not busy:
                after = matching_nfos(record, library)
                if after and (not before or any(
                        path.stat().st_mtime_ns > before.get(path, max(before.values())) for path in after)):
                    return "ok"
                if saw_busy or time.monotonic() >= settle:
                    return "inconclusive" if before else "no_nfo"
            saw_busy |= busy
            time.sleep(max(0, min(TMM_POLL_SECONDS, deadline - time.monotonic())))

    def _reset_scrape(self, plan_id):
        for kind in ("movie", "tv"):
            key = f"tmm:{plan_id}:{kind}"
            record = submission_record(self.store.recall(key))
            if record:
                self.store.remember(key, {k: v for k, v in record.items() if k not in {"count", "at"}})

    def _verified_organization(self, plan_id):
        plan = self.store.plan(plan_id)
        if plan["status"] != "applied" or plan["kind"] != "organization":
            raise AgentError("invalid_state", msg("app_applied_plan"))
        if any(item.get("mode") == "in_place" for item in plan["items"]):
            raise AgentError("invalid_state", msg("metadata_shared"))
        # Older plans include the storage paths only in their full policy digest.
        changed = (plan["storage"] != self.config.storage_version
                   if "storage" in plan else policy_changed(plan, self.config))
        if changed:
            raise AgentError("storage_changed", msg("metadata_changed"))
        self.executor.validate(plan)
        return plan

    def _plex_plan_items(self, plan_id):
        items = self._verified_organization(plan_id)["items"]
        libraries = self.config.layout["libraries"]
        catalog, owners = self.plex_catalog(full=True)
        matches = catalog["libraries"]
        # A retained untyped or mixed destination has no single typed library row.
        legacy = self.config.data.get("destinations", []) if requires_legacy_routing(self.config.data) else []
        groups, skipped = defaultdict(list), set()
        for item in items:
            kind = item["type"]
            row = owner_for(item["target"], libraries)
            name = row["name"] if row and row["type"] == kind else None
            folder = row["folder"] if name else None
            legacy_folder = next((rule["path"] for rule in legacy if item["target"].startswith(rule["path"] + "/")
                                  and rule.get("type", kind) == kind), None)
            choice = name
            if legacy_folder and not name:
                # A mixed destination inherits the actual type's explicit choice, never its folder evidence.
                choice = self.config.layout["defaults"][kind]
                folder = legacy_folder
            match = matches.get(choice, {})
            manual = match.get("manual", False)
            section = match.get("section") if name or manual else None
            if choice in catalog["omitted"] or choice in catalog["saved"] and not manual:
                skipped.add(choice)
                continue
            # A nested mount may route a file outside its library's projected folder.
            nested = None
            if not manual and self.config.path_space.has_view("plex"):
                target = plex_projection(self.config, item["target"])
                base = plex_projection(self.config, folder) if folder else None
                if target is None or folder and base is None:
                    skipped.add(choice or kind)
                    continue
                if base and target != base / Path(item["target"]).relative_to(folder):
                    nested = target.parent
                    section = None
            if section:
                groups[name, folder, kind, section, match.get("visible_root"), manual, None].append(item)
            elif not catalog["complete"]:
                raise AgentError("remote_error", TASK_MESSAGES["incompleteSections"])
            elif any(row["type"] == PLEX_TYPES[kind] for row in catalog["sections"]):
                groups[name, folder, kind, None, None, False, nested].append(item)
            else:
                skipped.add(choice or kind)
        return catalog, groups, sorted(skipped), owners

    @capability('mutate')
    def refresh_library(self, plan_id: str):
        with self.store.lock():
            self.executor.check_configuration(integration=True)
            catalog, groups, skipped, _ = self._plex_plan_items(plan_id)
            sections = set()
            for _, _, kind, section, *_ in groups:
                if section is not None:
                    sections.add(section)
                else:
                    sections.update(s["id"] for s in catalog["sections"] if s["type"] == PLEX_TYPES[kind])
            if sections:
                self.config.require("refresh_plex")
                adapter = self.plex_adapter()
                for section in sorted(sections):
                    adapter.refresh(section)
        return {"requested": bool(sections), "skipped": skipped}

    def _verify_section(self, section, items, root):
        settings = self.config.data["plex"]
        adapter = self.integrations.media_server({**settings, "visible_root": root} if root else settings,
                                                 self.config.path_space)
        return adapter.verify(section, items, self.files.root("library"))

    def _indexed_section_matches(self, section, kind, folder, items, owners):
        # The local journal already checked each target, including links back into a download directory.
        # Match complete relative paths and byte sizes, then check the media identities on the server.
        wanted = {item["target"]: item["fingerprint"][2] for item in items if Path(item["target"]).suffix.lower() in VIDEO}
        if not wanted:
            return SectionProbe([], set(), False)
        videos = [{**item, "expected_bytes": wanted[item["target"]]} for item in items if item["target"] in wanted]
        if plex_mapped(self.config):
            # The adapter projects each actual file, including nested mounts. Never infer a replacement root.
            missing = self._verify_section(section["id"], videos, None)
            return SectionProbe([] if missing else [None], set(missing), True)
        index = self.plex_adapter().indexed_files(kind, section["id"])
        roots = set()
        if index.sensitive:
            return SectionProbe([], set(wanted), False)
        for value, size in index.files:
            path = absolute(value)
            for root in path.parents:
                target = path.relative_to(root).as_posix()
                if wanted.get(target) == size:
                    roots.add(str(root))
        # An indexed file can supply a prefix even when the section advertises a parent directory.
        if folder:
            roots.update(section_roots(section, folder))
            roots = {root for root in roots if accepts_plex_root(self.config, folder, root, owners)}
        missing = set(wanted)
        matching_roots = []
        for root in sorted(roots):
            absent = self._verify_section(section["id"], videos, root)
            missing.intersection_update(absent)
            if not absent:
                matching_roots.append(root)
        return SectionProbe(matching_roots, missing, bool(roots) and not index.limited)

    @capability('read', audiences=('mcp',))
    def verify_library(self, plan_id: str):
        catalog, groups, skipped, owners = self._plex_plan_items(plan_id)
        missing, confirmed, pending = [], {}, set()
        sections = {row["id"]: row for row in catalog["sections"]}
        for (name, folder, kind, section, root, manual, nested), group in groups.items():
            if section is not None:
                if manual:
                    locations = sections[section]["locations"]
                    if not locations:
                        pending.add(section)
                        continue
                    absent = self.plex_adapter().verify(section, group, self.files.root("library"),
                                                        locations=locations, folder=folder)
                    if absent and not catalog["complete"]:
                        pending.add(section)
                        continue
                else:
                    absent = self._verify_section(section, group, root)
                    if absent and folder and not plex_mapped(self.config):
                        unchecked = [item for item in group if item["target"] in absent]
                        probe = self._indexed_section_matches(sections[section], kind, folder, unchecked, owners)
                        absent = [target for target in absent if target in probe.missing]
                missing.extend(absent)
                continue
            probes = [(row, self._indexed_section_matches(row, kind, folder, group, owners))
                      for row in sections.values() if row["type"] == PLEX_TYPES[kind]]
            hits = [(row, probe) for row, probe in probes if not probe.missing]
            if not hits:
                missing.extend(item["target"] for item in group if Path(item["target"]).suffix.lower() in VIDEO)
            elif len(hits) == 1 and name and folder and not nested and all(probe.complete for _, probe in probes):
                row, probe = hits[0]
                if len(probe.matching_roots) == 1:
                    confirmed[name] = {"stamp": catalog["stamp"], "match": {"section": row["id"],
                                       "title": row["title"], "visible_root": probe.matching_roots[0], "indexed": True,
                                       "manual": False, "mismatch": False}}
        return {"verified": not (skipped or missing or pending), "missing": missing, "skipped": skipped,
                **({"pending_sections": sorted(pending)} if pending else {}),
                **({"confirmed": confirmed} if confirmed else {})}

    def remember_plex_matches(self, matches):
        self.store.remember_many([(PLEX_INDEX_MATCH + name, proof) for name, proof in matches.items()])
