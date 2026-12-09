"""Task policies, operator goals and chat, job status, and approval, cancel and resume of jobs.

Relies on Service attributes: config and store, plus bounds() from ConfigurationService, refs(), _plan() and
_skip_existing() from PlanningService, scan() and _download_current() from DownloadService and validate_plan(),
apply_plan() and _reset_scrape() from LibraryService. The worker round and the job tick live in worker.py.
"""

from dataclasses import replace
import hashlib
import json
from ..capabilities import REFS, capability
from .chat import chat, get_chat_turn
from .chat_context import active_turn
from ..config import APPROVALS, EXECUTIONS, AgentError
from ..config.file_service import CALL_AUDIENCE
from ..domain import Job, JobStatus, JobStep, MediaRef, TaskPayload, TaskPolicy
from ..library.files import fingerprint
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
        approval = approval or (rule and rule.approval) or automation.default_approval
        # Without an explicit choice a task only previews. Jobs stored before task policies existed
        # resolve as "legacy" and keep the apply behaviour they were created with.
        execution = execution or (rule and rule.execution) or automation.default_execution(trigger)
        return TaskPolicy(approval, execution, trigger)

    def _job_policy(self, job):
        return job.task.policy or self._task_policy("legacy")

    def _resolved_job(self, row):
        return {**row, "resolved_policy": self._job_policy(Job.from_record(row)).record()}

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

    def _review_context(self, job):
        if job["plan"]:
            return job["plan"], job["body"].get("files")
        refs = list(job["body"].get("files") or self.scan())
        # Older jobs may have neither a plan nor pinned sources. Include the exact
        # indexed evidence in their revision, with no numeric round trip through JS.
        for index, ref in enumerate(refs):
            if "fingerprint" not in ref:
                path = self.files.file(self.files.root(ref["root"]), ref["path"])
                refs[index] = {**ref, "fingerprint": fingerprint(path.stat())}
        version = hashlib.sha256(encode([job["id"], job["updated"], refs]).encode()).hexdigest()
        return version, refs

    @capability('read', audiences=('mcp', 'chat'))
    def get_job_status(self, job_id: str, review: bool = False):
        job = self.store.job(job_id)
        if review and job["status"] in {"NEEDS_APPROVAL", "NEEDS_INPUT"} and job["step"] in {"plan", "apply"}:
            try:
                version, refs = self._review_context(job)
                job["review_version"] = version
                if not job["body"].get("files"):
                    job["review_files"] = refs or self.scan()
            except (AgentError, OSError) as exc:
                job["review_error"] = str(exc)
        if review and job["status"] == "NEEDS_INPUT" and job["step"] == "plan":
            job["reviewed_files"] = [{"root": root, "path": path, "fingerprint": fingerprint, "identity": identity}
                                     for key, identity in (self.store.recall(f"review:{job_id}") or {}).items()
                                     for root, path, fingerprint in [json.loads(key)] if identity != "needs_review"]
        decision = self.store.recall(f"decision:{job_id}")
        if decision:
            job["decision"] = decision
        warnings = self.store.recall(f"warnings:{job_id}")
        if warnings:
            job["warnings"] = warnings
        return self._resolved_job(job)

    @capability('read', audiences=('mcp',), status={"enum": list(JobStatus)})
    def list_jobs(self, limit: int = 100, offset: int = 0, status: str | None = None):
        self.bounds(limit, offset)
        return [self._resolved_job(row) for row in self.store.jobs(limit=limit, offset=offset, status=status)]

    @capability('read', audiences=('mcp',))
    def list_pending_approvals(self, limit: int = 100, offset: int = 0):
        self.bounds(limit, offset)
        return [self._resolved_job(row) for row in self.store.jobs(pending=True, limit=limit, offset=offset)]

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
    def resume_task(self, job_id: str, mappings: list[dict] | None = None, approve: bool = False,
                    expected_plan_id: str | None = None):
        return self._resume(job_id, mappings, approve, expected_plan_id=expected_plan_id)

    def _resume(self, job_id, mappings=None, approve=False, pending_only=False, expected_plan_id=None):
        """pending_only refuses jobs that left NEEDS_APPROVAL, checked under the same lock as the approval.
        resume_task keeps its v0.1.0 behaviour of retrying failed or waiting jobs."""
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot resume jobs")
        with self.store.lock("worker"):
            row = self.store.job(job_id)
            job = Job.from_record(row)
            refs = None
            if mappings is not None and (expected_plan_id is not None or CALL_AUDIENCE.get() == "web"):
                version, refs = self._review_context(row)
                if expected_plan_id != version:
                    raise AgentError("plan_changed", "Review the current source files before submitting mappings")
            elif approve and (expected_plan_id is not None or CALL_AUDIENCE.get() == "web"):
                if not expected_plan_id or job.plan_id != expected_plan_id:
                    raise AgentError("plan_changed", f"Review the current plan: {job.plan_id}")
                pending_only = True
            if pending_only and job.status != JobStatus.NEEDS_APPROVAL:
                raise AgentError("invalid_state", "Job is not waiting for approval")
            if job.status in {JobStatus.COMPLETED, JobStatus.CANCELLED, JobStatus.DRY_RUN}:
                raise AgentError("invalid_state", "Job is terminal")
            if mappings is not None:
                with self.store.lock("execution"):
                    self._revise_plan(job, mappings, refs)
                return self.store.job(job_id)
            if job.status == JobStatus.NEEDS_APPROVAL:
                if approve is not True:
                    return self.store.job(job_id)
                if job.step == JobStep.APPLY:
                    try:
                        self._check_plan_policy(job.plan_id)
                    except AgentError as exc:
                        self.store.job_update(job_id, job.status, job.step, job.plan_id, str(exc))
                        raise
                    try:
                        if self._job_policy(job).execution == "dry_run":
                            self.validate_plan(job.plan_id)
                            self.store.job_update(job_id, JobStatus.DRY_RUN, JobStep.DONE, job.plan_id)
                            return self.store.job(job_id)
                        self._download_current(job)
                        self.executor.apply(job.plan_id, job_id=job.id)
                    except AgentError as exc:
                        if exc.code not in {"duplicate_media", "target_conflict", "source_changed"}:
                            raise
                        self.store.job_update(job_id, JobStatus.NEEDS_INPUT, JobStep.PLAN, job.plan_id, str(exc))
                        return self.store.job(job_id)
                    self.store.job_update(job_id, JobStatus.READY, JobStep.SCRAPE, job.plan_id)
            elif job.status != JobStatus.COMPLETED:
                if job.step == JobStep.SCRAPE and job.plan_id:
                    self._reset_scrape(job.plan_id)  # an operator retry gets fresh TMM submissions
                self.store.job_update(job_id, JobStatus.READY, job.step, job.plan_id)
        return self.store.job(job_id)

    def _revise_plan(self, job, mappings, refs=None):
        if (job.status, job.step) not in {(JobStatus.NEEDS_INPUT, JobStep.PLAN),
                                          (JobStatus.NEEDS_APPROVAL, JobStep.APPLY)}:
            raise AgentError("invalid_state", "Only jobs waiting for mappings or plan approval can be edited")
        self.executor.check_configuration()
        refs = refs or job.task.refs() or self.scan()
        self._download_current(job)
        if job.plan_id:
            old = self.get_plan(job.plan_id)
            if old["status"] != "ready":
                raise AgentError("invalid_state", "The plan is no longer awaiting approval")
            if old["policy"] != self.config.policy_version:
                raise AgentError("policy_changed", "Plan policy has changed")
            # Preserve verified identities outside the edit. The planner checks them with TMDB again.
            positions = {(ref["root"], ref["path"]): index for index, ref in enumerate(refs)}
            edited = [row.get("index") for row in mappings if isinstance(row, dict)]
            unchanged = []
            for item in [*old["items"], *old.get("notes", {}).get("skipped_items", [])]:
                index = positions.get((item["root"], item["source"]))
                if index is not None:
                    refs[index] = {**refs[index], "fingerprint": item["fingerprint"]}
                if index is not None and index not in edited and item.get("tmdb_id"):
                    unchanged.append({"index": index, **{key: item[key] for key in
                                      ("type", "tmdb_id", "season", "episodes", "edition") if key in item}})
            for item in old.get("notes", {}).get("skipped_sources", []):
                index = positions.get((item["root"], item["path"]))
                if index is not None and (index not in edited or "fingerprint" in item):
                    refs[index] = {**refs[index], "fingerprint": item.get("fingerprint")}
                if index is not None and index not in edited:
                    unchanged.append({"index": index, "ignore": True})
            mappings = [*mappings, *unchanged]
        plan = self._job_plan(job, refs, mappings)
        if "id" in plan or plan["status"] == "ignored":
            self.store.remember_many([], forget=[f"review:{job.id}"])
        if plan["status"] == "ignored":
            self.store.job_update(job.id, JobStatus.COMPLETED, JobStep.DONE, None)
        elif plan["status"] == "needs_input":
            self.store.job_update(job.id, JobStatus.NEEDS_INPUT, JobStep.PLAN, plan.get("id"),
                                  plan.get("question") or f"Unresolved video indices: {plan['unresolved']}",
                                  body=replace(job.task, files=tuple(map(MediaRef.from_record, refs))))
        else:
            self.store.job_update(job.id, JobStatus.NEEDS_APPROVAL, JobStep.APPLY, plan["id"])

    @capability('mutate', job_ids={"minItems": 1})
    def approve_jobs(self, job_ids: list[str], expected_plan_ids: dict[str, str] | None = None):
        """Approve jobs waiting for approval one by one. Each entry is the job or its own error."""
        results = []
        if expected_plan_ids is not None and (set(expected_plan_ids) != set(job_ids) or
                not all(isinstance(plan, str) and plan for plan in expected_plan_ids.values())):
            raise AgentError("invalid_arguments", "Provide one reviewed plan ID for every selected job")
        for job_id in job_ids:
            try:
                results.append(self._resume(job_id, approve=True, pending_only=True,
                                            expected_plan_id=(expected_plan_ids or {}).get(job_id)))
            except (AgentError, OSError) as exc:
                results.append({"id": job_id, "error": {"code": getattr(exc, "code", "io_error"), "message": str(exc)}})
        return results
