"""The resident worker: one serve round (download sync, scans, scheduled scans) and the job tick.

The serve loop in the CLI only keeps the interval and the log; each round calls run_worker_once.

Relies on Service attributes: config and store, plus reload_setup() from ConfigurationService, sync(),
scan() and run_scheduled_scans() from DownloadService, and the job step handlers in job_steps, which call
the planning, library and download services.
"""

from xml.etree.ElementTree import ParseError

from ..capabilities import capability
from ..config import AgentError
from ..domain import Job, JobStatus
from ..errors import ErrorCode
from .uploads import cleanup_uploads
from ..jobs.job_steps import STEPS, Transition, failed_step


class WorkerService:
    """Rounds of the resident worker and the steps of due jobs."""

    @capability('mutate', web=False)
    def run_worker_once(self):
        """Run one round of the resident worker: download sync, source scans, scheduled scans and due jobs.

        Failures of a single source or of the scheduled scans are collected so the next round still runs.
        """
        errors, result = [], {}
        if self.config.mode != "consult":
            automation = self.config.automation
            if automation.sync_downloads:
                result["sync"] = self.sync()
            for source in automation.scan_sources:
                try:
                    self.scan(source, enqueue=True)
                except (AgentError, OSError) as exc:
                    errors.append({"source": source, "code": getattr(exc, "code", "io_error")})
            if automation.schedules:
                try:
                    result["scheduled"] = self.run_scheduled_scans()
                except (AgentError, OSError) as exc:
                    errors.append({"event": "scheduled", "code": getattr(exc, "code", "io_error")})
            try:
                result["jobs"] = self.tick()
            except AgentError as exc:
                if exc.code != "busy":
                    raise
                errors.append({"code": "busy"})
        try:
            cleanup_uploads(self)
        except (AgentError, OSError) as exc:
            errors.append({"event": "uploads", "code": getattr(exc, "code", "io_error")})
        result["errors"] = errors
        return result

    def _step(self, job):
        Transition(JobStatus.RUNNING, job.step, job.plan_id, attempts=job.attempts).save(self.store, job.id)
        handler = STEPS.get(job.step)
        if handler is None:
            raise AgentError(ErrorCode.INVALID_STATE, f"Job step cannot be run: {job.step}")
        handler.run(self, job).save(self.store, job.id)

    @capability('mutate', web=False)
    def tick(self):
        with self.store.lock("worker"):
            self.reload_setup()
            results = []
            for job_id in self.store.due():
                job = Job.from_record(self.store.job(job_id))
                try:
                    self._step(job)
                except (AgentError, OSError, ValueError, KeyError, TypeError, ParseError) as exc:
                    failed_step(job, exc).save(self.store, job.id)
                results.append(self.store.job(job_id))
            return results
