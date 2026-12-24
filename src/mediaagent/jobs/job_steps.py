from dataclasses import dataclass, replace
import time

from ..i18n import language, msg
from ..config.catalog import SETTINGS_CATALOG, TMM_PENDING_MINUTES
from ..domain import JobStatus, JobStep, MediaRef, TaskPayload
from ..errors import AgentError, ErrorCode, SourceOwned
from ..intelligence import ModelAuthenticationError


def policy_changed(plan, config):
    return plan["policy"] != config.policy_version


@dataclass(frozen=True)
class Transition:
    status: JobStatus
    step: JobStep
    plan_id: str | None
    error: str | None = None
    delay: int = 0
    attempts: int = 0
    body: TaskPayload | None = None
    error_details: dict | None = None
    # Internal cause for the scheduler. The journal keeps its existing recovery message.
    failure_code: str | None = None
    decisions: tuple | None = None

    def save(self, store, job_id, *, audit_event=None):
        details = self.error_details
        if self.failure_code == ErrorCode.HARDLINK_CROSS_MOUNT and self.error:
            details = {**(details or {}), "hint": self.failure_code}
        store.job_update(job_id, self.status, self.step, self.plan_id, self.error, self.delay, self.attempts,
                         body=self.body, error_details=details, audit_event=audit_event,
                         decisions=self.decisions)


class DownloadStep:
    def run(self, app, job):
        return app._download_step(job)


class AddedDownloadStep:
    def run(self, app, job):
        pending = job.task.added
        current = app.inspect_download(pending["instance"], pending["hash"])
        if current and current.get("client") != pending.get("client"):
            raise AgentError("download_changed", msg("app_download_changed"))
        if current and current["added_on"] == pending["added_on"]:
            app.store.job_files(job.id, replace(job.task, download=current,
                                                files=tuple(map(MediaRef.from_record, current["files"]))))
            return Transition(JobStatus.READY, JobStep.PLAN, None)
        if time.time() - job.created >= 168 * 3600:
            raise AgentError(ErrorCode.DOWNLOAD_TIMEOUT, msg("fs_download_timeout"))
        return Transition(JobStatus.WAITING_EVENT, job.step, job.plan_id, delay=30)


class PlanStep:
    def run(self, app, job):
        refs = job.task.refs()
        if job.plan_id:
            previous = app.store.plan(job.plan_id)
            if previous["status"] != "ready":
                recovery = next_plan_step(app, job, previous, retry=True)
                if recovery.status != JobStatus.READY or recovery.step != JobStep.PLAN:
                    return recovery
        app._download_current(job)
        if not refs and not job.plan_id:
            refs = app.scan()
        if not refs:
            raise AgentError(ErrorCode.EMPTY_COLLECTION, msg("fs_no_media"))
        if not job.task.files:
            app.store.job_files(job.id, replace(job.task, files=tuple(map(MediaRef.from_record, refs))))
        plan = app._job_plan(job, refs)
        return planned_step(app, job, plan, refs)


def planned_step(app, job, plan, refs, *, edited=False):
    task = replace(job.task, files=tuple(map(MediaRef.from_record, refs)),
                   review_required=edited or job.task.review_required)
    if plan["status"] == "ignored":
        move = Transition(JobStatus.COMPLETED, JobStep.DONE, None)
    elif plan["status"] == "waiting":
        raise AgentError(ErrorCode.BACKEND_WAITING, msg("fs_backend_review"), details={"recognition_failed": True})
    elif plan["status"] == "needs_input":
        question = plan.get("question") or msg("unconfirmed_files")
        move = Transition(JobStatus.NEEDS_INPUT, JobStep.PLAN, plan.get("id"), question)
    else:
        move = next_plan_step(app, replace(job, task=task, status=JobStatus.READY), plan)
    return replace(move, body=task, decisions=plan.get("_decisions"))


def holder_ended(app, job_id):
    try:
        status = app.store.job(job_id)["status"]
    except AgentError:
        return True
    return status in {JobStatus.CANCELLED, JobStatus.FAILED, JobStatus.COMPLETED, JobStatus.DRY_RUN}


