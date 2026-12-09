from dataclasses import dataclass, replace
import time

from ..domain import JobStatus, JobStep, MediaRef, TaskPayload
from ..errors import AgentError, ErrorCode


@dataclass(frozen=True)
class Transition:
    status: JobStatus
    step: JobStep
    plan_id: str | None
    error: str | None = None
    delay: int = 0
    attempts: int = 0
    body: TaskPayload | None = None

    def save(self, store, job_id):
        store.job_update(job_id, self.status, self.step, self.plan_id, self.error, self.delay, self.attempts,
                         body=self.body)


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
        app._download_current(job)
        refs = job.task.refs() or app.scan()
        if not refs:
            raise AgentError(ErrorCode.EMPTY_COLLECTION, "No media files discovered")
        if not job.task.files:
            app.store.job_files(job.id, replace(job.task, files=tuple(map(MediaRef.from_record, refs))))
        plan = app._job_plan(job, refs)
        if plan["status"] == "ignored":
            return Transition(JobStatus.COMPLETED, JobStep.DONE, None)
        if plan["status"] == "waiting":
            raise AgentError(ErrorCode.BACKEND_WAITING, "Backend requested another review")
        if plan["status"] == "needs_input":
            question = plan.get("question") or f"Unresolved video indices: {plan['unresolved']}"
            return Transition(JobStatus.NEEDS_INPUT, JobStep.PLAN, plan.get("id"), question,
                              body=replace(job.task, files=tuple(map(MediaRef.from_record, refs))))
        policy = app._job_policy(job)
        if policy.approval == "auto" and policy.execution == "dry_run":
            return Transition(JobStatus.DRY_RUN, JobStep.DONE, plan["id"])
        status = (JobStatus.READY if policy.approval == "auto" and app.config.mode in {"managed", "autonomous"}
                  else JobStatus.NEEDS_APPROVAL)
        return Transition(status, JobStep.APPLY, plan["id"])


class ApplyStep:
    def run(self, app, job):
        app._download_current(job)
        policy = app._job_policy(job)
        if policy.approval != "auto" or policy.execution != "apply":
            raise AgentError(ErrorCode.PERMISSION_DENIED, "Job requires explicit approval")
        if job.task.policy is None and app.config.mode == "consult":
            raise AgentError(ErrorCode.PERMISSION_DENIED, "Consult mode prohibits execution")
        app.executor.apply(job.plan_id, automatic=True, job_id=job.id)
        return Transition(JobStatus.READY, JobStep.SCRAPE, job.plan_id)


class ScrapeStep:
    def run(self, app, job):
        scraped = app.scrape_media(job.plan_id)
        if scraped.get("waiting"):
            return Transition(JobStatus.WAITING_EVENT, JobStep.SCRAPE, job.plan_id, ErrorCode.TMM_PENDING, delay=15)
        if not scraped["verified"]:
            if scraped.get("exhausted"):
                raise AgentError(ErrorCode.SCRAPE_UNRESOLVED, "TMM did not produce matching metadata for: "
                                 + ", ".join(scraped["missing"][:5]))
            raise AgentError(ErrorCode.SCRAPE_FAILED, "Expected matching TMM NFO files are missing")
        if scraped.get("language_mismatches"):
            app.store.remember(f"warnings:{job.id}", [
                {"code": "metadata_language", "library_language": app.config.language, **entry}
                for entry in scraped["language_mismatches"]])
        return Transition(JobStatus.READY, JobStep.REFRESH, job.plan_id)


class RefreshStep:
    def run(self, app, job):
        app.refresh_library(job.plan_id)
        return Transition(JobStatus.READY, JobStep.VERIFY, job.plan_id)


class VerifyStep:
    def run(self, app, job):
        if not app.verify_library(job.plan_id)["verified"]:
            raise AgentError(ErrorCode.PLEX_PENDING, "Plex has not indexed all matching paths")
        return Transition(JobStatus.COMPLETED, JobStep.DONE, job.plan_id)


STEPS = {
    JobStep.DOWNLOAD: DownloadStep(),
    JobStep.DOWNLOAD_WAIT: DownloadStep(),
    JobStep.ADDED_WAIT: AddedDownloadStep(),
    JobStep.PLAN: PlanStep(),
    JobStep.APPLY: ApplyStep(),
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
    (JobStep.APPLY, ErrorCode.SOURCE_CHANGED): (JobStatus.NEEDS_INPUT, JobStep.PLAN, True),
    (JobStep.APPLY, ErrorCode.DUPLICATE_MEDIA): (JobStatus.NEEDS_INPUT, JobStep.PLAN, True),
    (JobStep.APPLY, ErrorCode.TARGET_CONFLICT): (JobStatus.NEEDS_INPUT, JobStep.PLAN, True),
    (JobStep.APPLY, ErrorCode.PERMISSION_DENIED): (JobStatus.NEEDS_APPROVAL, JobStep.APPLY, False),
    (JobStep.SCRAPE, ErrorCode.SCRAPE_FAILED): (JobStatus.NEEDS_INPUT, JobStep.SCRAPE, True),
    (JobStep.SCRAPE, ErrorCode.SCRAPE_UNRESOLVED): (JobStatus.NEEDS_INPUT, JobStep.SCRAPE, True),
}


def failed_step(job, exc):
    code = getattr(exc, "code", ErrorCode.IO_ERROR if isinstance(exc, OSError) else ErrorCode.INVALID_DATA)
    attempts = job.attempts + 1
    delay = min(300, 2 ** min(attempts, 8))
    retry = RETRY.get((job.step, code), RETRY.get((None, code)))
    if retry and (retry.limit is None or attempts < retry.limit):
        return Transition(JobStatus.WAITING_EVENT, job.step, job.plan_id, code, retry.fixed_delay or delay,
                          job.attempts if retry.preserve_attempts else attempts)
    status, step, keep_message = AFTER_FAILURE.get((job.step, code), (JobStatus.FAILED, job.step, False))
    return Transition(status, step, job.plan_id, str(exc) if keep_message else code, delay, attempts)
