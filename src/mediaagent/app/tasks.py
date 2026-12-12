"""Task policies, operator goals and chat, job status, and approval, cancel and resume of jobs.

Relies on Service attributes: config and store, plus bounds() from ConfigurationService, refs(), _plan() and
_skip_existing() from PlanningService, scan() and _download_current() from DownloadService and validate_plan(),
apply_plan() and _reset_scrape() from LibraryService. The worker round and the job tick live in worker.py.
"""

from dataclasses import replace
import hashlib
import json
from pathlib import Path
from ..capabilities import REFS, capability
from .explanations import SYMLINK_CAUSE, TASK_MESSAGES, explain, failure_explanation, job_problem, job_title, recognition_failed, review_notes, status_text, unresolved_question
from .planning import source_revision
from .secrets import public_diagnostic_path
from .chat import chat, get_chat_turn
from .chat_context import active_turn
from ..config import APPROVALS, EXECUTIONS, AgentError
from ..config.file_service import CALL_AUDIENCE
from ..domain import VIDEO, Job, JobStatus, JobStep, MediaIdentity, MediaRef, TaskPayload, TaskPolicy
from ..jobs.job_steps import Transition, PLAN_ERRORS, PlanStep, advance_step, execution_status, failed_step, next_plan_step
from ..store.store import encode


def can_skip_scrape(job):
    return job.step == JobStep.SCRAPE and job.status in {JobStatus.WAITING_EVENT, JobStatus.NEEDS_INPUT, JobStatus.FAILED}


