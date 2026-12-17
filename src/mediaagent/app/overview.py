"""Summaries for the WebUI home page and for finishing setup: container mounts and path verification.

Relies on Service attributes: config, store, files and integrations, plus _task_policy() from TaskService
and storage_status(), inspect_paths() and _path_inspection() from InspectionService.
"""

import json
import re
import shlex
import time
import tomllib
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import date, datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from itertools import islice
from pathlib import Path

from ..capabilities import OFFSET, PAGE_100, capability
from ..config import AgentError
from ..config.catalog import display
from ..config.file_service import CALL_AUDIENCE, record
from ..store.web_store import GUIDE_STATE, defer_fresh_sync
from ..config.proposals import pending_proposals
from ..domain import VIDEO
from ..intelligence import MODEL_PRESETS, list_models
from ..library.files import media_files
from ..paths.topology import absolute
from .chat import resolve_chat_backend
from .configuration import guide_download_status, guide_versions, integration_instances
from .explanations import TASK_MESSAGES, field_location
from .settings import verification_stamp, verified_key

SAMPLE_SCAN_LIMIT = 500  # media files looked at per root when choosing a path sample
PROBE_TIMEOUT = 3  # seconds each integration gets to answer the home page probe
PROBED_KINDS = ("qbittorrent", "tmdb", "tmm", "plex", "model")
OVERVIEW_JOB_STATES = ("NEEDS_APPROVAL", "NEEDS_INPUT", "RUNNING", "FAILED")
IN_PROGRESS_STATES = ("READY", "RUNNING", "WAITING_EVENT")


# Failed tasks come first: they stop until someone acts.
PENDING_GROUPS = ("failed", "jobs", "proposals", "decisions")
GUIDE_FLAGS = {"seen", "completed", "skippedServices", "dismissed", "inProgress"}
GUIDE_VERSIONS = {"serviceVersion", "automationVersion"}
PRICE_CACHE = "usage:openrouter"
PRICE_PREFIX = {"openai": "openai", "anthropic": "anthropic", "deepseek": "deepseek", "moonshot": "moonshotai",
                "dashscope": "qwen", "zhipu": "z-ai"}
TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens")


def price_id(provider, model):
    if provider == "openrouter":
        return model
    if provider == "siliconflow" and "/" in model:
        # Only use an exact catalog match, e.g. Qwen/Qwen3-32B.
        return model
    prefix = PRICE_PREFIX.get(provider)
    if not prefix:
        return None
    return model if model.startswith(prefix + "/") else f"{prefix}/{model}"


def effective_prices(provider, model, cache, overrides):
    key = f"{provider}/{model}"
    catalog_id = price_id(provider, model)
    if provider == "anthropic" and catalog_id not in cache:
        base, colon, variant = catalog_id.partition(":")
        base = re.sub(r"-[0-9]{8}$", "", base)
        base = re.sub(r"(?<=-)([0-9]+)-([0-9]+)(?=-|$)", r"\1.\2", base)
        catalog_id = base + colon + variant
    elif provider == "siliconflow" and catalog_id and catalog_id not in cache:
        base, colon, variant = catalog_id.partition(":")
        catalog_id = base.lower() + colon + variant
    fetched = cache.get(catalog_id, {})
    default = dict.fromkeys(("input", "output", "cache_read", "cache_write"), 0) if provider == "ollama" else {}
    return {**default, **fetched, **overrides.get(key, {})}


def usage_date(value, default):
    if value is None:
        return default
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except (ValueError, TypeError):
        pass
    raise AgentError("invalid_arguments", "请使用 YYYY-MM-DD 格式的日期。")


def usage_totals():
    return {"calls": 0, "failed_calls": 0, **dict.fromkeys(TOKEN_FIELDS), "estimated_cost": 0.0,
            "unknown_price": False, "unknown_price_components": [], "unknown_tokens": False}


def add_usage(total, row, prices):
    total["calls"] += row["calls"]
    total["failed_calls"] += row["failed_calls"]
    for key in TOKEN_FIELDS:
        if row[key] is not None:
            total[key] = (total[key] or 0) + row[key]
    total["unknown_tokens"] |= bool(row["unknown_tokens"])
    components = {"input": row["uncached_input"], "output": row["output_tokens"],
                  "cache_read": row["cache_read_tokens"], "cache_write": row["cache_creation_tokens"]}
    for component, tokens in components.items():
        if not tokens:
            continue
        if component in prices:
            total["estimated_cost"] += tokens * prices[component] / 1_000_000
        else:
            total["unknown_price"] = True
            if component not in total["unknown_price_components"]:
                total["unknown_price_components"].append(component)
                total["unknown_price_components"].sort()


