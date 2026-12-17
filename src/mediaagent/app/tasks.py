"""Task policies, operator goals and chat, job status, and approval, cancel and resume of jobs.

Relies on Service attributes: config and store, plus bounds() from ConfigurationService, refs(), _plan() and
_skip_existing() from PlanningService, scan() and _download_current() from DownloadService and validate_plan(),
apply_plan() and _reset_scrape() from LibraryService. The worker round and the job tick live in worker.py.
"""

from dataclasses import replace
import hashlib
from pathlib import Path
from ..capabilities import REFS, capability
from .explanations import (PROBLEMS, SYMLINK_CAUSE, TASK_MESSAGES, explain, failure_explanation, file_title, job_problem,
                           job_title, recognition_failed, review_notes, status_text, unresolved_question)
from .planning import source_revision
from .library import explain_mount_warning
from .secrets import public_diagnostic_path
from .chat import chat, get_chat_turn
from .chat_context import active_turn
from ..config import APPROVALS, EXECUTIONS, PROPOSABLE_PERMISSIONS, AgentError
from ..config.catalog import SETTINGS_CATALOG
from ..config.file_service import CALL_AUDIENCE
from ..domain import VIDEO, Job, JobStatus, JobStep, MediaIdentity, MediaRef, Placement, TaskPayload, TaskPolicy
from ..jobs.job_steps import policy_changed, Transition, PLAN_ERRORS, PlanStep, advance_step, execution_status, failed_step, next_plan_step
from ..store.store import encode


TASK_MATCHERS = ("category", "source", "instance", "tags")


def can_skip_scrape(job):
    return job.step == JobStep.SCRAPE and job.status in {JobStatus.WAITING_EVENT, JobStatus.NEEDS_INPUT, JobStatus.FAILED}