class TaskService:
    """Task admission, policy, scheduling, and operator actions."""

    def _task_policy(self, trigger, approval=None, execution=None, attributes=None):
        """Explicit choice, then the first matching trigger rule, then the automation defaults."""
        automation = self.config.automation
        for field, value, allowed in (("approval", approval, APPROVALS), ("execution", execution, EXECUTIONS)):
            if value is not None and value not in allowed:
                raise AgentError("invalid_arguments", f"Unknown task {field}: {value}")
        explicit = tuple(key for key, value in (("approval", approval), ("execution", execution)) if value is not None)
        rule = automation.rule(trigger, attributes or {})
        inherited_approval = (rule and rule.approval) or automation.default_approval
        # Without an explicit choice a task only previews. Jobs stored before task policies existed
        # resolve as "legacy" and keep the apply behaviour they were created with.
        inherited_execution = (rule and rule.execution) or automation.default_execution(trigger)
        matchers = {key: attributes[key] for key in ("category", "source", "instance", "tags")
                    if attributes and key in attributes}
        inherited = TaskPolicy(inherited_approval, inherited_execution, trigger, explicit, matchers)
        resolved = replace(inherited, approval=approval or inherited.approval, execution=execution or inherited.execution)
        return replace(resolved, settings_mode=inherited.mode) if resolved.mode != inherited.mode else resolved

    def _regenerated_policy(self, job, files, *, current_settings=False):
        return self._current_task_policy(self._job_policy(job), job.task.download, files[0].root if files else None,
                                         current_settings=current_settings)

    def _current_task_policy(self, policy, download, source, *, current_settings):
        trigger = policy.trigger
        if trigger == "legacy":
            trigger = "download_completed" if download else "manual"
        attributes = policy.attributes
        if attributes is None:
            # Reconstruct the input of the old submission path, not the current file list's origin.
            if trigger in {"download_completed", "download_added"}:
                # v0.3.0 saved category and tags in the completed torrent snapshot.
                attributes = download
            elif source and trigger in {"scheduled", "file_changed"}:
                attributes = {"source": source}
        overrides = {key: getattr(policy, key) for key in policy.explicit if not current_settings}
        return self._task_policy(trigger, attributes=attributes, **overrides)

    def _mode_relation(self, policy, download, source):
        current = self._current_task_policy(policy, download, source, current_settings=True)
        if current.mode == policy.mode:
            return "current"
        if policy.explicit and current.mode == policy.settings_mode:
            return "override"
        return "changed"

    def mode_changed(self, policy, download, source):
        return self._mode_relation(policy, download, source) == "changed"

    def _download_authorization_changed(self, job):
        return (job.step in {JobStep.DOWNLOAD, JobStep.DOWNLOAD_WAIT} and job.task.request is not None
                and job.task.request.policy_version != self.config.policy_version)

    def _can_formalize(self, job):
        if job.status == JobStatus.DRY_RUN:
            return bool(job.plan_id or job.task.files)
        return (self._job_policy(job).execution == "dry_run"
                and job.status not in {JobStatus.CANCELLED, JobStatus.COMPLETED}
                and job.step in {JobStep.PLAN, JobStep.APPLY, JobStep.DOWNLOAD, JobStep.ADDED_WAIT, JobStep.DOWNLOAD_WAIT})

    def _job_mode_changed(self, job):
        source = job.task.files[0].root if job.task.files else None
        return self.mode_changed(self._job_policy(job), job.task.download, source)

    @capability("read")
    def worker_busy(self):
        try:
            with self.store.lock("worker", timeout=0):
                return False
        except AgentError as exc:
            if exc.code != "busy":
                raise
            return True

    def _job_policy(self, job):
        return job.task.policy or self._task_policy("legacy")

    def _resolved_job(self, row):
        job = Job.from_record(row)
        policy = self._job_policy(job)
        source = job.task.files[0].root if job.task.files else None
        view = self._job_view(row)
        if can_skip_scrape(job) and self.config.mode != "consult":
            view["can_skip_scrape"] = True
        if policy.explicit and self._mode_relation(policy, job.task.download, source) == "override":
            view["mode_override"] = True
        return {**row, "resolved_policy": policy.record(), **view}

    def _job_view(self, row):
        """Plain-language title, status and explanation shown beside the job's codes."""
        plan = None
        if row.get("plan"):
            try:
                plan = self.store.plan(row["plan"])
            except AgentError:
                plan = None
        decision = row["decision"] if "decision" in row else self.store.recall(f"decision:{row['id']}")
        view = {"title": job_title(row, plan, decision),
                "status_text": status_text(row["status"], row.get("step"), row.get("error"))}
        details = row.get("error_details") or {}
        if "reported_path" in details and not public_diagnostic_path(self.config.data, details["reported_path"]):
            # Credentials may have changed since the failure was recorded.
            view["error_details"] = {key: value for key, value in details.items() if key != "reported_path"}
            row = {**row, "error_details": view["error_details"]}
        if problem := job_problem(row, plan, decision, self.config.link_mode):
            symlink = SYMLINK_CAUSE in problem["causes"]
            if locations := details.get("library_locations"):
                problem = explain("tmm_data_source", symlink=symlink)
                problem["fix"] = TASK_MESSAGES["wideFailure"].format(local="、".join(locations["local"]))
                if locations["plex"]:
                    problem["fix"] += TASK_MESSAGES["plexLocation"].format(paths="、".join(locations["plex"]))
            elif problem["code"] == "tmm_path" and not details.get("folders") and not self.tmm_path_confirmed():
                problem = explain("tmm_data_source", symlink=symlink)
            elif (problem["code"] == "scrape_unresolved" and not self.tmm_path_confirmed()
                  and not details.get("folders")):
                problem = explain("tmm_missing_metadata", symlink=symlink)
            if problem["code"] == "tmm_data_source":
                problem["docs"] = {"label": TASK_MESSAGES["tmmSourceDocs"],
                                   "url": "https://www.tinymediamanager.org/docs/movies/settings#data-sources"}
            if details.get("wait_expired"):
                problem["what"] += TASK_MESSAGES["waitExpired"]
            if row["status"] == "WAITING_EVENT":
                problem["waiting"] = True
                if problem["code"] != "recognition_failed":
                    problem["fix"] = TASK_MESSAGES["waiting"]
            elif problem["code"] == "needs_recognition" or row["step"] == "verify" and row["status"] == "NEEDS_INPUT":
                problem["waiting"] = True
            view["explanation"] = problem
        return view

    def _confirmable(self, job):
        """Proposed identities of unresolved files, as the mappings an operator would resubmit unchanged."""
        files = job.get("review_files") or []
        decision = job.get("decision") or {}
        plan = self.store.plan(job["plan"]) if job.get("plan") else {}
        settled = {(item["root"], item["source"]) for item in
                   [*plan.get("items", []), *plan.get("notes", {}).get("skipped_items", [])]}
        settled |= {(item["root"], item["path"]) for item in plan.get("notes", {}).get("skipped_sources", [])}
        settled |= {(item["root"], item["path"]) for item in job.get("reviewed_files", [])}
        verified = {item["index"]: item for item in decision.get("verified_mappings", [])}
        hints = decision.get("rule_hints") or {}
        result = {}
        for index, ref in enumerate(files):
            if (ref["root"], ref["path"]) in settled or Path(ref["path"]).suffix.lower() not in VIDEO:
                continue
            revision = ref.get("source_revision")
            mapping = verified.get(index)
            if mapping and mapping.get("ignore") and mapping.get("source_revision") == revision:
                continue
            hint = hints.get(str(index)) or hints.get(index) or {}
            candidate = next((value for value in (mapping, hint.get("rule_guess") and {
                **hint["rule_guess"], "source_revision": hint.get("source_revision")})
                if value and revision and value.get("source_revision") == revision
                and value.get("type") in {"movie", "tv"} and value.get("tmdb_id")), None)
            if candidate is None:
                continue
            mapping = {"index": index, "source": {"root": ref["root"], "path": ref["path"]}, "source_revision": revision,
                       "type": candidate["type"], "tmdb_id": candidate["tmdb_id"]}
            if candidate["type"] == "tv":
                mapping.update(season=candidate.get("season"), episodes=candidate.get("episodes"))
            if candidate.get("edition"):
                mapping["edition"] = candidate["edition"]
            result[index] = mapping
        return result

    @capability("mutate", indices={"items": {"type": "integer", "minimum": 0}, "minItems": 1, "maxItems": 2000})
    def confirm_recognition(self, job_id: str, expected_plan_id: str | None = None, indices: list[int] | None = None):
        """Accept proposed identities as they are. Records the same decision as resubmitting the unchanged mappings."""
        if not isinstance(expected_plan_id, str) or not expected_plan_id:
            raise AgentError("invalid_arguments", "请提供核对过的版本（jobs show 输出中的 review_version）。")
        job = self.get_job_status(job_id, review=True)
        if "review_version" not in job:
            raise AgentError("invalid_state", "这个任务现在没有需要确认的识别结果。")
        if expected_plan_id != job["review_version"]:
            raise AgentError("plan_changed", "文件清单已更新，请重新核对。")
        proposed = self._confirmable(job)
        if indices is not None:
            if not isinstance(indices, list) or any(type(index) is not int for index in indices) or \
                    any(index not in proposed for index in indices):
                raise AgentError("invalid_mapping", "所选文件没有可以直接确认的识别结果，请重新核对。")
            proposed = {index: proposed[index] for index in dict.fromkeys(indices)}
        if not proposed:
            raise AgentError("invalid_state", "没有可以直接确认的识别结果。")
        return self.resume_task(job_id, mappings=list(proposed.values()), expected_plan_id=expected_plan_id)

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

    @capability("propose", files=REFS, execution={"enum": ["dry_run", "apply", "follow"]})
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

    def _chat_policy(self, trigger, execution):
        policy = self._task_policy(trigger, execution=execution)
        if execution == "dry_run":
            approval = "auto"
        elif policy.execution == "apply" and (execution or self.config.mode not in {"managed", "autonomous"}):
            approval = "manual"
        else:
            approval = policy.approval
        inherited = self._task_policy(trigger)
        resolved = replace(policy, approval=approval, explicit=("approval", "execution"))
        return replace(resolved, settings_mode=inherited.mode if inherited.mode != resolved.mode else None)

    def queue_chat_organization(self, goal, files, execution, key):
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot enqueue jobs")
        refs = sorted(self.refs(files), key=lambda ref: (ref["root"], ref["path"]))
        policy = self._chat_policy("manual", execution)
        digest = hashlib.sha256(encode(refs).encode()).hexdigest()
        return self.store.enqueue(goal, TaskPayload(tuple(map(MediaRef.from_record, refs)), policy), f"{key}:{digest}")

    @staticmethod
    def _plan_refs(refs, plan):
        """Recover the evidence of older plans whose job body has only paths."""
        notes = plan.get("notes", {})
        recorded = {(item["root"], item["source"]): item["fingerprint"]
                    for item in [*plan["items"], *notes.get("skipped_items", [])]}
        for item in [*notes.get("needs_review", []), *notes.get("skipped_sources", [])]:
            recorded[item["root"], item["path"]] = item.get("fingerprint")
        if not refs:
            refs = [{"root": root, "path": path} for root, path in recorded]
        return [{**ref, "fingerprint": recorded[ref["root"], ref["path"]] or ref.get("fingerprint")}
                if (ref["root"], ref["path"]) in recorded else ref for ref in refs]

    def _review_context(self, job):
        refs = job["body"].get("files") or []
        plan = self.store.plan(job["plan"]) if job["plan"] else None
        if plan:
            refs = self._plan_refs(refs, plan)
        refs = list(refs or self.scan())
        current = self._recognition_plan(job, plan)
        unavailable = {}
        changed = self._refresh_plan_sources(refs, unavailable=unavailable)
        for index, code in unavailable.items():
            ref = dict(refs[index])
            ref.pop("fingerprint", None)
            refs[index] = {**ref, "explanation": explain(code)}
        version = current["id"] if current else hashlib.sha256(encode([job["id"], job["updated"], refs]).encode()).hexdigest()
        return version, refs, changed

    @staticmethod
    def _can_replan_cancelled(job, plan):
        return (job["status"] == "CANCELLED" and job["step"] in {"plan", "apply"}
                and bool(job["body"].get("files")) and not job["body"].get("download")
                and (not plan or plan["kind"] == "organization" and not plan.get("blocking_plan")
                     and plan["status"] in {"ready", "stale", "rolled_back"}))

    @staticmethod
    def _recognition_plan(job, plan):
        # Older workers could retain a superseded plan while waiting for recognition.
        stopped = job["step"] == "plan" and job["status"] in {"FAILED", "WAITING_EVENT"}
        if (plan and (stopped or recognition_failed(job)) and not plan.get("blocking_plan")
                and plan["status"] in {"ready", "stale", "rolled_back"}):
            return None
        return plan

    def _unverified_files(self, job, plan, refs):
        videos = {(ref["root"], ref["path"]) for ref in refs if Path(ref["path"]).suffix.lower() in VIDEO}
        if not plan:
            if job["step"] != "plan" or job["status"] not in {"NEEDS_INPUT", "FAILED", "WAITING_EVENT"}:
                return set()
            if recognition_failed(job):
                return videos
            partial = self.store.recall(f"review:{job['id']}") or {}
            decision = self.store.recall(f"decision:{job['id']}") or {}
            skips = {r["index"]: r.get("source_revision") for r in decision.get("verified_mappings", []) if r.get("ignore")}
            for index, ref in enumerate(refs):
                if ref.get("fingerprint"):
                    choice = partial.get(encode([ref["root"], ref["path"], ref["fingerprint"]]))
                    if choice != "needs_review" and (choice or skips.get(index) == source_revision(ref)):
                        videos.discard((ref["root"], ref["path"]))
            return videos
        if plan["kind"] != "organization":
            return set()
        notes = plan.get("notes", {})
        videos.update((ref["root"], ref["path"]) for ref in notes.get("needs_review", []))
        videos.difference_update((i["root"], i["source"]) for i in [*plan["items"], *notes.get("skipped_items", [])])
        videos.difference_update((i["root"], i["path"]) for i in notes.get("skipped_sources", []))
        return videos

    @capability('read', audiences=('mcp', 'chat'))
    def get_job_status(self, job_id: str, review: bool = False):
        job = self.store.job(job_id)
        if review:
            job["worker_busy"] = self.worker_busy()
        if review and job["status"] not in {"COMPLETED", "CANCELLED"}:
            record = Job.from_record(job)
            job["mode_changed"] = self._job_mode_changed(record)
            job["can_formalize"] = self._can_formalize(record)
            if self._download_authorization_changed(record):
                job["plan_staleness"] = "policy_changed"
        plan = self.store.plan(job["plan"]) if review and job["plan"] else None
        if plan and job["status"] in {"COMPLETED", "FAILED", "CANCELLED"} and plan["executing_job"] in {None, job_id}:
            # A link may exist even if the worker stopped before recording "applied".
            job["placed_items"] = [ordinal for ordinal, state in plan["operations"].items()
                                   if state == "preexisting" or self.executor.item_placed(plan, ordinal)]
        if plan and (job["status"] == "DRY_RUN" or job["step"] in {"plan", "apply"}):
            if plan["kind"] == "organization" and plan["status"] == "ready" and plan["policy"] != self.config.policy_version:
                job["plan_staleness"] = "policy_changed"
        decision = self.store.recall(f"decision:{job_id}")
        skipped_only = job["status"] == "COMPLETED" and not job["plan"] and (decision or {}).get("skipped_sources")
        sources = job["body"].get("files") or (self._plan_refs([], plan) if plan and plan["kind"] == "organization" else [])
        if review and self._can_replan_cancelled(job, plan):
            job["can_replan_cancelled"] = True
        plan = self._recognition_plan(job, plan)
        unverified = self._unverified_files(job, plan, sources) if review else set()
        awaiting_review = job["status"] in {"NEEDS_APPROVAL", "NEEDS_INPUT"} and job["step"] in {"plan", "apply"}
        cancelled = review and job["status"] == "CANCELLED"
        placed = plan and self.executor.has_placement(plan)
        if cancelled and not job.get("can_replan_cancelled"):
            if plan:
                for ordinal, item in enumerate(plan["items"]):
                    if (Path(item["source"]).suffix.lower() in VIDEO and plan["operations"].get(ordinal) != "preexisting"
                            and not self.executor.item_placed(plan, ordinal)):
                        unverified.add((item["root"], item["source"]))
            else:
                unverified.update((ref["root"], ref["path"]) for ref in sources if Path(ref["path"]).suffix.lower() in VIDEO)
        if unverified and (placed or cancelled) and not job.get("can_replan_cancelled"):
            reason = "cancelled_file" if cancelled else "partly_organized_file"
            refs = self._plan_refs(sources, plan) if plan else list(sources)
            listed = {(ref["root"], ref["path"]) for ref in refs}
            refs.extend({"root": root, "path": path} for root, path in sorted(unverified - listed))
            job["review_files"] = [{**ref, "explanation": {**explain(reason), "waiting": True}}
                                   if (ref["root"], ref["path"]) in unverified else ref for ref in refs]
        elif review and job["status"] != "CANCELLED" and (unverified or skipped_only or awaiting_review or recognition_failed(job)):
            try:
                version, refs, changed = self._review_context(job)
                job["review_version"] = version
                if job["status"] == "NEEDS_APPROVAL" and plan:
                    move = next_plan_step(self, Job.from_record(job), plan, retry=True)
                    job["can_retry_plan"] = move.status != JobStatus.NEEDS_APPROVAL
                job["review_files"] = [{**ref, "source_revision": source_revision(ref),
                                        "source_changed": index in changed}
                                       if "fingerprint" in ref else ref for index, ref in enumerate(refs)]
                if changed and job["plan"]:
                    job["plan_staleness"] = "source_changed"
            except (AgentError, OSError) as exc:
                job["review_error"] = str(exc)
        restored = set()
        if review and job["status"] == "NEEDS_INPUT" and job["step"] == "plan":
            current = {encode([ref["root"], ref["path"], ref.get("fingerprint")]): index
                       for index, ref in enumerate(job.get("review_files", []))}
            partial = self.store.recall(f"review:{job_id}") or {}
            restored = {index for key, index in current.items() if partial.get(key) == "needs_review"}
            job["reviewed_files"] = [{"root": root, "path": path, "fingerprint": fingerprint,
                                      "identity": "ignore" if identity == "packaged_extra" else identity,
                                      **({"reason": identity} if identity == "packaged_extra" else {})}
                                     for key, identity in partial.items()
                                     for root, path, fingerprint in [json.loads(key)] if key in current and identity != "needs_review"]
        if decision:
            if review and "review_files" in job and "verified_mappings" in decision:
                tokens = {i: ref.get("source_revision") for i, ref in enumerate(job["review_files"])}
                decision["verified_mappings"] = [item for item in decision["verified_mappings"]
                                                 if item.get("source_revision") and
                                                 item["source_revision"] == tokens.get(item["index"]) and
                                                 not (item.get("ignore") and item["index"] in restored)]
            job["decision"] = decision
        if "review_version" in job:
            unverified = self._unverified_files(job, plan, refs)
            for ref in job["review_files"]:
                if (ref["root"], ref["path"]) in unverified and "source_revision" in ref:
                    ref["unverified"] = True
            job["manual_recognition"] = any(ref.get("unverified") for ref in job["review_files"])
        warnings = self.store.recall(f"warnings:{job_id}")
        if warnings:
            job["warnings"] = warnings
        if review and decision and (notes := review_notes(decision)):
            job["review_notes"] = notes
        if "review_version" in job and job["status"] in {"NEEDS_INPUT", "NEEDS_APPROVAL"}:
            job["confirmable"] = sorted(self._confirmable(job))
        return self._resolved_job(job)

    @capability('read', audiences=('mcp',), status={"enum": list(JobStatus)})
    def list_jobs(self, limit: int = 100, offset: int = 0, status: str | None = None):
        self.bounds(limit, offset)
        return [self._resolved_job(row) for row in self.store.jobs(limit=limit, offset=offset, status=status)]

    @capability('read', audiences=('mcp',))
    def list_pending_approvals(self, limit: int = 100, offset: int = 0):
        self.bounds(limit, offset)
        return [self._resolved_job(row) for row in self.store.jobs(pending=True, limit=limit, offset=offset)]

    @capability("mutate")
    def skip_scrape(self, job_id: str, expected_plan_id: str | None = None):
        """Record an operator's decision to continue after placement without scraping."""
        with self.store.lock("worker"), self.store.lock("execution"):
            self.executor.check_configuration()
            job = Job.from_record(self.store.job(job_id))
            if self.config.mode == "consult" or self._job_policy(job).execution == "dry_run":
                raise AgentError("permission_denied", TASK_MESSAGES["skipDenied"])
            if not can_skip_scrape(job):
                raise AgentError("invalid_state", TASK_MESSAGES["skipUnavailable"])
            if (expected_plan_id is not None or CALL_AUDIENCE.get() == "web") and expected_plan_id != job.plan_id:
                raise AgentError("plan_changed", TASK_MESSAGES["skipStale"])
            plan = self._verified_organization(job.plan_id)
            if plan.get("executing_job") not in (None, job.id) or self._job_mode_changed(job):
                raise AgentError("policy_changed", TASK_MESSAGES["skipStale"])
            move = advance_step(job, JobStep.REFRESH, TASK_MESSAGES["unscraped"])
            move.save(self.store, job.id, audit_event="skip_scrape")
        return self.store.job(job_id)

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

    @capability("mutate")
    def replan_job(self, job_id: str, expected_plan_id: str | None = None, restore_index: int | None = None,
                   expected_source: str | None = None, current_settings: bool = False,
                   formal: bool = False):
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "咨询模式不能重新生成整理方案。")
        with self.store.lock("worker"), self.store.lock("execution"):
            self.executor.check_configuration()
            row = self.store.job(job_id)
            job = Job.from_record(row)
            if restore_index is not None:
                self._restore_skipped_job(job, row, restore_index, expected_plan_id, expected_source)
                return self.get_job_status(job_id)
            if expected_plan_id != job.plan_id and (expected_plan_id is not None or CALL_AUDIENCE.get() == "web"):
                raise AgentError("plan_changed", "整理方案已更新，请重新核对。")
            policy = self._regenerated_policy(job, job.task.files, current_settings=current_settings or formal)
            if formal:
                if not self._can_formalize(job):
                    raise AgentError("invalid_state", "此任务当前无法重新生成整理方案。")
                policy = replace(policy, approval="manual", execution="apply", explicit=("approval", "execution"),
                                 settings_mode=policy.mode)
            if not job.plan_id:
                pending_mode_change = (job.status not in {JobStatus.CANCELLED, JobStatus.COMPLETED}
                                       and job.step in {JobStep.PLAN, JobStep.DOWNLOAD, JobStep.ADDED_WAIT, JobStep.DOWNLOAD_WAIT}
                                       and self._job_mode_changed(job))
                pending_download = (job.status not in {JobStatus.CANCELLED, JobStatus.COMPLETED}
                                    and self._download_authorization_changed(job))
                if not (pending_mode_change or pending_download or formal
                        or current_settings and (self._can_formalize(job) or self._can_replan_cancelled(row, None))):
                    raise AgentError("invalid_state", "此任务当前无法重新生成整理方案。")
                step = JobStep.PLAN if job.step in {JobStep.APPLY, JobStep.DONE} else job.step
                task = replace(job.task, policy=policy)
                if task.request and step in {JobStep.DOWNLOAD, JobStep.DOWNLOAD_WAIT}:
                    task = replace(task, request=self._reverified_download(task.request))
                self.store.job_update(job.id, JobStatus.READY, step, None, body=task)
                return self.get_job_status(job_id)
            old = self.store.plan(job.plan_id)
            if (old["status"] == "applied" and old["executing_job"] == job.id and (current_settings or formal)
                    and (formal or self._job_mode_changed(job))
                    and job.status not in {JobStatus.COMPLETED, JobStatus.CANCELLED}
                    and job.step in {JobStep.SCRAPE, JobStep.REFRESH, JobStep.VERIFY}):
                # Placement has committed. Verify its journal and replan only the remaining work.
                self._verified_organization(job.plan_id)
                status = execution_status(self, policy)
                if job.step == JobStep.SCRAPE and status != JobStatus.DRY_RUN and job.status not in {
                        JobStatus.READY, JobStatus.RUNNING, JobStatus.WAITING_EVENT}:
                    self._reset_scrape(job.plan_id)
                self.store.job_update(job.id, status, job.step, job.plan_id, body=replace(job.task, policy=policy))
                return self.get_job_status(job_id)
            shared_applied = old["status"] == "applied" and old["executing_job"] != job.id
            if old["kind"] != "organization" or not (shared_applied or old["status"] in {
                    "ready", "stale", "rolled_back", "applying", "rolling_back"}):
                raise AgentError("invalid_state", "只能重新生成尚未执行的整理方案。")
            recovery = next_plan_step(self, job, old, regenerate=True, blocked=row["error"])
            if (recovery.status, recovery.step) != (JobStatus.READY, JobStep.PLAN):
                raise AgentError("invalid_state", recovery.error or "只能重新生成尚未执行的整理方案。")
            if not (job.status == JobStatus.DRY_RUN or current_settings and self._can_replan_cancelled(row, old) or
                    job.step in {JobStep.PLAN, JobStep.APPLY} and job.status in
                    {JobStatus.NEEDS_APPROVAL, JobStatus.NEEDS_INPUT, JobStatus.READY, JobStatus.RUNNING,
                     JobStatus.FAILED, JobStatus.WAITING_EVENT}):
                raise AgentError("invalid_state", "此任务当前无法重新生成整理方案。")
            refs = job.task.refs() or (job.task.download or {}).get("files")
            refs = self._plan_refs(refs, old)
            if not refs:
                raise AgentError("empty_collection", "原整理方案没有可重新核对的源文件。")
            files = tuple(map(MediaRef.from_record, refs))
            task = replace(job.task, files=files, policy=policy)
            try:
                transition = PlanStep().run(self, replace(job, task=task, status=JobStatus.READY, step=JobStep.PLAN))
            except AgentError as exc:
                if not (exc.details or {}).get("recognition_failed") and exc.code != "backend_waiting":
                    raise
                transition = Transition(JobStatus.NEEDS_INPUT, JobStep.PLAN, None, exc.code,
                                        error_details={"recognition_failed": True})
            replace(transition, body=transition.body or task).save(self.store, job.id)
        return self.get_job_status(job_id)

    def _restore_skipped_job(self, job, row, index, expected_version, expected_source):
        skipped = (self.store.recall(f"decision:{job.id}") or {}).get("skipped_sources", [])
        if job.status != JobStatus.COMPLETED or job.plan_id or not job.task.files or not skipped:
            raise AgentError("invalid_state", "只有全部跳过的任务可以重新打开。")
        version, refs, _ = self._review_context(row)
        if expected_version != version:
            raise AgentError("plan_changed", "文件清单已更新，请重新核对。")
        by_source = {(item["root"], item["path"]): item for item in skipped}
        mappings = []
        for position, ref in enumerate(refs):
            item = by_source.get((ref["root"], ref["path"]))
            if item:
                refs[position] = {**ref, "fingerprint": item.get("fingerprint")}
                mapping = {"index": position, "ignore": position != index}
                if position == index and (expected_source is not None or CALL_AUDIENCE.get() == "web"):
                    mapping["source_revision"] = expected_source
                mappings.append(mapping)
        if not any(m["index"] == index for m in mappings):
            raise AgentError("invalid_mapping", "请选择已跳过的视频。")
        self._revise_plan(replace(job, status=JobStatus.NEEDS_INPUT, step=JobStep.PLAN), mappings, refs)

    @capability('mutate')
    def resume_task(self, job_id: str, mappings: list[dict] | None = None, approve: bool = False,
                    expected_plan_id: str | None = None, expected_execution: str | None = None):
        return self._resume(job_id, mappings, approve, expected_plan_id=expected_plan_id,
                            expected_execution=expected_execution)

    def _resume(self, job_id, mappings=None, approve=False, pending_only=False, expected_plan_id=None,
                expected_execution=None):
        """pending_only refuses jobs that left NEEDS_APPROVAL, checked under the same lock as the approval.
        resume_task keeps its v0.1.0 behaviour of retrying failed or waiting jobs."""
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot resume jobs")
        with self.store.lock("worker"):
            row = self.store.job(job_id)
            job = Job.from_record(row)
            refs = None
            if mappings is None and approve and (expected_plan_id is not None or expected_execution is not None
                                                 or CALL_AUDIENCE.get() == "web"):
                check_mode = expected_execution is not None or CALL_AUDIENCE.get() == "web"
                if (not expected_plan_id or job.plan_id != expected_plan_id
                        or check_mode and expected_execution != self._job_policy(job).execution):
                    raise AgentError("plan_changed", f"整理方案或执行方式已变化，请重新核对当前整理方案 {job.plan_id}。")
                pending_only = True
            if pending_only and job.status != JobStatus.NEEDS_APPROVAL:
                raise AgentError("invalid_state", "Job is not waiting for approval")
            if mappings is not None:
                with self.store.lock("execution"):
                    plan = self.store.plan(job.plan_id) if job.plan_id else None
                    if plan and self.executor.has_placement(plan):
                        raise AgentError("invalid_state", "原任务已放置文件。请核对剩余视频的片名或集数，手动整理到媒体库。")
                    if expected_plan_id is not None or CALL_AUDIENCE.get() == "web":
                        version, observed, _ = self._review_context(row)
                        if expected_plan_id != version:
                            raise AgentError("plan_changed", "文件清单已更新，请重新核对。")
                        refs = job.task.refs() or observed
                    refs = refs or job.task.refs() or (self._plan_refs([], plan) if plan else self.scan())
                    current = self._recognition_plan(row, plan)
                    open_files = self._unverified_files(row, current, refs)
                    indices = [m.get("index") for m in mappings if isinstance(m, dict)] if isinstance(mappings, list) else []
                    recovery = bool(indices) and len(indices) == len(mappings) and all(
                        type(i) is int and 0 <= i < len(refs) and (refs[i]["root"], refs[i]["path"]) in open_files
                        for i in indices)
                    if recovery and job.status != JobStatus.CANCELLED:
                        if plan and not current:
                            refs = self._plan_refs(refs, plan)
                            job = replace(job, plan_id=None)
                        job = replace(job, status=JobStatus.NEEDS_INPUT, step=JobStep.PLAN)
                    self._revise_plan(job, mappings, refs)
                return self.store.job(job_id)
            if job.status in {JobStatus.COMPLETED, JobStatus.CANCELLED, JobStatus.DRY_RUN}:
                raise AgentError("invalid_state", "Job is terminal")
            if (job.status in {JobStatus.NEEDS_INPUT, JobStatus.NEEDS_APPROVAL} and
                    job.plan_id and job.step in {JobStep.PLAN, JobStep.APPLY, JobStep.ROLLBACK}):
                plan = self.store.plan(job.plan_id)
                approving = approve is True and job.status == JobStatus.NEEDS_APPROVAL
                if approving and plan["status"] == "ready":
                    try:
                        self._check_plan_policy(job.plan_id)
                        policy = self._job_policy(job)
                        if policy.execution == "apply" and self.mode_changed(
                                policy, job.task.download, job.task.files[0].root if job.task.files else None):
                            raise AgentError("policy_changed", TASK_MESSAGES["modeChanged"])
                    except AgentError as exc:
                        self.store.job_update(job.id, job.status, job.step, job.plan_id, str(exc))
                        raise
                move = next_plan_step(self, job, plan, retry=not approving)
                if approving and move.status == JobStatus.NEEDS_APPROVAL:
                    try:
                        if self._job_policy(job).execution == "dry_run":
                            self.validate_plan(job.plan_id)
                            self.store.job_update(job.id, JobStatus.DRY_RUN, JobStep.DONE, job.plan_id)
                        else:
                            self._download_current(job)
                            self.executor.apply(job.plan_id, job_id=job.id)
                            self.store.job_update(job.id, JobStatus.READY, JobStep.SCRAPE, job.plan_id)
                    except (AgentError, OSError) as exc:
                        if plan["status"] != "applying" and getattr(exc, "code", None) not in PLAN_ERRORS:
                            raise
                        failed_step(job, exc, self).save(self.store, job.id)
                elif (move.status, move.step, move.error) != (job.status, job.step, row["error"]):
                    move.save(self.store, job.id)
            elif (job.status == JobStatus.NEEDS_APPROVAL and approve is True and job.plan_id
                  and job.step in {JobStep.SCRAPE, JobStep.REFRESH, JobStep.VERIFY}):
                with self.store.lock("execution"):
                    self.executor.check_configuration()
                    if self._job_mode_changed(job):
                        raise AgentError("policy_changed", TASK_MESSAGES["modeChanged"])
                    plan = self._verified_organization(job.plan_id)
                    if plan["executing_job"] != job.id:
                        raise AgentError("plan_changed", "已放置文件的整理方案已变化，请重新核对。")
                    self.store.job_update(job.id, JobStatus.READY, job.step, job.plan_id)
            elif job.status != JobStatus.NEEDS_APPROVAL:
                if job.step == JobStep.SCRAPE and job.plan_id:
                    self._reset_scrape(job.plan_id)
                self.store.job_update(job.id, JobStatus.READY, job.step, job.plan_id)
        return self.store.job(job_id)

    def _revise_plan(self, job, mappings, refs=None):
        if (job.status, job.step) not in {(JobStatus.NEEDS_INPUT, JobStep.PLAN),
                                          (JobStatus.NEEDS_APPROVAL, JobStep.APPLY)}:
            raise AgentError("invalid_state", "Only jobs waiting for mappings or plan approval can be edited")
        self.executor.check_configuration()
        refs = refs or job.task.refs() or self.scan()
        self._download_current(job, reviewing=True)
        edits = list(mappings)
        old = None
        if job.plan_id:
            old = self.get_plan(job.plan_id)
            refs = self._plan_refs(refs, old)
            if old["policy"] != self.config.policy_version:
                job = replace(job, task=replace(job.task, policy=self._regenerated_policy(job, job.task.files)))
            if "task_policy" not in old:
                self._restore_plan_review(job.id, old)
            else:
                # Preserve verified identities outside the edit. The planner checks them with TMDB again.
                positions = {(ref["root"], ref["path"]): index for index, ref in enumerate(refs)}
                edited = [row.get("index") for row in mappings if isinstance(row, dict)]
                unchanged = []
                for item in [*old["items"], *old.get("notes", {}).get("skipped_items", [])]:
                    index = positions.get((item["root"], item["source"]))
                    if index is not None and index not in edited and item.get("tmdb_id"):
                        unchanged.append({"index": index, **{key: item[key] for key in
                                          ("type", "tmdb_id", "season", "episodes", "edition") if key in item}})
                for item in old.get("notes", {}).get("skipped_sources", []):
                    index = positions.get((item["root"], item["path"]))
                    if index is not None and index not in edited and item.get("reason") != "packaged_extra":
                        unchanged.append({"index": index, "ignore": True})
                mappings = [*mappings, *unchanged]
        plan = self._job_plan(job, refs, mappings)
        if (old and old["status"] in {"applying", "rolling_back"} and old["executing_job"] == job.id
                and plan.get("id") != old["id"]):
            # The caller ruled out placement under the execution lock. Retire the empty journal
            # only once its replacement is ready, so a rejected edit leaves the original resumable.
            self.store.mark(old["id"], "stale")
            if plan.get("blocking_plan") == old["id"]:
                plan.pop("blocking_plan")
                plan.pop("blocking_job", None)
        task = replace(job.task, files=tuple(map(MediaRef.from_record, refs)))
        if "id" in plan or plan["status"] == "ignored":
            partial = self.store.recall(f"review:{job.id}") or {}
            items = [*plan.get("items", []), *plan.get("notes", {}).get("skipped_items", [])]
            identities = {(item["root"], item["source"]): MediaIdentity.from_record(item).record()
                          for item in items if item.get("tmdb_id")}
            for edit in edits:
                ref = refs[edit["index"]]
                scope = encode([ref["root"], ref["path"], ref["fingerprint"]])
                if edit.get("ignore") is True:
                    partial[scope] = "ignore"
                elif identity := identities.get((ref["root"], ref["path"])):
                    partial[scope] = identity
            self.store.remember(f"review:{job.id}", partial)
        if plan["status"] == "ignored":
            self.store.job_update(job.id, JobStatus.COMPLETED, JobStep.DONE, None, body=task)
        elif plan["status"] == "needs_input":
            self.store.job_update(job.id, JobStatus.NEEDS_INPUT, JobStep.PLAN, plan.get("id"),
                                  plan.get("question") or unresolved_question(refs, plan["unresolved"]),
                                  body=task)
        else:
            replace(next_plan_step(self, replace(job, status=JobStatus.READY), plan), body=task).save(self.store, job.id)

    @capability('mutate', job_ids={"minItems": 1})
    def approve_jobs(self, job_ids: list[str], expected_plan_ids: dict[str, str] | None = None,
                     expected_executions: dict[str, str] | None = None):
        """Approve jobs waiting for approval one by one. Each entry is the job or its own error."""
        results = []
        if expected_plan_ids is not None and (set(expected_plan_ids) != set(job_ids) or
                not all(isinstance(plan, str) and plan for plan in expected_plan_ids.values())):
            raise AgentError("invalid_arguments", "Provide one reviewed plan ID for every selected job")
        for job_id in job_ids:
            try:
                results.append(self._resume(job_id, approve=True, pending_only=True,
                                            expected_plan_id=(expected_plan_ids or {}).get(job_id),
                                            expected_execution=(expected_executions or {}).get(job_id)))
            except (AgentError, OSError) as exc:
                error = {"code": getattr(exc, "code", "io_error"), "message": str(exc)}
                if isinstance(exc, AgentError):
                    error.update(failure_explanation(exc))
                results.append({"id": job_id, "error": error})
        return results
