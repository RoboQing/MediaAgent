"""Harness goals: creation, dispatch to the planning harness, goal context and goal-scoped proposals.

Relies on Service attributes: config, store and goals, plus settings() and bounds() from
ConfigurationService, refs() from PlanningService, _task_policy() and get_job_status() from TaskService and
the plan, subtitle and download methods that approved goal proposals call.
"""

from contextvars import ContextVar
import hashlib
import secrets
import time
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

from ..capabilities import OFFSET, PAGE_100, REFS, SUBTITLE_MAPPINGS, capability
from .chat_context import active_turn
from ..domain import MediaRef, TaskPayload, TaskPolicy
from ..errors import AgentError
from ..integrations.http import HTTP, secret
from ..store.store import encode


GOAL_CONTEXT = ContextVar("mediaagent_goal_context", default=None)


def token_digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


class GoalService:
    """Orchestrate proposals while keeping filesystem and download execution in their existing services."""

    def _goal_backend(self, backend=None):
        settings = self.settings("goals")
        name = backend or settings.get("default")
        worker = settings.get("backends", {}).get(name)
        if not worker:
            raise AgentError("configuration", "Configure a Goal harness backend")
        mcp_url = settings.get("mcp_url", "")
        endpoint = urlsplit(mcp_url)
        if (endpoint.scheme not in {"http", "https"} or not endpoint.hostname or endpoint.username
                or endpoint.password or endpoint.query or endpoint.fragment):
            raise AgentError("configuration", "Configure a Goal MCP URL without credentials")
        if endpoint.scheme == "http" and endpoint.hostname not in {"127.0.0.1", "::1", "localhost"}:
            raise AgentError("configuration", "The Goal MCP URL requires HTTPS outside loopback")
        timeout = worker.get("timeout", 420)
        if type(timeout) is not int or not 1 <= timeout <= 1800:
            raise AgentError("configuration", "The Goal launcher timeout must be between 1 and 1800 seconds")
        return name, worker, mcp_url, timeout

    @capability("propose", audiences=("mcp",), files=REFS,
                approval={"enum": ["auto", "manual"]}, execution={"enum": ["apply", "dry_run"]})
    def create_harness_goal(self, objective: str, backend: str | None = None, files: list[dict] | None = None,
                            approval: str | None = None, execution: str = "dry_run"):
        """Queue a high-level objective for a configured harness. Related work is tracked under the goal."""
        policy = self._goal_task_policy("goal", approval, execution)
        return self._create_harness_goal(objective, backend, files, policy)

    @capability("propose", audiences=("chat",), files=REFS)
    def queue_harness_goal(self, files: list[dict] | None = None, backend: str | None = None):
        """Delegate this chat message to an isolated harness using the operator's execution choice."""
        turn = active_turn()
        identity = uuid5(NAMESPACE_URL, turn.key).hex
        policy = self._chat_policy("goal", turn.execution)
        return self._create_harness_goal(turn.message, backend, files, policy, identity)

    def _create_harness_goal(self, objective, backend, files, policy, identity=None):
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot enqueue goals")
        if not isinstance(objective, str) or not objective.strip() or len(objective) > 2000:
            raise AgentError("invalid_arguments", "Provide an objective of 1–2000 characters")
        backend, _, _, _ = self._goal_backend(backend)
        refs = self.refs(files, allow_uploads=True) if files is not None else []
        identifier = self.goals.create(objective.strip(), backend, policy, refs, identity)
        return self.get_harness_goal(identifier)

    @capability("read", audiences=("mcp", "chat"))
    def get_harness_goal(self, goal_id: str):
        """Return the orchestration result, child progress and pending operator decisions."""
        goal = self.goals.get(goal_id)
        children, pending = [], []
        for proposal in self.goals.proposals(goal_id):
            status = proposal["state"]
            if proposal["job"]:
                job = self.get_job_status(proposal["job"])
                status = job["status"]
                decision = job.get("decision", {})
                for item in decision.get("deferred", []):
                    pending.append({"kind": "file", "job": job["id"], "status": "NEEDS_INPUT", **item})
                if status in {"NEEDS_APPROVAL", "NEEDS_INPUT"}:
                    pending.append({"kind": "job", "id": job["id"], "status": status, "plan": job["plan"],
                                    "detail": job.get("error") or decision.get("question"),
                                    "explanation": job.get("explanation") if job.get("error") else None,
                                    "evidence": decision.get("file_issues", {})})
            elif status == "NEEDS_APPROVAL":
                pending.append({"kind": proposal["kind"], "id": proposal["id"], **proposal["payload"]})
            children.append({"id": proposal["id"], "kind": proposal["kind"], "status": status,
                             "job": proposal["job"], **proposal["payload"]})
        states = {child["status"] for child in children}
        if goal["phase"] != "DISPATCHED":
            status = goal["phase"]
        elif pending or not children:
            status = "NEEDS_INPUT"
        elif states & {"FAILED", "CANCELLED"}:
            status = "FAILED"
        elif states <= {"COMPLETED", "DRY_RUN"}:
            status = "COMPLETED"
        else:
            status = "RUNNING"
        return {**goal, "policy": TaskPolicy.from_record(goal["policy"]).record(),
                "status": status, "children": children, "pending": pending}

    @capability("read", audiences=("mcp",), limit=PAGE_100, offset=OFFSET,
                description="List goals, newest first, with their overall status and pending decision count")
    def list_goals(self, limit: int = 100, offset: int = 0):
        """List goals, newest first, with their overall status and how many decisions are pending."""
        self.bounds(limit, offset, 100)
        result = []
        for identifier in self.goals.page(limit, offset):
            goal = self.get_harness_goal(identifier)
            result.append({**{key: goal[key] for key in ("id", "objective", "backend", "phase", "status", "created",
                                                          "detail", "policy")},
                           "file_count": len(goal["files"]), "child_count": len(goal["children"]),
                           "pending_count": len(goal["pending"])})
        return result

    @capability("mutate", web=False)
    def dispatch_harness_goal(self, goal_id: str | None = None):
        """Dispatch one queued goal to its isolated runner."""
        selected = goal_id or self.goals.queued()
        with self.work_unit():
            if self.config.mode == "consult":
                raise AgentError("permission_denied", "Consult mode cannot dispatch goals")
            return self._dispatch_goal(selected) if selected is not None else None

    def _dispatch_goal(self, selected):
        goal = self.goals.get(selected)
        _, worker, mcp_url, timeout = self._goal_backend(goal["backend"])
        token = secrets.token_urlsafe(32)
        digest = token_digest(token)
        if not self.goals.claim(selected, digest, time.time() + timeout + 30):
            return self.get_harness_goal(selected)
        ok, detail = False, "backend_unavailable"
        try:
            runner_key = secret(worker, "key")
            client = HTTP(worker["url"], timeout=timeout + 10)
            result = client.json("/run", body={"objective": goal["objective"], "mcp_url": mcp_url,
                                              "mcp_token": token, "timeout": timeout},
                                 headers={"Authorization": f"Bearer {runner_key}"})
            if not isinstance(result, dict):
                raise AgentError("invalid_decision", "Harness runner returned an invalid response")
            ok = result.get("ok") is True
            if ok:
                detail = str(result.get("summary", "")).replace(token, "[redacted]").replace(runner_key, "[redacted]")[:2000]
            else:
                reported = result.get("error")
                detail = reported if reported in {"timeout", "engine_failed", "missing_engine"} else "backend_unavailable"
        except (AgentError, KeyError, ValueError, TypeError) as exc:
            detail = getattr(exc, "code", "backend_unavailable")
        finally:
            self.goals.finish(selected, digest, ok, detail)
        return self.get_harness_goal(selected)

    def _scoped_goal(self):
        claim = GOAL_CONTEXT.get()
        if claim is None or self.goals.active(claim[1]) != claim[0]:
            raise AgentError("permission_denied", "An active goal session is required")
        return self.goals.get(claim[0])

    @capability("read", audiences=("goal",), web=False)
    def goal_context(self):
        """Read the current objective, permitted source files and its execution policy."""
        goal = self._scoped_goal()
        return {key: goal[key] for key in ("id", "objective", "policy", "files")}

    @capability("propose", audiences=("goal",), web=False, files=REFS)
    def goal_propose_organization(self, files: list[dict]):
        """Queue organization and scraping for source files in the current goal."""
        goal = self._scoped_goal()
        refs = sorted(self.refs(files), key=lambda item: (item["root"], item["path"]))
        if goal["files"] and any(item not in goal["files"] for item in refs):
            raise AgentError("permission_denied", "Organization files must belong to the active goal")
        key = hashlib.sha256(encode(refs).encode()).hexdigest()
        if existing := self.goals.proposed_job(goal["id"], key):
            return existing
        policy = TaskPolicy.from_record(goal["policy"])
        payload = TaskPayload(tuple(map(MediaRef.from_record, refs)), policy)
        job = self.store.enqueue("organize_and_scrape", payload, f"goal:{goal['id']}:organize:{key}")
        identifier = self.goals.add(goal["id"], key, "organization", {"files": refs}, job["id"])
        return {"proposal": identifier, "job": job["id"], "status": job["status"]}

    @capability("propose", audiences=("goal",), web=False, files=REFS, mappings=SUBTITLE_MAPPINGS)
    def goal_propose_subtitles(self, files: list[dict], mappings: list[dict]):
        """Prepare a subtitle plan in the active goal for operator approval."""
        goal = self._scoped_goal()
        plan = self._propose_subtitles(files, mappings, goal_id=goal["id"])
        identifier = self.goals.add(goal["id"], plan["id"], "subtitles", {"plan": plan["id"]})
        return {"proposal": identifier, "plan": plan["id"], "status": "NEEDS_APPROVAL"}

    @capability("propose", audiences=("goal",), web=False, to={"enum": ["hardlink", "symlink"]})
    def goal_propose_conversion(self, targets: list[str], to: str):
        """Prepare a link conversion. The operator must approve the specific replacement."""
        goal = self._scoped_goal()
        plan = self.migrate_links(to=to, targets=targets)
        if "id" not in plan:
            return plan
        identifier = self.goals.add(goal["id"], plan["id"], "conversion", {"plan": plan["id"], "targets": targets})
        return {"proposal": identifier, "plan": plan["id"], "status": "NEEDS_APPROVAL",
                **({"mount_warning": plan["mount_warning"]} if "mount_warning" in plan else {})}

    @capability("propose", audiences=("goal",), web=False)
    def goal_propose_download(self, resource_id: str):
        """Propose a download by authorized resource ID; the configured download policy is checked."""
        goal = self._scoped_goal()
        self.config.require("submit_downloads")
        self._candidate(resource_id, self.settings("download_policy"))
        identifier = self.goals.add(goal["id"], f"download:{resource_id}", "download", {"resource_id": resource_id})
        if (self.config.mode == "autonomous" and goal["policy"]["approval"] == "auto"
                and goal["policy"]["execution"] == "apply"):
            self.approve_goal_proposal(goal["id"], identifier)
        return {"proposal": identifier}

    @capability("mutate")
    def approve_goal_proposal(self, goal_id: str, proposal_id: str, expected_digest: str | None = None):
        """Approve one specific subtitle, download, or link-conversion proposal."""
        if self.config.mode == "consult":
            raise AgentError("permission_denied", "Consult mode cannot approve goals")
        with self.store.lock("goal-proposal"):
            goal = self.goals.get(goal_id)
            entry = next((row for row in self.goals.proposals(goal_id) if row["id"] == proposal_id), None)
            if entry is None:
                raise AgentError("not_found", "Unknown goal proposal")
            if entry["state"] != "NEEDS_APPROVAL":
                return self.get_harness_goal(goal_id)
            kind, payload = entry["kind"], entry["payload"]
            if kind == "conversion":
                # Settings writers take setup before execution. Keep the checked policy
                # current through both the filesystem operation and the proposal transition.
                with self.store.lock("setup"):
                    try:
                        self._check_plan_policy(payload["plan"])
                    except AgentError as exc:
                        self.goals.update_proposal(proposal_id, "NEEDS_APPROVAL", reason=str(exc))
                        raise
                    if goal["policy"]["execution"] == "dry_run":
                        self.validate_plan(payload["plan"])
                        self.goals.update_proposal(proposal_id, "DRY_RUN")
                    else:
                        self.apply_plan(payload["plan"])
                        self.goals.update_proposal(proposal_id, "COMPLETED")
            elif kind == "subtitles":
                dry_run = goal["policy"]["execution"] == "dry_run"
                self._apply_subtitle_plan(self.store.plan(payload["plan"]), expected_digest, dry_run=dry_run)
                self.goals.update_proposal(proposal_id, "DRY_RUN" if dry_run else "COMPLETED")
            elif goal["policy"]["execution"] == "dry_run":
                self.goals.update_proposal(proposal_id, "DRY_RUN")
            elif kind == "download":
                job = self._queue_download(payload["resource_id"], TaskPolicy.from_record(goal["policy"]))
                self.goals.update_proposal(proposal_id, "SUBMITTED", job["id"])
            else:
                raise AgentError("invalid_state", "Unknown proposal operation")
        return self.get_harness_goal(goal_id)