def application_version():
    try:
        return version("mediaagent")
    except PackageNotFoundError:
        # Source checkouts also serve the WebUI via PYTHONPATH.
        with (Path(__file__).resolve().parents[3] / "pyproject.toml").open("rb") as project:
            return tomllib.load(project)["project"]["version"]


def common_parent(paths):
    """The deepest shared ancestor of paths of one flavour, or None."""
    if len({type(path) for path in paths}) != 1:
        return None
    prefix = []
    for parts in zip(*(path.parts for path in paths)):
        if len(set(parts)) != 1:
            break
        prefix.append(parts[0])
    return type(paths[0])(*prefix) if prefix else None


def compose_volumes(mounts):
    """Quote paths for YAML and escape literal dollars for Compose interpolation."""
    lines = ["# Add under x-mediaagent.volumes in compose.yaml; every MediaAgent service inherits them.",
             "volumes:"]
    for mount in mounts:
        lines += ["  - type: bind",
                  f"    source: {json.dumps(mount['source'].replace('$', '$$'), ensure_ascii=False)}",
                  f"    target: {json.dumps(mount['target'].replace('$', '$$'), ensure_ascii=False)}"]
        if mount["read_only"]:
            lines.append("    read_only: true")
        lines.append("    bind: {create_host_path: false}")
    return "\n".join(lines) + "\n"


