"""The resident worker: one serve round (download sync, scans, scheduled scans) and the job tick.

The serve loop in the CLI only keeps the interval and the log; each round calls run_worker_once.

Relies on Service attributes: config and store, plus reload_setup() from ConfigurationService, sync(),
scan() and run_scheduled_scans() from DownloadService, and the job step handlers in job_steps, which call
the planning, library and download services.
"""

import time
from contextlib import contextmanager
from dataclasses import replace
from xml.etree.ElementTree import ParseError

from ..capabilities import capability
from ..config import AgentError
from ..domain import Job, JobStatus, JobStep
from ..errors import ErrorCode
from .uploads import cleanup_uploads
from ..jobs.job_steps import STEPS, Transition, failed_step


@contextmanager
def collect_busy(errors, **unit):
    try:
        yield
    except AgentError as exc:
        if exc.code != "busy" or errors is None:
            raise
        errors.append({**unit, "code": "busy"})


def schedule_rounds(timer, service, interval, *, goals=False, report=None):
    """Register the resident process's first round and reschedule after each completion."""
    capability = "dispatch_harness_goal" if goals else "run_worker_once"

    def run():
        result = service.invoke(capability, {}, interface="cli")
        if report is not None:
            report(result)
        timer.enter(interval, 1, run)

    timer.enter(0, 1, run)


class WorkerService:
    """Rounds of the resident worker and the steps of due jobs."""

    @capability('mutate', web=False)
    def run_worker_once(self):
        """Run one round of the resident worker: download sync, source scans, scheduled scans and due jobs.

        Failures of a single source or of the scheduled scans are collected so the next round still runs.
        """
        errors, result = [], {}
        # If admission is busy, use the last snapshot to enumerate work. Each unit
        # checks the current configuration again before it can run.
        with collect_busy(errors, event="refresh"):
            self.reload_setup()
        if self.config.mode != "consult":
            automation = self.config.automation
            if automation.sync_downloads:
                result["sync"] = self._sync(scheduled=True)
            for source in automation.scan_sources:
                try:
                    with self.work_unit():
                        if self.config.mode != "consult" and source in self.config.automation.scan_sources:
                            self.scan(source, enqueue=True)
                except (AgentError, OSError) as exc:
                    errors.append({"source": source, "code": getattr(exc, "code", "io_error")})
            if automation.schedules:
                try:
                    result["scheduled"] = self.run_scheduled_scans(errors)
                except (AgentError, OSError) as exc:
                    errors.append({"event": "scheduled", "code": getattr(exc, "code", "io_error")})
            try:
                result["jobs"] = self._tick(errors)
            except AgentError as exc:
                if exc.code != "busy":
                    raise
                errors.append({"code": "busy"})
        try:
            with self.work_unit():
                cleanup_uploads(self)
        except (AgentError, OSError) as exc:
            errors.append({"event": "uploads", "code": getattr(exc, "code", "io_error")})
        result["errors"] = errors
        return result

    def _step(self, job):
        details = {"scrape_wait_since": job.scrape_wait_since} if job.scrape_wait_since is not None else None
        Transition(JobStatus.RUNNING, job.step, job.plan_id, attempts=job.attempts, error_details=details).save(self.store, job.id)
        handler = STEPS.get(job.step)
        if handler is None:
            raise AgentError(ErrorCode.INVALID_STATE, f"Job step cannot be run: {job.step}")
        handler.run(self, job).save(self.store, job.id)

    @capability('mutate', web=False)
    def tick(self):
        return self._tick(None)

    def _tick(self, errors):
        with self.store.lock("worker"):
            due = self.store.due()
        results = []
        for job_id, updated in due:
            with collect_busy(errors, job=job_id), self.work_unit(lock="worker"):
                if self.config.mode == "consult":
                    break
                record = self.store.job(job_id)
                if record["updated"] != updated:
                    continue  # Another worker or the operator advanced this job.
                job = Job.from_record(record)
                if job.step == JobStep.SCRAPE and job.scrape_wait_since is None:
                    job = replace(job, scrape_wait_since=time.time())
                try:
                    self._step(job)
                except (AgentError, OSError, ValueError, KeyError, TypeError, ParseError) as exc:
                    failed_step(job, exc, self).save(self.store, job.id)
                results.append(self.store.job(job_id))
        with collect_busy(errors, event="scrape_test"):
            self.run_queued_scrape_tests()
        return results