def plan_in_progress_message(owner):
    who = msg("task_owner", owner=owner) if owner else msg("other_owner")
    return msg("blocked_files", who=who)


def job_failure_code(exc):
    """Recover explicit executor causes for scheduling without changing recovery policy."""
    for wrapper in (ErrorCode.ROLLBACK_CHANGED, ErrorCode.SOURCE_CHANGED):
        if getattr(exc, "code", None) == wrapper and isinstance(exc.__cause__, (AgentError, OSError)):
            exc = exc.__cause__
    return getattr(exc, "code", ErrorCode.IO_ERROR if isinstance(exc, OSError) else None)


def next_plan_step(app, job, plan, *, retry=False, blocked=None, regenerate=False):
    """Choose the next transition from the journal before consulting job approval or retry state."""
    plan_id = plan["id"]
    state = plan["status"]
    owner = plan["executing_job"]
    replan = Transition(JobStatus.READY, JobStep.PLAN, plan_id)
    if plan.get("blocking_plan"):
        if retry and plan.get("blocking_job") and holder_ended(app, plan["blocking_job"]):
            return replan
        return Transition(JobStatus.NEEDS_INPUT, JobStep.PLAN, plan_id, plan_in_progress_message(plan["blocking_job"]))
    if state in {"rolled_back", "stale"}:
        return replan
    if state == "applied":
        return Transition(JobStatus.READY, JobStep.SCRAPE, plan_id) if owner == job.id else replan
    if owner != job.id and (owner or state != "ready"):
        if retry and owner and holder_ended(app, owner):
            # The holder will not continue its plan. A retry replans this job's own files under
            # the current configuration; an identical plan still waits for the holder's journal.
            return replan
        return Transition(JobStatus.NEEDS_INPUT, JobStep.PLAN, plan_id,
                          plan_in_progress_message(owner))
    if regenerate:
        if state == "ready":
            return replan
        # Explicit regeneration cannot replace the job's outstanding apply or rollback journal.
        blocked = blocked or plan_in_progress_message(owner)
    if state == "rolling_back":
        status = JobStatus.NEEDS_INPUT if blocked else JobStatus.READY
        return Transition(status, JobStep.ROLLBACK, plan_id, blocked)

    partial = state == "applying"
    if policy_changed(plan, app.config):
        if not partial:
            return replan
        if retry:
            try:
                preview = app.executor.rollback(plan_id, preview=True, job_id=job.id)
                if not preview["targets"]:
                    return Transition(JobStatus.READY, JobStep.ROLLBACK, plan_id)
            except (AgentError, OSError) as exc:
                return Transition(JobStatus.NEEDS_INPUT, JobStep.APPLY, plan_id, str(exc),
                                  failure_code=job_failure_code(exc))
        blocked = msg("policy_changed")
    failure_code = None
    if blocked is None:
        warning = plan.get("mount_warning") or {}
        blocked, failure_code = warning.get("message"), warning.get("code")
    if not blocked and (partial or retry and job.status == JobStatus.NEEDS_APPROVAL):
        # A ready plan may have gone stale while awaiting approval. An owned journal
        # must pass the same live source, target and mount checks before we offer continuation.
        try:
            app.executor.validate(plan)
        except (AgentError, OSError) as exc:
            failure_code = job_failure_code(exc)
            if not partial and getattr(exc, "code", None) != ErrorCode.HARDLINK_CROSS_MOUNT:
                return replace(replan, failure_code=failure_code)
            blocked = str(exc)
    if blocked:
        step = JobStep.APPLY if partial else JobStep.PLAN
        return Transition(JobStatus.NEEDS_INPUT, step, plan_id, blocked, failure_code=failure_code)
    if retry and not partial and job.status != JobStatus.NEEDS_APPROVAL and job.step == JobStep.PLAN:
        return replan

    policy = app._job_policy(job)
    # A reviewed move can be resumed by the operator only, even after a worker restart.
    moves_source = any(item["mode"] in {"move", "in_place"} for item in plan["items"])
    if partial and retry and job.status != JobStatus.NEEDS_APPROVAL and not moves_source:
        return Transition(JobStatus.READY, JobStep.APPLY, plan_id)
    if job.status == JobStatus.NEEDS_APPROVAL:
        return Transition(JobStatus.NEEDS_APPROVAL, JobStep.APPLY, plan_id)
    status = execution_status(app.config.mode, policy)
    if (job.task.review_required or moves_source) and status == JobStatus.READY:
        status = JobStatus.NEEDS_APPROVAL
    return Transition(status, JobStep.DONE if status == JobStatus.DRY_RUN else JobStep.APPLY, plan_id)