class OverviewService:
    """Read-only summaries built from configuration, recorded evidence and short integration probes."""

    @capability("read", limit=PAGE_100, offset=OFFSET)
    def list_audit(self, limit: int = 100, offset: int = 0):
        """Page through recorded actions, newest first, without credential references or request data."""
        self.bounds(limit, offset, 100)
        with self.store.connect() as db:
            rows = db.execute("""SELECT a.id, a.at, a.interface, a.action, a.confirmation_used,
                                 CASE WHEN a.action!='credential_provided' THEN a.subject END AS subject,
                                 CASE WHEN json_extract(owner.value, '$') IS NULL THEN p.id END AS rollback_plan
                                 FROM audit a
                                 LEFT JOIN plans p ON p.id=a.subject AND p.status=a.action
                                     AND p.status IN ('applying','applied','rolling_back')
                                     AND p.kind IN ('migration','organization')
                                 LEFT JOIN memory owner ON owner.scope='plan:job:' || p.id
                                 ORDER BY a.id DESC LIMIT ? OFFSET ?""", (limit, offset))
            return [dict(row) for row in rows]

    def model_has_prices(self, provider, model, cache=None):
        pricing = self.config.data.get("pricing", {})
        if cache is None:
            cache = (self.store.recall(PRICE_CACHE) or {}) if pricing.get("fetch", True) else {}
        prices = effective_prices(provider, model, cache.get("prices", {}), pricing.get("overrides", {}))
        if "input" in prices and "output" in prices:
            return True
        if pricing.get("fetch", True) and cache.get("updated") is None and price_id(provider, model):
            return None
        return False

    def cached_model_prices(self, *, force=False):
        if not self.config.data.get("pricing", {}).get("fetch", True):
            return {"status": "disabled", "updated": None, "attempted": None, "prices": {}}
        # Claim the refresh before doing I/O so another process can serve the last
        # snapshot immediately. A failed attempt is also throttled for 24 hours.
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT value FROM memory WHERE scope=?", (PRICE_CACHE,)).fetchone()
            cache = json.loads(row[0]) if row else {"prices": {}, "updated": None}
            now = time.time()
            if cache.get("attempted", float("-inf")) > now - 86400 and (not force or cache.get("status") == "refreshing"):
                return cache
            token = uuid.uuid4().hex
            cache.update(attempted=now, status="refreshing", token=token)
            record(db, PRICE_CACHE, cache)
        try:
            listing = list_models({"url": MODEL_PRESETS["openrouter"].url, "request_timeout": 10}, "")
            prices = {r["id"]: r["prices"] for r in listing["models"] if r.get("prices")}
            if not prices:
                raise ValueError
            cache.update(prices=prices, updated=now, status="ok")
        except (AgentError, ValueError):
            cache["status"] = "unreachable"
        del cache["token"]
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            published = db.execute("""UPDATE memory SET value=?, updated=?
                                      WHERE scope=? AND json_extract(value, '$.token')=?""",
                                   (json.dumps(cache), time.time(), PRICE_CACHE, token))
            if not published.rowcount:
                row = db.execute("SELECT value FROM memory WHERE scope=?", (PRICE_CACHE,)).fetchone()
                return json.loads(row[0])
        return cache

    @capability("read")
    def model_prices(self):
        return self._model_prices(force=False)

    def _model_prices(self, *, force):
        cache = self.cached_model_prices(force=force)
        return {**{k: v for k, v in cache.items() if k != "token"}, "currency": "USD", "unit": "million_tokens",
                "overrides": self.config.data.get("pricing", {}).get("overrides", {})}

    @capability("mutate")
    def refresh_model_prices(self):
        return self._model_prices(force=True)

    @capability("read", group_by={"enum": ["day", "model", "purpose"]})
    def usage_summary(self, since: str | None = None, until: str | None = None, group_by: str = "day", price_key: str | None = None):
        now = datetime.now(timezone.utc).date()
        month = now.replace(day=1)
        end = usage_date(until, now)
        start = usage_date(since, end.replace(day=1))
        if end < start or group_by not in ("day", "model", "purpose"):
            raise AgentError("invalid_arguments", "请检查日期范围和分组。")
        cache = self.cached_model_prices()
        overrides = self.config.data.get("pricing", {}).get("overrides", {})
        dimensions = {"day": ("day",), "model": ("provider", "model"), "purpose": ("purpose",)}[group_by]
        groups, today, this_month, overall = {}, usage_totals(), usage_totals(), usage_totals()
        for row in self.store.usage_groups(start, end, month, now):
            day = date.fromisoformat(row["day"])
            prices = effective_prices(row["provider"], row["model"], cache["prices"], overrides)
            if month <= day <= now:
                add_usage(this_month, row, prices)
            if day == now:
                add_usage(today, row, prices)
            if start <= day <= end:
                key = tuple(row[k] for k in dimensions)
                if key not in groups:
                    groups[key] = {**dict(zip(dimensions, key)), **usage_totals()}
                    if group_by == "model":
                        override = overrides.get("/".join(key), {})
                        groups[key]["catalog_pending"] = bool(price_id(*key) and cache.get("updated") is None and cache["status"] != "disabled")
                        groups[key]["unit_prices"] = prices
                        groups[key]["price_sources"] = {component: "override" if component in override else
                            "local" if row["provider"] == "ollama" else "catalog" for component in prices}
                add_usage(groups[key], row, prices)
                add_usage(overall, row, prices)
        return {"since": start.isoformat(), "until": end.isoformat(), "group_by": group_by, "currency": "USD",
                "timezone": "UTC", "rows": [groups[key] for key in sorted(groups)], "total": overall,
                **({"price_key": price_key, "price_available": self.model_has_prices(*price_key.split("/", 1), cache=cache)}
                   if price_key and "/" in price_key else {}),
                "today": today, "month": this_month, "prices_status": cache["status"]}

    @capability('read')
    def web_shell_status(self):
        """Navigation badge, configuration file state and guide readiness without network or capacity probes."""
        return self._shell_status()

    @capability("read")
    def get_guide_state(self):
        return self.store.recall(GUIDE_STATE)

    @capability("mutate")
    def update_guide_state(self, values: dict, initialize: bool = False, expected_versions: dict | None = None,
                           expected_revision: int | None = None, automation: dict | None = None,
                           settings_revision: str | None = None):
        if not isinstance(values, dict) or type(initialize) is not bool:
            raise AgentError("invalid_arguments", "引导进度格式无效。")
        for key, value in values.items():
            if key in GUIDE_FLAGS:
                valid = type(value) is bool
            else:
                valid = key == "step" and type(value) is int and 0 <= value < 4
            if not valid:
                raise AgentError("invalid_arguments", "引导进度包含未知字段或无效的值。")

        if values.get("inProgress") and not initialize:
            if type(expected_revision) is not int or expected_revision < 0:
                raise AgentError("invalid_arguments", "请提交页面读取的引导进度修订号。")

        reviewed = set()
        if values.get("completed"):
            reviewed = GUIDE_VERSIONS
        elif "skippedServices" in values:
            reviewed = {"serviceVersion"}
        # Only the Web initializer imports a legacy browser record.
        if initialize and CALL_AUDIENCE.get() != "web" and values.keys() - {"inProgress"}:
            raise AgentError("invalid_arguments", "初始化只能开始引导。请另行提交核对过的配置版本。")
        required = set() if initialize else reviewed
        expected = {} if expected_versions is None else expected_versions
        if not isinstance(expected, dict) or expected.keys() != required or any(
                not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value) for value in expected.values()):
            raise AgentError("invalid_arguments", "请提交此步骤核对过的配置指纹。")

        # A stale tab may still believe setup is unfinished; compare against the current settings.
        defer = bool(values.get("inProgress")) and values.keys() <= {"inProgress", "dismissed"} and not initialize
        if automation is not None and (initialize or values != {"completed": True, "dismissed": True, "inProgress": False}):
            raise AgentError("invalid_arguments", "只能在保存并完成引导时提交自动化设置。")
        with self.store.lock("setup"):
            current = {}
            if initialize or reviewed or defer:
                writer = self.settings_file
                writer.refresh_locked()
                writer.require_current_mount()
                if writer.error and reviewed and not initialize:
                    raise AgentError("configuration", "配置加载失败，请检查配置后重新核对。")
                current = guide_versions(writer.config)
                if any(current[key] != value for key, value in expected.items()):
                    raise AgentError("configuration_changed", "配置已更改，请重新核对当前设置。")
            if automation == {}:
                if settings_revision != writer.fingerprint[2]:
                    raise AgentError("configuration_changed", "配置已更改，请重新加载并核对后再保存。")
                saved = self._save_guide_state(values, initialize, current, expected_revision)
                return {**saved, "settings_revision": settings_revision, "download_status": guide_download_status(writer.config)}
            if automation is not None:
                state = self.get_guide_state() or {}
                if expected_revision is not None and state.get("revision", 0) != expected_revision:
                    raise AgentError("invalid_state", "引导进度已更改，请重新加载。")

                def completion(candidate):
                    versions = guide_versions(candidate)
                    if versions["serviceVersion"] != expected["serviceVersion"]:
                        raise AgentError("configuration_changed", "配置已更改，请重新核对当前设置。")
                    # Journal completion with the file replacement so recovery opens sync for the reviewed policy.
                    return {GUIDE_STATE: {**state, **values, **versions, "revision": state.get("revision", 0) + 1}}

                saved = self.save_automation(automation, settings_revision, guide_records=completion)
                return {**self.get_guide_state(), "settings_revision": saved["revision"],
                        "download_status": guide_download_status(writer.config)}
            return self._save_guide_state(values, initialize, current, expected_revision)

    def _save_guide_state(self, values, initialize, current, expected_revision):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT value FROM memory WHERE scope=?", (GUIDE_STATE,)).fetchone()
            state = json.loads(row[0]) if row else {}
            previous = state.copy()
            if CALL_AUDIENCE.get() == "operator" and (initialize or values.get("inProgress")):
                defer_fresh_sync(db, self.settings_file.config.data.get("automation"), time.time())
            fresh = db.execute("SELECT 1 FROM memory WHERE scope='download-sync:fresh-setup'").fetchone()
            if fresh and initialize and values.get("completed"):
                values = {**values, "completed": False, "inProgress": True, "dismissed": False}
            revision = state.get("revision", 0)
            if expected_revision is not None and expected_revision != revision:
                if values.get("inProgress") and values.keys() <= {"inProgress", "dismissed"} and not initialize:
                    return state
                raise AgentError("invalid_state", "引导进度已更改，请重新加载。")
            deferring = values.get("inProgress") and values.keys() <= {"inProgress", "dismissed"} and not initialize
            if deferring and state.get("completed") and state.get("automationVersion") == current.get("automationVersion"):
                return state
            versions = set()
            if not (initialize and row):
                state.update(values)
                if initialize:
                    state["seen"] = True
                if "skippedServices" in values:
                    versions.add("serviceVersion")
                if values.get("completed"):
                    versions.add("automationVersion")
            if values.get("completed") and not initialize:
                # Completing the guide and opening sync must commit together.
                db.execute("DELETE FROM memory WHERE scope='download-sync:fresh-setup'")
            if versions:
                state.update({key: current[key] for key in versions})
            if row is None or state != previous:
                state["revision"] = revision + 1
                record(db, GUIDE_STATE, state)
            return {"state": state, "created": row is None} if initialize else state

    def _pending_group(self, db, group, limit=None, offset=0, *, check=None):
        if group == "proposals":
            return pending_proposals(db, self.config.data, limit, offset)
        if group == "decisions":
            source = """FROM goal_proposals p JOIN goals g ON g.id=p.goal
                        WHERE p.job IS NULL AND p.state='NEEDS_APPROVAL'"""
            fields = "p.id, p.kind, g.id AS goal_id, g.objective, json_extract(g.policy,'$.execution') AS execution"
            order = "g.created DESC, p.id"
        else:
            source = ("FROM jobs WHERE status='FAILED'" if group == "failed" else
                      "FROM jobs WHERE status IN ('NEEDS_APPROVAL','NEEDS_INPUT')")
            fields = "*"
            order = "created DESC, id"
        total = db.execute(f"SELECT count(*) {source}").fetchone()[0]
        if limit is None:
            return total
        page = db.execute(f"SELECT {fields} {source} ORDER BY {order} LIMIT ? OFFSET ?", (limit, offset))
        if group == "decisions":
            rows = [dict(row) for row in page]
        else:
            rows = self._job_page([self.store._job_record(row) for row in page], check)

            def priority(row):
                if row["explanation"] or row["action"] in {"correct", "replan"}:
                    return 0
                return {"placed": 2, "planned": 2, "skipped": 3}.get(row["status"], 1)

            for job in rows:
                body = job.pop("body")
                files = body.get("files") or []
                download = body.get("download") or {}
                job.update(file_count=len(files), first_file=files[0]["path"] if files else None,
                           download_name=download.get("name"), download_instance=download.get("instance"))
                # One decision per job. Prefer an unresolved video to its already reviewed siblings.
                videos = [row for row in job.get("work_rows", ()) if row["video"]]
                approval = TASK_MESSAGES["remainingApproval"].get(job["step"])
                if approval and job["status"] == "NEEDS_APPROVAL" and not job.get("mode_changed"):
                    if placed := next((row for row in videos if row["kind"] == "result"), None):
                        job["next_step"] = approval
                        job["work_rows"] = [placed]
                        continue
                job["work_rows"] = [min(videos, key=priority)] if videos else []
        return {"rows": rows, "total": total}

    @capability("read")
    def task_list_versions(self):
        """Change counters for the visible task lists, without loading tasks or checking files."""
        with self.store.connect() as db:
            db.execute("BEGIN")
            revisions = dict(db.execute("SELECT topic, version FROM list_versions"))
            revisions["audit"] = db.execute("SELECT coalesce(max(id), 0) FROM audit").fetchone()[0]
        return revisions

    @capability("read", group={"enum": list(PENDING_GROUPS)}, limit=PAGE_100, offset=OFFSET)
    def list_pending_items(self, group: str, limit: int = 20, offset: int = 0):
        self.bounds(limit, offset, 100)
        if group not in PENDING_GROUPS:
            raise AgentError("invalid_arguments", "Unknown pending group")
        with self.store.connect() as db:
            db.execute("BEGIN")
            return self._pending_group(db, group, limit, offset)

    @capability("read")
    def work_summary(self):
        """Work awaiting a decision, unresolved storage issues and the latest verified files."""
        with self.store.connect() as db:
            db.execute("BEGIN")
            # History can verify a source through any job or independently executed plan.
            sources = {}
            for job_id, files, plan in self.store.history_sources(db):
                if plan:
                    files = self._plan_refs(files, plan, include_missing=True)
                for ref in files:
                    sources.setdefault((ref["root"], ref["path"]), job_id)
            lookup = self.executor.placement_lookup(sources, with_times=True)
            evidence = {}

            def check(key):
                if key not in evidence:
                    evidence[key] = lookup(key)
                return evidence[key]

            pages = {key: self._pending_group(db, key, 20, check=check) for key in PENDING_GROUPS}
        groups = {key: page["rows"] for key, page in pages.items()}
        remaining = sum(page["total"] - len(page["rows"]) for page in pages.values())
        pending = {job["id"]: job for job in groups.pop("failed") + groups.pop("jobs")}
        report = self.health_report(refresh=False)
        findings = list(report["findings"])
        for name, storage in self.storage_status().items():
            if storage["online"]:
                continue
            missing = storage["status"] == "not_configured"
            field = "library.path" if name == "library" else display(("sources", name))
            if name in self.config.data.get("pathspace", {}).get("roots", {}):
                field = display(("pathspace", "roots", name, "path"))
            page, breadcrumb = field_location(field)
            findings.append({"code": storage["status"], "subject": name,
                             "subject_text": "媒体库" if name == "library" else name,
                             "title": "未配置" if missing else "存储离线",
                             "what": "请设置媒体库目录。" if missing else "无法访问目录，请检查挂载和读取权限。",
                             "settings": {"page": page, "field": field, "breadcrumb": breadcrumb}})

        # Pick destinations in history order before loading the jobs that describe them.
        selected = {}
        for key, job_id in sources.items():
            if Path(key[1]).suffix.lower() in VIDEO and (placement := check(key)) and placement.state == "placed":
                selected.setdefault(placement.target, job_id)
                if len(selected) == 3:
                    break
        jobs = [self.store.job(job_id) for job_id in dict.fromkeys(selected.values())]
        recent = {}
        for job in self._job_page(jobs, evidence.get):
            for row in job["work_rows"]:
                if row["kind"] == "result" and selected.get(row["target"]) == job["id"]:
                    recent.setdefault(row["target"], row)
        return {**groups, "pending": list(pending.values()), "remaining": remaining, "findings": findings,
                "recent": list(recent.values()), "health_summary": report["summary"]}

    def _shell_status(self):
        _, reason = resolve_chat_backend(self.config.data.get("intelligence", {}))
        policy = self._task_policy("manual")
        with self.store.connect() as db:
            db.execute("BEGIN")
            # The badge, the workbench counts and the pending page read the same group queries.
            groups = {group: self._pending_group(db, group) for group in PENDING_GROUPS}
        return {"version": application_version(), "pending_count": sum(groups.values()), "pending_groups": groups,
                "file": self.settings_file.state(), "chat": {"available": reason is None, "reason": reason},
                "storage_configured": bool(self.config.library or self.config.roots),
                "services_configured": any(integration_instances(self.config, kind) for kind in PROBED_KINDS if kind != "model"),
                "mode": self.config.mode, "approval": policy.approval, "execution": policy.execution}

    @capability('read')
    def web_overview(self):
        """Home page summary of policy, chat availability, integrations, jobs and storage."""
        jobs = self.store.job_counts(OVERVIEW_JOB_STATES)
        in_progress = sum(self.store.job_counts(IN_PROGRESS_STATES).values())
        return {**self._shell_status(), "jobs": jobs, "in_progress": in_progress,
                "integrations": self._probe_integrations(), "storage": self.storage_status()}

    @capability("read")
    def harness_status(self):
        workers = self.config.data.get("goals", {}).get("backends", {})
        configured = [("harness", name, worker) for name, worker in workers.items()]
        if not configured:
            return []
        probe = getattr(self.integrations, "probe", None)
        if not probe:
            return [{"kind": "harness", "name": name, "status": "unknown"} for name in workers]
        return self._run_probes(probe, configured)

    def _probe_integrations(self):
        """Probe configured integrations in parallel. Failures are reported per integration, never raised."""
        configured, result = [], []
        for kind in PROBED_KINDS:
            instances = integration_instances(self.config, kind)
            if not instances:
                result.append({"kind": kind, "name": None, "status": "not_configured"})
            configured += [(kind, name, value) for name, value in instances.items()]
        probe = getattr(self.integrations, "probe", None)
        if probe is None or not configured:
            result += [{"kind": kind, "name": name, "status": "configured" if kind == "model" else "unknown"}
                       for kind, name, _ in configured]
        else:
            result += self._run_probes(probe, configured)
        for entry in result:
            if entry["kind"] == "model" and entry["name"] and entry["status"] in {"configured", "reachable"}:
                if self.store.recall(verified_key("model", entry["name"])) == verification_stamp(self.config, "model", entry["name"]):
                    entry["verified"] = True
        order = {kind: index for index, kind in enumerate(PROBED_KINDS)}
        return sorted(result, key=lambda entry: (order[entry["kind"]], entry["name"] or ""))

    @staticmethod
    def _run_probes(probe, configured):
        result = []
        pool = ThreadPoolExecutor(max_workers=min(8, len(configured)), thread_name_prefix="probe")
        try:
            futures = [pool.submit(probe, kind, settings, PROBE_TIMEOUT) for kind, _, settings in configured]
            deadline = time.monotonic() + PROBE_TIMEOUT + 1
            for (kind, name, _), future in zip(configured, futures):
                entry = {"kind": kind, "name": name}
                try:
                    status = future.result(timeout=max(0, deadline - time.monotonic()))
                    entry["status"] = status if status in ("local", "configured") else "reachable"
                except FutureTimeout:
                    entry.update(status="unreachable", code="timeout")
                except Exception as exc:  # a probe reports, it never fails the overview
                    code = getattr(exc, "code", None)
                    code = code if isinstance(code, str) else "probe_failed"
                    unreachable = kind == "model" or code == "remote_unavailable"
                    entry.update(status="unreachable" if unreachable else "error", code=code)
                result.append(entry)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        return result

    def _path_sample(self, root):
        """A video below root to fingerprint in both mount namespaces, as a relative POSIX path."""
        for path, _ in islice(media_files(root), SAMPLE_SCAN_LIMIT):
            if path.suffix.lower() in VIDEO:
                file = path.relative_to(root).as_posix()
                try:
                    if self._resolve_sample(root, file).stat().st_size:
                        return file
                except (AgentError, OSError, RuntimeError):
                    continue
        return None

    @capability('read', audiences=('chat',),
                description="Suggest Compose bind mounts for the storage roots and the path-sample steps that "
                            "verify how TMM, Plex and downloaders see them")
    def suggest_mounts(self):
        """Compose bind mounts MediaAgent needs for its storage roots, and steps to verify consumer paths.

        Host paths come from configured PathSpace storages or recorded mount evidence. Without evidence the
        host path is assumed to equal the container path. Docker itself is never queried.
        """
        inspection = self._path_inspection()
        names = [*self.config.roots, *(["library"] if self.config.library else [])]
        mounts, unresolved, notes = [], [], []
        for name in names:
            local = absolute(str(self.config.library if name == "library" else self.config.roots[name]))
            located = inspection.locate("mediaagent", local)
            if len(located) > 1:
                unresolved.append({"root": name, "reason": "ambiguous_evidence"})
                continue
            if located:
                host, evidence = located[0][1], "path_evidence"
            else:
                host, evidence = local, "assumed_same_path"
            mounts.append({"roots": [name], "source": host, "target": local, "read_only": name != "library",
                           "evidence": evidence})
        if any(mount["evidence"] == "assumed_same_path" for mount in mounts):
            notes.append("host_path_assumed")
        if self.config.link_mode == "hardlink" and len(mounts) > 1 and any(not m["read_only"] for m in mounts):
            sources = [str(m["source"]) for m in mounts if m["read_only"]]
            parent = common_parent([m["source"] for m in mounts])
            shared = str(parent) if parent is not None else "a shared parent"
            notes.append("hardlink_needs_one_mount")
            unresolved.append({"root": "library", "reason": "hardlink_needs_one_mount",
                               "detail": f"Hardlinks cannot cross separate binds. A writable bind of {shared} "
                                         f"would make the read-only sources ({', '.join(sources)}) and any "
                                         "other directories under that parent writable."})
        mounts = [{**mount, "source": str(mount["source"]), "target": str(mount["target"])} for mount in mounts]
        return {"mounts": mounts, "compose": compose_volumes(mounts), "verification": self._path_checks(names),
                "unresolved": unresolved, "notes": notes}

    def _path_checks(self, names):
        """For each consumer view of each root, the path-sample command and verify_path_sample arguments."""
        result, views = [], self.inspect_paths()["roots"]
        for name in names:
            try:
                root = self.files.root(name)
                sample = self._path_sample(root)
            except (AgentError, OSError) as exc:
                result.append({"root": name, "error": getattr(exc, "code", "storage_unavailable")})
                continue
            for candidate in views.get(name, {}).get("candidates", []):
                if candidate["service"] == "mediaagent":
                    continue
                visible = absolute(candidate["visible_path"])
                if sample is not None:
                    visible = visible.joinpath(*Path(sample).parts)
                result.append({
                    "root": name, "consumer": candidate["service"], "visible_path": candidate["visible_path"],
                    "sample": sample,
                    "command": f"mediaagent path-sample {shlex.quote(str(visible))}" if sample else None,
                    "verify_path_sample": {"root": name, "file": sample, "consumer": candidate["service"],
                                           "receipt": "<JSON printed by the command>"} if sample else None,
                    "verified_at": candidate.get("path_sample", {}).get("verified_at")})
        return result
