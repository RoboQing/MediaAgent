from dataclasses import dataclass, replace
import time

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

    def save(self, store, job_id, *, audit_event=None):
        store.job_update(job_id, self.status, self.step, self.plan_id, self.error, self.delay, self.attempts,
                         body=self.body, error_details=self.error_details, audit_event=audit_event)


class DownloadStep:
    def run(self, app, job):
        return app._download_step(job)


class AddedDownloadStep:
    def run(self, app, job):
        pending = job.task.added
        current = app.inspect_download(pending["instance"], pending["hash"])
        if current and current["added_on"] == pending["added_on"]:
            app.store.job_files(job.id, replace(job.task, download=current,
                                                files=tuple(map(MediaRef.from_record, current["files"]))))
            return Transition(JobStatus.READY, JobStep.PLAN, None)
        if time.time() - job.created >= 168 * 3600:
            raise AgentError(ErrorCode.DOWNLOAD_TIMEOUT, "Timed out waiting for discovered torrent")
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
            refs = app._plan_refs(refs, previous)
            app._restore_plan_review(job.id, previous)
        app._download_current(job)
        if not refs and not job.plan_id:
            refs = app.scan()
        if not refs:
            raise AgentError(ErrorCode.EMPTY_COLLECTION, "No media files discovered")
        if not job.task.files:
            app.store.job_files(job.id, replace(job.task, files=tuple(map(MediaRef.from_record, refs))))
        plan = app._job_plan(job, refs)
        task = replace(job.task, files=tuple(map(MediaRef.from_record, refs)))
        if plan["status"] == "ignored":
            return Transition(JobStatus.COMPLETED, JobStep.DONE, None, body=task)
        if plan["status"] == "waiting":
            raise AgentError(ErrorCode.BACKEND_WAITING, "Backend requested another review", details={"recognition_failed": True})
        if plan["status"] == "needs_input":
            question = plan.get("question") or "还有文件需要确认识别结果，请在任务详情中逐个确认。"
            return Transition(JobStatus.NEEDS_INPUT, JobStep.PLAN, plan.get("id"), question,
                              body=task)
        return replace(next_plan_step(app, job, plan), body=task)


def holder_ended(app, job_id):
    try:
        status = app.store.job(job_id)["status"]
    except AgentError:
        return True
    return status in {JobStatus.CANCELLED, JobStatus.FAILED, JobStatus.COMPLETED, JobStatus.DRY_RUN}


def plan_in_progress_message(owner):
    who = f"任务 {owner}" if owner else "其他执行操作"
    return f"{who} 正在处理这些文件。请在原整理方案执行或撤回后重试。"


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
        blocked = "整理策略已变化。请恢复原配置后重试，或在任务历史中撤回已创建的链接。"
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
    if partial and retry and job.status != JobStatus.NEEDS_APPROVAL:
        return Transition(JobStatus.READY, JobStep.APPLY, plan_id)
    if job.status == JobStatus.NEEDS_APPROVAL:
        return Transition(JobStatus.NEEDS_APPROVAL, JobStep.APPLY, plan_id)
    status = execution_status(app.config.mode, policy)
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
        if policy.approval != "auto" or policy.execution != "apply":
            raise AgentError(ErrorCode.PERMISSION_DENIED, "Job requires explicit approval")
        if job.task.policy is None and app.config.mode == "consult":
            raise AgentError(ErrorCode.PERMISSION_DENIED, "Consult mode prohibits execution")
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
    names = "、".join({"movie": "影片库", "tv": "剧集库"}.get(kind, kind) for kind in skipped)
    if names:
        return f"未配置 Plex {names}，已跳过对应文件的{action}"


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
        settings = app.config.data.get("tmm", {})
        if not (settings.get("url") or settings.get("url_env") or settings.get("executable")):
            return skip_step(app, job, JobStep.REFRESH, "未配置 TMM，已跳过刮削")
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
                message += "、".join(scraped["missing"][:5])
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
            return skip_step(app, job, JobStep.VERIFY, "未配置 Plex，已跳过媒体库刷新")
        result = app.refresh_library(job.plan_id)
        if result["requested"]:
            app.confirm_plex_path()
        return advance_step(job, JobStep.VERIFY, plex_skip_note(result["skipped"], "媒体库刷新"))


class VerifyStep:
    def run(self, app, job):
        settings = app.config.data.get("plex", {})
        if not (settings.get("url") or settings.get("url_env")):
            return skip_step(app, job, JobStep.DONE, "未配置 Plex，已跳过收录核验")
        result = app.verify_library(job.plan_id)
        if result.get("confirmed"):
            app.remember_plex_matches(result["confirmed"])
        if result.get("pending_sections"):
            raise AgentError(ErrorCode.PLEX_PENDING, "Plex has not supplied the selected section folders",
                             details={"hint": "plex_locations_pending"})
        if result["missing"]:
            raise AgentError(ErrorCode.PLEX_PENDING, "Plex has not indexed all matching paths")
        return advance_step(job, JobStep.DONE, plex_skip_note(result["skipped"], "收录核验"))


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
            return replace(recovery, attempts=attempts)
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
        if job.step == JobStep.SCRAPE and job.scrape_wait_since is not None:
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