def execution_status(mode, policy):
    if policy.execution == "dry_run":
        return JobStatus.DRY_RUN
    if policy.approval == "manual" or mode not in {"managed", "autonomous"}:
        return JobStatus.NEEDS_APPROVAL
    return JobStatus.READY


class ApplyStep:
    def run(self, app, job):
        plan = app.store.plan(job.plan_id)
        if plan["status"] != "ready":
            recovery = next_plan_step(app, job, plan)
            if (recovery.status, recovery.step) != (JobStatus.READY, JobStep.APPLY):
                return recovery
        app._download_current(job)
        policy = app._job_policy(job)
        if plan["status"] == "ready" and app.mode_changed(policy, job.task.download,
                                                         job.task.files[0].root if job.task.files else None):
            return Transition(JobStatus.NEEDS_INPUT, JobStep.PLAN, job.plan_id, ErrorCode.POLICY_CHANGED)
        if job.task.review_required or policy.approval != "auto" or policy.execution != "apply":
            raise AgentError(ErrorCode.PERMISSION_DENIED, msg("fs_approval_required"))
        if job.task.policy is None and app.config.mode == "consult":
            raise AgentError(ErrorCode.PERMISSION_DENIED, msg("fs_consult_execution"))
        if policy.trigger in {"manual", "goal"} and policy.explicit:
            # An override admitted in plan mode, or before revocation, must still be allowed now.
            app._goal_task_policy(policy.trigger, policy.approval, policy.execution)
        app.executor.apply(job.plan_id, automatic=True, job_id=job.id)
        return Transition(JobStatus.READY, JobStep.SCRAPE, job.plan_id)


def skip_step(app, job, following, message):
    app._verified_organization(job.plan_id)
    return advance_step(job, following, message)


def advance_step(job, following, note=None):
    body = replace(job.task, step_notes={**(job.task.step_notes or {}), job.step: note}) if note else None
    status = JobStatus.COMPLETED if following == JobStep.DONE else JobStatus.READY
    return Transition(status, following, job.plan_id, body=body)


def plex_skip_note(skipped, action):
    if skipped:
        return {"code": "plex_skipped", "libraries": list(skipped), "action": action}


class RollbackStep:
    def run(self, app, job):
        try:
            plan = app.executor.rollback(job.plan_id, job_id=job.id, resume=True)
        except (AgentError, OSError) as exc:
            move = next_plan_step(app, job, app.store.plan(job.plan_id), blocked=str(exc))
            return replace(move, failure_code=job_failure_code(exc))
        return next_plan_step(app, job, plan)


def scrape_deadline(settings, started):
    return started + settings.get("pending_wait_minutes", TMM_PENDING_MINUTES) * 60


