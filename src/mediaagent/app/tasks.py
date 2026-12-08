"""Task policies, operator goals and chat, job status, and approval, cancel and resume of jobs.

Relies on Service attributes: config and store, plus bounds() from ConfigurationService, refs(), _plan() and
_skip_existing() from PlanningService, scan() and _download_current() from DownloadService and validate_plan(),
apply_plan() and _reset_scrape() from LibraryService. The worker round and the job tick live in worker.py.
"""

import hashlib
from ..capabilities import REFS, capability
from .chat import chat, get_chat_turn
from .chat_context import active_turn
from ..config import APPROVALS, EXECUTIONS, AgentError
from ..domain import Job, JobStatus, JobStep, MediaRef, TaskPayload, TaskPolicy
from ..store.store import encode


class TaskService:
    """Task admission, policy, scheduling, and operator actions."""

    def _task_policy(self, trigger, approval=None, execution=None, attributes=None):
        """Explicit choice, then the first matching trigger rule, then the automation defaults."""
        automation = self.config.automation
        for field, value, allowed in (("approval", approval, APPROVALS), ("execution", execution, EXECUTIONS)):
            if value is not None and value not in allowed:
                raise AgentError("invalid_arguments", f"Unknown task {field}: {value}")
        rule = automation.rule(trigger, attributes or {})
        approval = approval or (rule and rule.approval) or automation.approval or (
            "auto" if self.config.mode in {"managed", "autonomous"} else "manual")
        # Without an explicit choice a task only previews. Jobs stored before task policies existed
        # resolve as "legacy" and keep the apply behaviour they were created with.
        execution = execution or (rule and rule.execution) or automation.execution or (
            "apply" if trigger == "legacy" else "dry_run")
        return TaskPolicy(approval, execution, trigger)

    def _job_policy(self, job):
        return job.task.policy or self._task_policy("legacy")

    def _goal_task_policy(self, trigger, approval, execution):
        policy = self._task_policy(trigger, approval, execution)
        if self.config.mode != "plan" and policy.approval == "auto" and policy.execution == "apply":
            if policy != self._task_policy(trigger):
                self.config.require("auto_execute_tasks")
        return policy

    @capability('propose', audiences=('mcp',), files=REFS, approval={"enum": ["manual", "auto"]}, execution={"enum": ["apply", "dry_run"]})
    def submit_goal(self, goal: str, files: list[dict] | None = None,
                    approval: str | None = None, execution: str | None = None):
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot enqueue jobs")
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 2000:
            raise AgentError("invalid_arguments", "Provide a goal of 1–2000 characters")
        refs = self.refs(files) if files else []
        policy = self._goal_task_policy("manual", approval, execution)
        return self.store.enqueue(goal, TaskPayload(tuple(map(MediaRef.from_record, refs)), policy))

    @capability('propose', audiences=('mcp',), files=REFS, execution={"enum": ["dry_run", "apply"]})
    def chat(self, message: str, session: str | None = None, turn: str | None = None,
             files: list[dict] | None = None, execution: str = "dry_run"):
        return chat(self, message, session or None, turn or None, files, execution)

    @capability("propose", files=REFS, execution={"enum": ["dry_run", "apply"]})
    def start_chat(self, message: str, session: str | None = None, files: list[dict] | None = None,
                   execution: str = "dry_run", turn: str | None = None):
        return chat(self, message, session, turn, files, execution, background=True)

    @capability("read", after={"minimum": 0})
    def get_chat_turn(self, session: str, turn: str, after: int = 0):
        return get_chat_turn(self, session, turn, after)

    @capability("propose", audiences=("chat",), files=REFS)
    def submit_organization(self, files: list[dict]):
        turn = active_turn()
        job = self.queue_chat_organization(turn.message, files, turn.execution, turn.key)
        return {field: job[field] for field in ("id", "status", "step")}

    def queue_chat_organization(self, goal, files, execution, key):
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot enqueue jobs")
        refs = sorted(self.refs(files), key=lambda ref: (ref["root"], ref["path"]))
        policy = self._task_policy("manual", "manual" if execution == "apply" else "auto", execution)
        digest = hashlib.sha256(encode(refs).encode()).hexdigest()
        return self.store.enqueue(goal, TaskPayload(tuple(map(MediaRef.from_record, refs)), policy), f"{key}:{digest}")

    @capability('read', audiences=('mcp', 'chat'))
    def get_job_status(self, job_id: str):
        job = self.store.job(job_id)
        decision = self.store.recall(f"decision:{job_id}")
        if decision:
            job["decision"] = decision
        warnings = self.store.recall(f"warnings:{job_id}")
        if warnings:
            job["warnings"] = warnings
        return job

    @capability('read', audiences=('mcp',))
    def list_jobs(self, limit: int = 100, offset: int = 0):
        self.bounds(limit, offset)
        return self.store.jobs(limit=limit, offset=offset)

    @capability('read', audiences=('mcp',))
    def list_pending_approvals(self, limit: int = 100, offset: int = 0):
        self.bounds(limit, offset)
        return self.store.jobs(pending=True, limit=limit, offset=offset)

    @capability('mutate', audiences=('mcp',))
    def cancel_task(self, job_id: str):
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot cancel jobs")
        with self.store.lock("worker"):
            job = Job.from_record(self.store.job(job_id))
            if job.status in {JobStatus.COMPLETED, JobStatus.DRY_RUN}:
                raise AgentError("invalid_state", "Completed job cannot be cancelled")
            self.store.job_update(job_id, JobStatus.CANCELLED, job.step, job.plan_id)
        return self.store.job(job_id)

    @capability('mutate')
    def resume_task(self, job_id: str, mappings: list[dict] | None = None, approve: bool = False):
        return self._resume(job_id, mappings, approve)

    def _resume(self, job_id, mappings=None, approve=False, pending_only=False):
        """pending_only refuses jobs that left NEEDS_APPROVAL, checked under the same lock as the approval.
        resume_task keeps its v0.1.0 behaviour of retrying failed or waiting jobs."""
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot resume jobs")
        with self.store.lock("worker"):
            job = Job.from_record(self.store.job(job_id))
            if pending_only and job.status != JobStatus.NEEDS_APPROVAL:
                raise AgentError("invalid_state", "Job is not waiting for approval")
            if job.status in {JobStatus.COMPLETED, JobStatus.CANCELLED, JobStatus.DRY_RUN}:
                raise AgentError("invalid_state", "Job is terminal")
            if mappings is not None:
                if job.step != JobStep.PLAN:
                    raise AgentError("invalid_state", "Mappings can only be changed during planning")
                refs = job.task.refs() or self.scan()
                plan = self._plan(refs, mappings, job.goal, job_id, remember=True)
                if plan["status"] == "ignored":
                    self.store.job_update(job_id, JobStatus.COMPLETED, JobStep.DONE, None)
                else:
                    if "id" not in plan:
                        raise AgentError("invalid_mapping", "Some files still require a mapping")
                    try:
                        plan = self._skip_existing(plan)
                    except AgentError as exc:
                        if exc.code not in {"target_conflict", "duplicate_media"}:
                            raise
                        self.store.job_update(job_id, JobStatus.NEEDS_INPUT, JobStep.PLAN, plan["id"], str(exc))
                    else:
                        self.store.job_update(job_id, JobStatus.NEEDS_APPROVAL, JobStep.APPLY, plan["id"])
                job = Job.from_record(self.store.job(job_id))
            if job.status == JobStatus.NEEDS_APPROVAL:
                if approve is not True:
                    return self.store.job(job_id)
                if job.step == JobStep.APPLY:
                    if self._job_policy(job).execution == "dry_run":
                        self.validate_plan(job.plan_id)
                        self.store.job_update(job_id, JobStatus.DRY_RUN, JobStep.DONE, job.plan_id)
                        return self.store.job(job_id)
                    self._download_current(job)
                    try:
                        self.apply_plan(job.plan_id)
                    except AgentError as exc:
                        if exc.code not in {"duplicate_media", "target_conflict"}:
                            raise
                        self.store.job_update(job_id, JobStatus.NEEDS_INPUT, JobStep.PLAN, job.plan_id, str(exc))
                        return self.store.job(job_id)
                    self.store.job_update(job_id, JobStatus.READY, JobStep.SCRAPE, job.plan_id)
            elif job.status != JobStatus.COMPLETED:
                if job.step == JobStep.SCRAPE and job.plan_id:
                    self._reset_scrape(job.plan_id)  # an operator retry gets fresh TMM submissions
                self.store.job_update(job_id, JobStatus.READY, job.step, job.plan_id)
        return self.store.job(job_id)

    @capability('mutate', job_ids={"minItems": 1})
    def approve_jobs(self, job_ids: list[str]):
        """Approve jobs waiting for approval one by one. Each entry is the job or its own error."""
        results = []
        for job_id in job_ids:
            try:
                results.append(self._resume(job_id, approve=True, pending_only=True))
            except (AgentError, OSError) as exc:
                results.append({"id": job_id, "error": {"code": getattr(exc, "code", "io_error"), "message": str(exc)}})
        return results