class TaskService:
    """Task admission, policy, scheduling, and operator actions."""

    def _task_policy(self, trigger, approval=None, execution=None, attributes=None):
        return self.resolve_task_policy(self.config.automation, trigger, approval, execution, attributes)

    @staticmethod
    def resolve_task_policy(automation, trigger, approval=None, execution=None, attributes=None):
        """Explicit choice, then the first matching trigger rule, then the automation defaults."""
        for field, value, allowed in (("approval", approval, APPROVALS), ("execution", execution, EXECUTIONS)):
            if value is not None and value not in allowed:
                raise AgentError("invalid_arguments", f"Unknown task {field}: {value}")
        explicit = tuple(key for key, value in (("approval", approval), ("execution", execution)) if value is not None)
        rule = automation.rule(trigger, attributes or {})
        inherited_approval = (rule and rule.approval) or automation.default_approval
        # Without an explicit choice a task only previews. Jobs stored before task policies existed
        # resolve as "legacy" and keep the apply behaviour they were created with.
        inherited_execution = (rule and rule.execution) or automation.default_execution(trigger)
        matchers = {key: attributes[key] for key in TASK_MATCHERS
                    if attributes and key in attributes}
        inherited = TaskPolicy(inherited_approval, inherited_execution, trigger, explicit, matchers)
        resolved = replace(inherited, approval=approval or inherited.approval, execution=execution or inherited.execution)
        return replace(resolved, settings_mode=inherited.mode) if resolved.mode != inherited.mode else resolved

    def preview_automation(self, candidate):
        """Check the default download policy and list only the overrides written in each rule."""
        automation = candidate.automation
        permissions = {key: candidate.mode != "consult" and candidate.permissions.get(key, False)
                       for key in PROPOSABLE_PERMISSIONS}
        policy = self.resolve_task_policy(automation, "download_completed", attributes={})
        status = execution_status(candidate.mode, policy)
        if candidate.mode == "consult" or (status == JobStatus.READY and not permissions["create_links"]):
            outcome = "disabled"
        elif status == JobStatus.NEEDS_APPROVAL:
            outcome = "manual"
        else:
            outcome = policy.mode
        return {"default": {**policy.record(), "outcome": outcome},
                "triggers": [{"trigger": rule.event, "approval": rule.approval, "execution": rule.execution}
                             for rule in automation.triggers],
                "permissions": permissions}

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

    def _approval_changed(self, job, plan):
        policy = self._job_policy(job)
        # A change from plan to managed can lift approval without changing the task policy.
        return policy.execution == "apply" and (self._job_mode_changed(job) or (
            job.step == JobStep.APPLY and plan and policy_changed(plan, self.config)
            and execution_status(self.config.mode, policy) == JobStatus.READY))

    def _check_approval_mode(self, job, plan):
        if self._approval_changed(job, plan):
            raise AgentError("policy_changed", TASK_MESSAGES["modeChanged"])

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

    def _resolved_job(self, row, plan=None):
        job = Job.from_record(row)
        policy = self._job_policy(job)
        source = job.task.files[0].root if job.task.files else None
        view = self._job_view(row, plan)
        if can_skip_scrape(job) and self.config.mode != "consult":
            view["can_skip_scrape"] = True
        if policy.explicit and self._mode_relation(policy, job.task.download, source) == "override":
            view["mode_override"] = True
        return {**row, "resolved_policy": policy.record(), **view}

    def _job_view(self, row, plan=None):
        """Plain-language title, status and explanation shown beside the job's codes."""
        if not plan and row.get("plan"):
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
            if details.get("owner_job_id"):
                problem["detail"] = row["error"]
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
            if problem["code"] in {"tmm_data_source", "tmm_missing_metadata"}:
                if "docs" in problem:
                    problem["layout"] = problem["docs"]
                kinds = {item.get("type") for item in (plan or {}).get("items", [])}
                section = "tvshows" if kinds == {"tv"} else "movies"
                problem["docs"] = {"label": TASK_MESSAGES["tmmSourceDocs"],
                                   "url": f"https://www.tinymediamanager.org/docs/{section}/settings#data-sources"}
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
        result = {}
        for ref in job["work_rows"]:
            if not ref["confirmable"]:
                continue
            index, candidate, revision = ref["index"], ref["candidate"], ref["source_revision"]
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
             files: list[dict] | None = None, execution: str = "dry_run", topic: str | None = None,
             field: str | None = None, propose: bool = False):
        return chat(self, message, session or None, turn or None, files, execution, topic, field, propose)

    @capability("propose", files=REFS, execution={"enum": ["dry_run", "apply", "follow"]})
    def start_chat(self, message: str, session: str | None = None, files: list[dict] | None = None,
                   execution: str = "dry_run", turn: str | None = None, topic: str | None = None,
                   field: str | None = None, propose: bool = False):
        return chat(self, message, session, turn, files, execution, topic, field, propose, background=True)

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
    def _plan_refs(refs, plan, *, include_missing=False):
        """Recover the evidence of older plans whose job body has only paths."""
        notes = plan.get("notes", {})
        recorded = {(item["root"], item["source"]): item["fingerprint"]
                    for item in [*plan["items"], *notes.get("skipped_items", [])]}
        for item in [*notes.get("needs_review", []), *notes.get("skipped_sources", [])]:
            recorded[item["root"], item["path"]] = item.get("fingerprint")
        if not refs or include_missing:
            refs = list(refs or [])
            listed = {(r["root"], r["path"]) for r in refs}
            refs.extend({"root": root, "path": path} for root, path in recorded if (root, path) not in listed)
        return [{**ref, "fingerprint": recorded[ref["root"], ref["path"]] or ref.get("fingerprint")}
                if (ref["root"], ref["path"]) in recorded else ref for ref in refs]

    def pending_plan_impact(self, db, current, candidate):
        """Return plans newly invalidated by the candidate, using this transaction's jobs."""
        affected = set()
        for job, plan in self.store.pending_organization_plans(db):
            identifier = job["plan"]
            if identifier in affected or policy_changed(plan, current) or not policy_changed(plan, candidate):
                continue
            record = Job.from_record(job)
            if self._job_policy(record).execution != "apply" or self._job_mode_changed(record):
                continue
            if not self._recognition_plan(job, plan):
                continue
            refs = self._plan_refs(job["body"].get("files", []), plan)
            unavailable = {}
            changed = self._refresh_plan_sources(refs, unavailable=unavailable)
            if not changed and not unavailable:
                affected.add(identifier)
        return sorted(affected)

    def _review_context(self, job, *, plan=None, refs=None):
        if refs is None:
            plan, refs = self._work_sources(job)
            refs = refs or self.scan()
        refs = list(refs)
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

    def _unverified_files(self, job, plan, refs, partial=None, decision=None):
        videos = {(ref["root"], ref["path"]) for ref in refs if Path(ref["path"]).suffix.lower() in VIDEO}
        if not plan:
            if job["step"] != "plan" or job["status"] not in {"NEEDS_INPUT", "FAILED", "WAITING_EVENT"}:
                return set()
            if recognition_failed(job):
                return videos
            skips = {r["index"]: r.get("source_revision") for r in (decision or {}).get("verified_mappings", [])
                     if r.get("ignore")}
            for index, ref in enumerate(refs):
                if ref.get("fingerprint"):
                    choice = partial and partial.get(encode([ref["root"], ref["path"], ref["fingerprint"]]))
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

    def _file_placements(self, sources, job, plan, decision=None, evidence=None, partial=None):
        results = (self.executor.placements(sources, with_times=True) if evidence is None else
                   {key: evidence[key] for key in sources if key in evidence})
        if not job:
            return results
        skips, notes = {}, {}

        def reviewed_skips(identifier, review):
            for key, stamp in sources.items():
                choice = review.get(encode([*key, stamp]))
                if choice in ("ignore", "packaged_extra"):
                    skips[key] = ("operator" if choice == "ignore" else choice), identifier

        if plan:
            notes = plan.get("notes", {})
            for item in notes.get("skipped_items", []):
                key = item["root"], item["source"]
                if sources.get(key) == tuple(item["fingerprint"]):
                    skips[key] = "duplicate_media", job["id"]
        elif job["status"] == "COMPLETED":
            notes = decision if decision is not None else self.store.recall(f"decision:{job['id']}") or {}
        elif job["status"] == "CANCELLED":
            reviewed_skips(job["id"], partial if partial is not None else self.store.recall(f"review:{job['id']}") or {})
        for ref in notes.get("skipped_sources", []):
            key = ref["root"], ref["path"]
            if sources.get(key) and sources[key] == tuple(ref.get("fingerprint") or ()):
                skips[key] = ref.get("reason", "operator"), job["id"]
        if job["event_key"] and (snapshot := job["body"].get("download")):
            for job_id, status, review in self.store.download_reviews(snapshot):
                if status == "CANCELLED":
                    reviewed_skips(job_id, review)
                for ref in review.get("skipped_sources", []):
                    key = ref["root"], ref["path"]
                    if sources.get(key) and sources[key] == tuple(ref["fingerprint"]):
                        skips[key] = ref["reason"], job_id
        for key, (reason, owner) in skips.items():
            results.setdefault(key, Placement("skipped", job_id=owner, skip_reason=reason))
        return results

    def _work_rows(self, job, plan, observed, placements, storage=None):
        """Join the ordered work list to this job's decisions and the executor's current evidence."""
        # A downloader can report files before any organization job exists.
        job = job or {"id": None, "status": None, "step": None, "updated": None, "body": {}}
        labels = SETTINGS_CATALOG["workRows"]
        downloads = SETTINGS_CATALOG["downloadFiles"]
        statuses = {**labels["status"], **downloads["placement"]}
        reasons = {**labels["reasons"], **downloads["skipReasons"], **downloads["reasons"]}
        notes = (plan or {}).get("notes", {})
        items = {(i["root"], i["source"]): i for i in (plan or {}).get("items", [])}
        skipped = {(i["root"], i["source"]): i for i in notes.get("skipped_items", [])}
        deferred = {(r["root"], r["path"]): r.get("reason") for r in notes.get("needs_review", [])}
        partial = {(r["root"], r["path"]): r for r in job.get("reviewed_files", [])}
        decision = job.get("decision", {})
        mappings = {m["index"]: m for m in decision.get("verified_mappings", [])}
        hints = decision.get("rule_hints") or {}
        status = job["status"]
        conflicts = job.get("validation", {}).get("conflicts", {})
        approval_changed = status == "NEEDS_APPROVAL" and self._approval_changed(Job.from_record(job), plan)
        can_edit = ((status, job["step"]) in {("NEEDS_INPUT", "plan"), ("NEEDS_APPROVAL", "apply")}
                    and not approval_changed and (not plan or plan["status"] == "ready"))
        rows = []
        work_count = len(job["body"].get("files") or observed)
        for index, ref in enumerate(job.get("review_files", observed)):
            if not job["id"] or index >= work_count:
                index = None  # Only the original work list has recognition indices.
            root, path = key = ref["root"], ref["path"]
            placement = placements.get(key, Placement())
            revision = ref.get("source_revision") if index is not None else None
            video = Path(path).suffix.lower() in VIDEO
            changed = ref.get("source_changed")
            item = items.get(key) if not changed else None
            choice = partial.get(key, {}) if not item else {}
            mapping = mappings.get(index, {}) if revision else {}
            hint = hints.get(str(index), {})
            if not revision or hint.get("source_revision") != revision:
                hint = {}
            guess = hint.get("rule_guess") or {}
            if (guess.get("tmdb_id") and guess["tmdb_id"] == mapping.get("tmdb_id")
                    and guess.get("type") == mapping.get("type")):
                mapping = {**guess, **mapping}
            skip = placement.skip_reason
            if not skip and not item:
                if choice.get("identity") == "ignore":
                    skip = choice.get("reason", "operator")
                elif not choice and mapping.get("ignore"):
                    skip = mapping.get("reason", "operator")
            candidate = item or choice.get("identity") or mapping or guess or None
            problem = ref.get("explanation")
            action, reason = "view", None
            if status == "DRY_RUN" and item and placement.state == "placed" and placement.job_id != job["id"]:
                state, reason = "preview", "placed_elsewhere"
            elif not job["id"] and problem:
                placement = Placement("uncertain")
                state, reason = placement.state, problem["code"]
            elif placement.state in {"placed", "uncertain"}:
                item, state = placement.item, placement.state
                candidate = item if state == "placed" or item["fingerprint"] == ref.get("fingerprint") else None
                reason = item["mode"] if state == "placed" else "placement_uncertain"
                if state == "uncertain":
                    problem = explain(reason)
            elif skip:
                state, reason = "skipped", skip
                item = candidate = skipped.get(key)
                if video and revision and (can_edit or status == "COMPLETED" and not plan and decision.get("skipped_sources")):
                    action = "restore"
            elif storage:
                problem = storage
                state, action, reason = "review", "settings", problem["code"]
            elif status in {"CANCELLED", "COMPLETED"} or problem or (not video and not item):
                state = "absent"
                reason = problem["code"] if problem else "source_changed" if changed else None
                if job.get("can_replan_cancelled"):
                    action = "replan"
            elif status == "FAILED" and not recognition_failed(job):
                state = "failed" if item or job["step"] == "apply" else "absent"
                reason = "failed"
            elif status == "NEEDS_APPROVAL" and (job.get("plan_staleness") or job.get("mode_changed")):
                state, action, reason = "review", "replan", job.get("plan_staleness", "policy_changed")
            elif changed or (video and not item and not choice and (ref.get("unverified") or key in deferred or can_edit)):
                state = "review" if candidate and candidate.get("tmdb_id") else "unrecognized"
                reason = "source_changed" if changed else deferred.get(key)
                if changed and plan:
                    action = "replan"
                elif revision:
                    action = "correct"
            elif item and item["target"] in conflicts:
                state, action, reason = "conflict", "correct" if video and revision else "review", "target_conflict"
            elif item and status == "NEEDS_INPUT" and job["step"] in {"plan", "apply"}:
                state, action, reason = "review", "review", "blocked_plan"
            elif status == "NEEDS_APPROVAL":
                state, action = "approval", "review"
            elif status == "DRY_RUN":
                state = "preview"
            else:
                state = "planned" if item or choice else "absent"
            if candidate:
                fields = ("type", "title", "aliases", "year", "tmdb_id", "season", "episodes", "edition")
                candidate = {k: candidate[k] for k in fields if k in candidate}
            target = placement.target if state in {"placed", "uncertain"} else (item or {}).get("target")
            note = job.get("review_notes", {}).get(str(index)) if hint and state != "conflict" and action == "correct" else None
            text = note or reasons.get(reason) or (PROBLEMS[reason][0] if reason in PROBLEMS else reasons.get(state))
            if reason == "placed_elsewhere":
                text = labels["placedElsewhere"].format(target=placement.target)
            editable = bool(video and revision and not storage and placement.state not in {"placed", "uncertain"}
                            and (can_edit or ref.get("unverified") and not approval_changed))
            rows.append({
                "id": encode([job["id"], root, path]), "job_id": job["id"], "index": index, "video": video,
                "root": root, "path": path, "title": file_title(candidate, path),
                "updated": placement.at if state == "placed" and placement.at is not None else job["updated"],
                "kind": "result" if state == "placed" else "work", "placement": placement.state,
                "placement_job_id": placement.job_id, "placement_target": placement.target,
                "target": target, "target_text": target or labels["unknownTarget"],
                "library": (item or {}).get("library"), "mode": (item or {}).get("mode"),
                "status": state, "status_text": statuses[state], "reason": reason, "reason_text": text,
                "action": action, "action_text": labels["actions"][action], "explanation": problem,
                "candidate": candidate, "source_revision": revision, "editable": editable,
                "unverified": bool(ref.get("unverified") and editable),
                "can_skip": editable and can_edit,
                "confirmable": bool(editable and state == "review" and action == "correct"
                                    and candidate.get("type") in {"movie", "tv"}),
            })
        return rows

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
        if warnings := self.store.recall(f"warnings:{job_id}"):
            job["warnings"] = warnings
        plan = None
        if review:
            plan, sources = self._work_sources(job)
            self._review_job(job, plan, sources)
        elif decision := self.store.recall(f"decision:{job_id}"):
            job["decision"] = decision
        return self._resolved_job(job, plan)

    def _work_sources(self, job):
        plan = self.store.plan(job["plan"]) if job["plan"] else None
        sources = job["body"].get("files") or []
        if plan:
            sources = self._plan_refs(sources, plan, include_missing=True)
        return plan, sources

    def _review_job(self, job, plan, sources, evidence=None, *, check_targets=False):
        job_id = job["id"]
        decision = self.store.recall(f"decision:{job_id}") or {}
        cancelled = job["status"] == "CANCELLED"
        partial = {}
        if cancelled or job["step"] == "plan" and job["status"] in {"NEEDS_INPUT", "FAILED", "WAITING_EVENT"}:
            partial = self.store.recall(f"review:{job_id}") or {}
        journal = plan and (plan["operations"] or plan.get("blocking_plan") or plan["status"] == "applied")
        awaiting_review = job["status"] in {"NEEDS_APPROVAL", "NEEDS_INPUT"} and job["step"] in {"plan", "apply"}
        if not sources and evidence is None and (awaiting_review or recognition_failed(job)):
            try:
                sources = self.scan()
            except (AgentError, OSError) as exc:
                job["review_error"] = str(exc)
        version, observed, changed = self._review_context(job, plan=plan, refs=sources)
        keys = {(ref["root"], ref["path"]): tuple(ref.get("fingerprint") or ()) for ref in observed}
        placements = self._file_placements(keys, job, plan, decision, evidence, partial)
        skipped_only = not plan and any(p.state == "skipped" for p in placements.values())
        if evidence is None and plan and plan["kind"] == "organization":
            job["placed_items"] = [i for i, item in enumerate(plan["items"])
                                   if placements.get((item["root"], item["source"]), Placement()).state == "placed"]
        if self._can_replan_cancelled(job, plan):
            job["can_replan_cancelled"] = True
        if plan and (job["status"] == "DRY_RUN" or job["step"] in {"plan", "apply"}):
            if plan["kind"] == "organization" and plan["status"] == "ready" and policy_changed(plan, self.config):
                job["plan_staleness"] = "policy_changed"
        plan = self._recognition_plan(job, plan)
        unverified = self._unverified_files(job, plan, observed, partial, decision)
        placed = journal and any(p.target for p in placements.values())
        if cancelled and not job.get("can_replan_cancelled"):
            if plan:
                for item in plan["items"]:
                    if Path(item["source"]).suffix.lower() in VIDEO:
                        unverified.add((item["root"], item["source"]))
            else:
                unverified.update((ref["root"], ref["path"]) for ref in sources if Path(ref["path"]).suffix.lower() in VIDEO)
        unverified.difference_update(placements)
        if unverified and (placed or cancelled) and not job.get("can_replan_cancelled"):
            reason = "cancelled_file" if cancelled else "partly_organized_file"
            if job["body"].get("download"):
                reason = "remaining_download_file"
            job["review_files"] = [{**ref, "explanation": {**explain(reason), "waiting": True}}
                                   if (ref["root"], ref["path"]) in unverified else ref for ref in observed]
        elif not cancelled and "review_error" not in job and (unverified or skipped_only or awaiting_review or recognition_failed(job)):
            try:
                job["review_version"] = version
                if evidence is None and job["status"] == "NEEDS_APPROVAL" and plan:
                    move = next_plan_step(self, Job.from_record(job), plan, retry=True)
                    job["can_retry_plan"] = move.status != JobStatus.NEEDS_APPROVAL
                job["review_files"] = [{**ref, "source_revision": source_revision(ref),
                                        "source_changed": index in changed}
                                       if "fingerprint" in ref else ref for index, ref in enumerate(observed)]
                if changed and job["plan"]:
                    job["plan_staleness"] = "source_changed"
            except (AgentError, OSError) as exc:
                job["review_error"] = str(exc)
        if evidence is None:
            check_targets = job["status"] == "NEEDS_INPUT" or job.get("can_retry_plan")
        storage = None
        if check_targets and plan and plan["status"] == "ready" and awaiting_review:
            try:
                job["validation"] = explain_mount_warning(self.executor.validate(plan, preview=True))
                storage = job["validation"].get("mount_explanation")
            except (AgentError, OSError) as exc:
                job["review_error"] = str(exc)
                if getattr(exc, "code", None) == "storage_unavailable":
                    storage = explain(exc.code)
        restored = set()
        if partial or job["status"] == "NEEDS_INPUT" and job["step"] == "plan":
            job["reviewed_files"] = []
            for index, ref in enumerate(observed):
                if not ref.get("fingerprint"):
                    continue
                identity = partial.get(encode([ref["root"], ref["path"], ref["fingerprint"]]))
                if identity == "needs_review":
                    restored.add(index)
                elif identity:
                    job["reviewed_files"].append({
                        **{k: ref[k] for k in ("root", "path", "fingerprint")},
                        "identity": "ignore" if identity == "packaged_extra" else identity,
                        **({"reason": identity} if identity == "packaged_extra" else {})})
        if decision:
            if "review_files" in job and "verified_mappings" in decision:
                tokens = {i: ref.get("source_revision") for i, ref in enumerate(job["review_files"])}
                decision["verified_mappings"] = [item for item in decision["verified_mappings"]
                                                 if item.get("source_revision") and
                                                 item["source_revision"] == tokens.get(item["index"]) and
                                                 not (item.get("ignore") and item["index"] in restored)]
            job["decision"] = decision
        if "review_version" in job:
            for ref in job["review_files"]:
                if (ref["root"], ref["path"]) in unverified and "source_revision" in ref:
                    ref["unverified"] = True
            job["manual_recognition"] = any(ref.get("unverified") for ref in job["review_files"])
        if evidence is None and (placements or journal):
            job["review_files"] = [dict(ref) for ref in job.get("review_files", observed)]
            for ref in job["review_files"]:
                key = ref["root"], ref["path"]
                placement = placements.get(key, Placement())
                ref["placement"], ref["placement_target"] = placement.state, placement.target
                if ref["placement"] == "uncertain":
                    ref["explanation"] = explain("placement_uncertain")
        if decision and (notes := review_notes(decision)):
            job["review_notes"] = notes
        job["work_rows"] = self._work_rows(job, plan, observed, placements, storage)
        if evidence is None and "review_version" in job and job["status"] in {"NEEDS_INPUT", "NEEDS_APPROVAL"}:
            job["confirmable"] = sorted(self._confirmable(job))

    def _job_page(self, jobs, check=None):
        records = [(job, *self._work_sources(job)) for job in jobs]
        return self._job_views(records, check)

    def _job_views(self, records, check, *, check_targets=False):
        sources = {(r["root"], r["path"]) for _, _, refs in records for r in refs}
        evidence = self.executor.placements(sources, with_times=True, check=check)
        rows = []
        for job, plan, refs in records:
            if job["status"] == "NEEDS_APPROVAL":
                job["mode_changed"] = self._job_mode_changed(Job.from_record(job))
            if plan:
                job.update(plan_status=plan["status"], executing_job=plan["executing_job"])
            if refs:
                review = dict(job)
                self._review_job(review, plan, refs, evidence, check_targets=check_targets)
                job.update(work_rows=review["work_rows"], decision=review.get("decision"))
            view = self._resolved_job(job, plan)
            view.pop("decision", None)
            rows.append(view)
        return rows

    @capability('read', audiences=('mcp',), status={"enum": list(JobStatus)})
    def list_jobs(self, limit: int = 100, offset: int = 0, status: str | None = None):
        self.bounds(limit, offset)
        return self._job_page(self.store.jobs(limit=limit, offset=offset, status=status))

    @capability('read', audiences=('mcp',))
    def list_pending_approvals(self, limit: int = 100, offset: int = 0):
        self.bounds(limit, offset)
        return self._job_page(self.store.jobs(pending=True, limit=limit, offset=offset))

    def _verified_job_organization(self, job):
        try:
            return self._verified_organization(job.plan_id)
        except (AgentError, OSError) as exc:
            self.queue_health(self.job_health_signals(job, exc))
            raise

    def _save_manual_plan(self, job, move):
        move.save(self.store, job.id)
        if move.failure_code:
            self.queue_health(self.health_signals(move.failure_code, job=replace(job, task=move.body or job.task)))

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
            plan = self._verified_job_organization(job)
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
                self._verified_job_organization(job)
                status = execution_status(self.config.mode, policy)
                self.store.job_update(job.id, status, job.step, job.plan_id, body=replace(job.task, policy=policy))
                if job.step == JobStep.SCRAPE and status != JobStatus.DRY_RUN and job.status not in {
                        JobStatus.READY, JobStatus.RUNNING, JobStatus.WAITING_EVENT}:
                    self._reset_scrape(job.plan_id)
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
            with self.store.planning_sources(row, refs):
                try:
                    transition = PlanStep().run(self, replace(job, task=task, status=JobStatus.READY, step=JobStep.PLAN))
                except AgentError as exc:
                    if not (exc.details or {}).get("recognition_failed") and exc.code != "backend_waiting":
                        raise
                    transition = Transition(JobStatus.NEEDS_INPUT, JobStep.PLAN, None, exc.code,
                                            error_details={"recognition_failed": True})
                self._save_manual_plan(job, replace(transition, body=transition.body or task))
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
        with self.store.planning_sources(row, refs):
            self._revise_plan(replace(job, status=JobStatus.NEEDS_INPUT, step=JobStep.PLAN), mappings, refs)

    @capability("read")
    def preview_recognition(self, job_id: str, expected_plan_id: str, mapping: dict):
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot resume jobs")
        if (not isinstance(mapping, dict) or mapping.get("ignore") is True
                or not {"source", "source_revision", "tmdb_id"} <= mapping.keys()):
            raise AgentError("invalid_mapping", "请选择一个视频，提交核对过的来源和文件版本。")
        row = self.store.job(job_id)
        job, refs, edits, confirmed = self._recognition_edit(row, Job.from_record(row), [mapping], expected_plan_id, preview=True)
        with self.store.planning_sources(row, refs, preview=True):
            self._check_recognition_edit(job)
            return self._plan(refs, edits, job.goal, job.id, confirmed=confirmed, preview=True)

    def _recognition_edit(self, row, job, mappings, expected_plan_id, *, preview=False):
        plan, refs = self._work_sources(row)
        if job.status == JobStatus.NEEDS_APPROVAL:
            self._check_approval_mode(job, plan)
        if plan and self.executor.has_placement(plan):
            raise AgentError("invalid_state", TASK_MESSAGES["placementLocked"])
        refs = refs[:len(job.task.files)] if job.task.files else refs or self.scan()
        version, observed, _ = self._review_context(row, plan=plan, refs=refs)
        if preview or expected_plan_id is not None or CALL_AUDIENCE.get() == "web":
            if expected_plan_id != version:
                raise AgentError("plan_changed", "文件清单已更新，请重新核对。")
        if not isinstance(mappings, list):
            raise AgentError("invalid_mapping", "请用列表提交识别结果。")
        current = self._recognition_plan(row, plan)
        partial, decision = {}, {}
        if not current:
            partial = self.store.recall(f"review:{job.id}") or {}
            decision = self.store.recall(f"decision:{job.id}") or {}
        pending = self._unverified_files(row, current, observed, partial, decision)
        proposals = {m["index"]: m for m in decision.get("verified_mappings", [])}
        confirmed = self._reviewed_mappings(current)
        edits = []
        recovery = bool(mappings) and job.status != JobStatus.CANCELLED
        for mapping in mappings:
            index = mapping.get("index") if isinstance(mapping, dict) else None
            if type(index) is not int or not 0 <= index < len(refs) or Path(refs[index]["path"]).suffix.lower() not in VIDEO:
                raise AgentError("invalid_mapping", "请核对文件清单中的视频序号。")
            ref = observed[index]
            key = ref["root"], ref["path"]
            recovery = recovery and key in pending and bool(ref.get("fingerprint"))
            if mapping.get("type") == "movie" and "edition" not in mapping and ref.get("fingerprint"):
                scope = encode([*key, ref["fingerprint"]])
                prior = confirmed.get(scope) or partial.get(scope)
                proposal = proposals.get(index)
                if not isinstance(prior, dict) and proposal and proposal.get("source_revision") == source_revision(ref):
                    prior = proposal
                if isinstance(prior, dict) and prior.get("edition") and prior["tmdb_id"] == mapping.get("tmdb_id"):
                    mapping = {**mapping, "edition": prior["edition"]}
            edits.append(mapping)
        if recovery:
            job = replace(job, status=JobStatus.NEEDS_INPUT, step=JobStep.PLAN,
                          plan_id=job.plan_id if current else None)
        return job, observed if preview else refs, edits, confirmed

    @staticmethod
    def _reviewed_mappings(plan):
        """Use the plan's fingerprint-bound decisions, including the evidence for automatic skips."""
        if not plan:
            return {}
        notes = plan.get("notes", {})
        confirmed = {encode([item["root"], item["source"], item["fingerprint"]]): item
                     for item in [*plan["items"], *notes.get("skipped_items", [])] if item.get("tmdb_id")}
        for ref in notes.get("skipped_sources", []):
            if ref.get("fingerprint"):
                scope = encode([ref["root"], ref["path"], ref["fingerprint"]])
                if ref["reason"] == "operator":
                    confirmed[scope] = "ignore"
                elif ref["reason"] == "packaged_extra":
                    confirmed[scope] = "packaged_extra"
                else:
                    confirmed[scope] = {k: ref[k] for k in ("reason", "retained_index", "type", "tmdb_id", "season", "episodes")
                                        if k in ref}
        return confirmed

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
                    job, refs, edits, confirmed = self._recognition_edit(row, job, mappings, expected_plan_id)
                    with self.store.planning_sources(row, refs):
                        self._revise_plan(job, edits, refs, confirmed)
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
                        self._check_approval_mode(job, plan)
                    except AgentError as exc:
                        self.store.job_update(job.id, job.status, job.step, job.plan_id, str(exc))
                        raise
                move = next_plan_step(self, job, plan, retry=not approving)
                if move.failure_code:
                    self.queue_health(self.health_signals(move.failure_code, job=job))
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
                        self.queue_health(self.job_health_signals(job, exc))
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
                    plan = self._verified_job_organization(job)
                    if plan["executing_job"] != job.id:
                        raise AgentError("plan_changed", "已放置文件的整理方案已变化，请重新核对。")
                    self.store.job_update(job.id, JobStatus.READY, job.step, job.plan_id)
            elif job.status != JobStatus.NEEDS_APPROVAL:
                if job.step == JobStep.SCRAPE and job.plan_id:
                    self._reset_scrape(job.plan_id)
                self.store.job_update(job.id, JobStatus.READY, job.step, job.plan_id)
        return self.store.job(job_id)

    def _check_recognition_edit(self, job):
        if (job.status, job.step) not in {(JobStatus.NEEDS_INPUT, JobStep.PLAN),
                                          (JobStatus.NEEDS_APPROVAL, JobStep.APPLY)}:
            raise AgentError("invalid_state", "Only jobs waiting for mappings or plan approval can be edited")
        self.executor.check_configuration()
        self._download_current(job, reviewing=True)

    def _revise_plan(self, job, edits, refs, confirmed=None):
        self._check_recognition_edit(job)
        old = None
        if job.plan_id:
            old = self.get_plan(job.plan_id)
            refs = self._plan_refs(refs, old)
            if "task_policy" not in old:
                self._restore_plan_review(job.id, old)
        plan = self._job_plan(job, refs, edits, confirmed=confirmed)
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
            move = next_plan_step(self, replace(job, status=JobStatus.READY), plan)
            self._save_manual_plan(job, replace(move, body=task))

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