class ScrapeStep:
    def run(self, app, job):
        if app.config.metadata_mode == "off":
            return skip_step(app, job, JobStep.REFRESH, {"code": "metadata_off"})
        settings = app.config.data.get("tmm", {})
        if app.config.metadata_mode == "tmm" and not any(settings.get(k) for k in ("url", "url_env", "executable")):
            return skip_step(app, job, JobStep.REFRESH, {"code": "no_tmm"})
        started = job.scrape_wait_since if job.scrape_wait_since is not None else time.time()
        deadline = scrape_deadline(settings, started)
        scraped = app._scrape_media(job.plan_id, job.id, wait_deadline=deadline)
        if scraped.get("wait_expired"):
            return Transition(JobStatus.NEEDS_INPUT, JobStep.SCRAPE, job.plan_id, ErrorCode.SCRAPE_UNRESOLVED,
                              error_details=scraped["details"])
        if scraped.get("waiting"):
            return Transition(JobStatus.WAITING_EVENT, JobStep.SCRAPE, job.plan_id, ErrorCode.TMM_PENDING,
                              delay=max(0, min(15, max(deadline, scraped.get("settle_until", deadline)) - time.time())),
                              attempts=job.attempts,
                              error_details={"scrape_wait_since": started})
        if not scraped["verified"]:
            code = ErrorCode.SCRAPE_UNRESOLVED if scraped.get("exhausted") else ErrorCode.SCRAPE_FAILED
            if details := scraped.get("details"):
                raise AgentError(code, details["message"], details=details)
            message = SETTINGS_CATALOG["jobExplanations"]["tmm_missing_metadata"][0]
            if scraped.get("exhausted"):
                missing = scraped["missing"][:5]
                message += " " + ", ".join(missing) if language() == "en" else "、".join(missing)
            raise AgentError(code, message, details={"hint": "tmm_missing_metadata"})
        if scraped.get("language_mismatches"):
            app.store.remember(f"warnings:{job.id}", [
                {"code": "metadata_language", "library_language": app.config.language, **entry}
                for entry in scraped["language_mismatches"]])
        return Transition(JobStatus.READY, JobStep.REFRESH, job.plan_id)


class RefreshStep:
    def run(self, app, job):
        settings = app.config.data.get("plex", {})
        if not (settings.get("url") or settings.get("url_env")):
            return skip_step(app, job, JobStep.VERIFY, {"code": "no_plex_refresh"})
        result = app.refresh_library(job.plan_id)
        if result["requested"]:
            app.confirm_plex_path()
        return advance_step(job, JobStep.VERIFY, plex_skip_note(result["skipped"], "refresh"))


class VerifyStep:
    def run(self, app, job):
        settings = app.config.data.get("plex", {})
        if not (settings.get("url") or settings.get("url_env")):
            return skip_step(app, job, JobStep.DONE, {"code": "no_plex_verify"})
        result = app.verify_library(job.plan_id)
        if result.get("confirmed"):
            app.remember_plex_matches(result["confirmed"])
        if result.get("pending_sections"):
            raise AgentError(ErrorCode.PLEX_PENDING, msg("fs_plex_folders"),
                             details={"hint": "plex_locations_pending"})
        if result["missing"]:
            raise AgentError(ErrorCode.PLEX_PENDING, msg("fs_plex_index"))
        return advance_step(job, JobStep.DONE, plex_skip_note(result["skipped"], "verify"))


STEPS = {
    JobStep.DOWNLOAD: DownloadStep(),
    JobStep.DOWNLOAD_WAIT: DownloadStep(),
    JobStep.ADDED_WAIT: AddedDownloadStep(),
    JobStep.PLAN: PlanStep(),
    JobStep.APPLY: ApplyStep(),
    JobStep.ROLLBACK: RollbackStep(),
    JobStep.SCRAPE: ScrapeStep(),
    JobStep.REFRESH: RefreshStep(),
    JobStep.VERIFY: VerifyStep(),
}


@dataclass(frozen=True)
class RetryRule:
    limit: int | None = None
    preserve_attempts: bool = False
    fixed_delay: int | None = None


TRANSIENT = RetryRule(limit=8)
RETRY = {
    (None, ErrorCode.REMOTE_QUOTA): RetryRule(preserve_attempts=True, fixed_delay=1800),
    (None, ErrorCode.STORAGE_UNAVAILABLE): RetryRule(),
    (None, ErrorCode.REMOTE_UNAVAILABLE): TRANSIENT,
    (None, ErrorCode.REMOTE_ERROR): TRANSIENT,
    (None, ErrorCode.BACKEND_WAITING): TRANSIENT,
    (None, ErrorCode.PLEX_PENDING): TRANSIENT,
    (None, ErrorCode.DOWNLOAD_CHANGED): TRANSIENT,
    (None, ErrorCode.SCRAPE_FAILED): TRANSIENT,
    (None, ErrorCode.CONFIGURATION_CHANGED): TRANSIENT,
    (None, ErrorCode.BUSY): TRANSIENT,
    (None, ErrorCode.IO_ERROR): TRANSIENT,
    (JobStep.PLAN, ErrorCode.DECISION_BUDGET): RetryRule(limit=2),
    (JobStep.PLAN, ErrorCode.INVALID_DECISION): RetryRule(limit=2),
}

