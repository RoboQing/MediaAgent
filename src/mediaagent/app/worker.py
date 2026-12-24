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

from ..i18n import msg
from .explanations import display_job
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
        errors, result, signals = [], {}, set()
        # If admission is busy, use the last snapshot to enumerate work. Each unit
        # checks the current configuration again before it can run.
        with collect_busy(errors, event="refresh"):
            self.reload_setup()
        if self.config.mode != "consult":
            automation = self.config.automation
            if automation.sync_downloads:
                result["sync"] = self._sync(scheduled=True)
                signals.update(self.sync_health_signals(result["sync"]))
            for source in automation.scan_sources:
                try:
                    with self.work_unit():
                        if self.config.mode != "consult" and source in self.config.automation.scan_sources:
                            self._scan(source, True, "file_changed", errors)
                except (AgentError, OSError) as exc:
                    errors.append({"source": source, "code": getattr(exc, "code", "io_error")})
                    signals.update(self.health_signals(errors[-1]["code"], source=source))
            if automation.schedules:
                try:
                    result["scheduled"] = self.run_scheduled_scans(errors, signals=signals)
                except (AgentError, OSError) as exc:
                    errors.append({"event": "scheduled", "code": getattr(exc, "code", "io_error")})
            try:
                result["jobs"] = self._tick(errors, signals)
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
        config, _ = self._health_config(loaded=True)
        if config:
            self.check_health_due(signals, startup=not self._worker_started, config=config)
            self._worker_started = True
        return result

    def _step(self, job):
        details = {"scrape_wait_since": job.scrape_wait_since} if job.scrape_wait_since is not None else None
        Transition(JobStatus.RUNNING, job.step, job.plan_id, attempts=job.attempts, error_details=details).save(self.store, job.id)
        handler = STEPS.get(job.step)
        if handler is None:
            raise AgentError(ErrorCode.INVALID_STATE, msg("app_task_step", step=job.step))
        move = handler.run(self, job)
        move.save(self.store, job.id)
        return move

    @capability('mutate', web=False)
    def tick(self):
        signals = set()
        try:
            return self._tick(None, signals)
        finally:
            self.check_health_due(signals, periodic=False)

    def _tick(self, errors, signals):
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
                    move = self._step(job)
                    if move and move.failure_code:
                        signals.update(self.health_signals(move.failure_code, job=replace(job, task=move.body or job.task)))
                except (AgentError, OSError, ValueError, KeyError, TypeError, ParseError) as exc:
                    # Apply recovery may replace the original code with a human-readable message.
                    signals.update(self.job_health_signals(job, exc))
                    failed_step(job, exc, self).save(self.store, job.id)
                    results.append(display_job(self.store.job(job_id)))
                    continue
                results.append(display_job(self.store.job(job_id)))
        with collect_busy(errors, event="scrape_test"):
            self.run_queued_scrape_tests()
        return results