AFTER_FAILURE = {
    (JobStep.PLAN, ErrorCode.DECISION_BUDGET): (JobStatus.NEEDS_INPUT, JobStep.PLAN, False),
    (JobStep.PLAN, ErrorCode.INVALID_DECISION): (JobStatus.NEEDS_INPUT, JobStep.PLAN, False),
    (JobStep.PLAN, ErrorCode.INVALID_MAPPING): (JobStatus.NEEDS_INPUT, JobStep.PLAN, False),
    (JobStep.APPLY, ErrorCode.PERMISSION_DENIED): (JobStatus.NEEDS_APPROVAL, JobStep.APPLY, False),
    (JobStep.SCRAPE, ErrorCode.SCRAPE_FAILED): (JobStatus.NEEDS_INPUT, JobStep.SCRAPE, True),
    (JobStep.SCRAPE, ErrorCode.SCRAPE_UNRESOLVED): (JobStatus.NEEDS_INPUT, JobStep.SCRAPE, True),
}


PLAN_ERRORS = {ErrorCode.HARDLINK_CROSS_MOUNT, ErrorCode.SOURCE_CHANGED, ErrorCode.TARGET_CONFLICT,
               ErrorCode.DUPLICATE_MEDIA, ErrorCode.POLICY_CHANGED, ErrorCode.PLAN_CHANGED}


def failed_step(job, exc, app):
    code = getattr(exc, "code", ErrorCode.IO_ERROR if isinstance(exc, OSError) else ErrorCode.INVALID_DATA)
    error = str(exc) if isinstance(exc, (ModelAuthenticationError, SourceOwned)) else code
    attempts = job.attempts + 1
    delay = min(300, 2 ** min(attempts, 8))
    if job.plan_id and job.step == JobStep.APPLY:
        plan = app.store.plan(job.plan_id)
        if code in PLAN_ERRORS or plan["status"] != "ready":
            recovery = next_plan_step(app, job, plan, blocked=str(exc))
            return replace(recovery, attempts=attempts, failure_code=code)
    details = getattr(exc, "details", None)
    retry = RETRY.get((job.step, code), RETRY.get((None, code)))
    if retry and job.step == JobStep.VERIFY:
        if attempts >= TRANSIENT.limit:
            return Transition(JobStatus.NEEDS_INPUT, job.step, job.plan_id, error, attempts=attempts, error_details=details)
        return Transition(JobStatus.WAITING_EVENT, job.step, job.plan_id, error, retry.fixed_delay or delay,
                          attempts, error_details=details)
    plan_id = None if job.step == JobStep.PLAN and (details or {}).get("recognition_failed") else job.plan_id
    if retry and (retry.limit is None or attempts < retry.limit):
        delay = retry.fixed_delay or delay
        if job.step == JobStep.SCRAPE and job.scrape_wait_since is not None and app.config.metadata_mode == "tmm":
            remaining = scrape_deadline(app.config.data.get("tmm", {}), job.scrape_wait_since) - time.time()
            details = {**(details or {}), "scrape_wait_since": job.scrape_wait_since}
            if remaining <= 0:
                return Transition(JobStatus.NEEDS_INPUT, job.step, plan_id, error, attempts=attempts,
                                  error_details={**details, "wait_expired": True})
            delay = min(delay, remaining)
        return Transition(JobStatus.WAITING_EVENT, job.step, plan_id, error, delay,
                          job.attempts if retry.preserve_attempts else attempts, error_details=details)
    status, step, keep_message = AFTER_FAILURE.get((job.step, code), (JobStatus.FAILED, job.step, False))
    return Transition(status, step, plan_id, str(exc) if keep_message else error, delay, attempts, error_details=details)
