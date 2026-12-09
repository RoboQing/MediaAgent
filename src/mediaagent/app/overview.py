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
from ..config.file_service import record
from ..config.proposals import pending_proposals
from ..domain import TaskPolicy, VIDEO
from ..intelligence import MODEL_PRESETS, list_models
from ..library.files import media_files
from ..paths.topology import absolute
from .chat import resolve_chat_backend

SAMPLE_SCAN_LIMIT = 500  # media files looked at per root when choosing a path sample
PROBE_TIMEOUT = 3  # seconds each integration gets to answer the home page probe
PROBED_KINDS = ("qbittorrent", "tmdb", "tmm", "plex", "model")
OVERVIEW_JOB_STATES = ("NEEDS_APPROVAL", "NEEDS_INPUT", "RUNNING", "FAILED")


PENDING_GROUPS = ("jobs", "failed", "proposals", "decisions")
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
    def usage_summary(self, since: str | None = None, until: str | None = None, group_by: str = "day"):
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
                        groups[key]["unit_prices"] = prices
                        groups[key]["price_sources"] = {component: "override" if component in override else
                            "local" if row["provider"] == "ollama" else "catalog" for component in prices}
                add_usage(groups[key], row, prices)
                add_usage(overall, row, prices)
        return {"since": start.isoformat(), "until": end.isoformat(), "group_by": group_by, "currency": "USD",
                "timezone": "UTC", "rows": [groups[key] for key in sorted(groups)], "total": overall,
                "today": today, "month": this_month, "prices_status": cache["status"]}

    @capability('read')
    def web_shell_status(self):
        """Navigation badge, configuration file state and guide readiness without network or capacity probes."""
        return self._shell_status()

    def _pending_group(self, db, group, limit=None, offset=0):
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
            fields = """id, goal, status, step, plan, error, created,
                        json_extract(body,'$.download.name') AS download_name,
                        json_array_length(body,'$.files') AS file_count,
                        json_extract(body,'$.task_policy') AS policy"""
            order = "created DESC, id"
        total = db.execute(f"SELECT count(*) {source}").fetchone()[0]
        if limit is None:
            return total
        rows = [dict(row) for row in db.execute(f"SELECT {fields} {source} ORDER BY {order} LIMIT ? OFFSET ?",
                                                (limit, offset))]
        if group != "decisions":
            for row in rows:
                policy = row.pop("policy")
                row["resolved_policy"] = (TaskPolicy.from_record(json.loads(policy)) if policy else
                                          self._task_policy("legacy")).record()
                row["file_count"] = row["file_count"] or 0
        return {"rows": rows, "total": total}

    @capability("read", group={"enum": list(PENDING_GROUPS)}, limit=PAGE_100, offset=OFFSET)
    def list_pending_items(self, group: str, limit: int = 20, offset: int = 0):
        self.bounds(limit, offset, 100)
        if group not in PENDING_GROUPS:
            raise AgentError("invalid_arguments", "Unknown pending group")
        with self.store.connect() as db:
            db.execute("BEGIN")
            return self._pending_group(db, group, limit, offset)

    def _shell_status(self):
        _, reason = resolve_chat_backend(self.config.data.get("intelligence", {}))
        policy = self._task_policy("manual")
        with self.store.connect() as db:
            db.execute("BEGIN")
            pending = sum(self._pending_group(db, group) for group in PENDING_GROUPS)
        return {"version": application_version(), "pending_count": pending,
                "file": self.settings_file.state(), "chat": {"available": reason is None, "reason": reason},
                "storage_configured": bool(self.config.library or self.config.roots),
                "services_configured": any(self.config.data.get(kind) for kind in PROBED_KINDS if kind != "model"),
                "mode": self.config.mode, "approval": policy.approval, "execution": policy.execution}

    @capability('read')
    def web_overview(self):
        """Home page summary of policy, chat availability, integrations, jobs and storage."""
        jobs = self.store.job_counts(OVERVIEW_JOB_STATES)
        return {**self._shell_status(), "jobs": jobs,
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
            if kind == "model":
                backends = self.config.data.get("intelligence", {}).get("backends")
                instances = backends if isinstance(backends, dict) else {}
            else:
                settings = self.config.data.get(kind) or {}
                instances = settings if kind == "qbittorrent" else ({"default": settings} if settings else {})
            if not instances:
                result.append({"kind": kind, "name": None, "status": "not_configured"})
            configured += [(kind, name, value) for name, value in instances.items()]
        probe = getattr(self.integrations, "probe", None)
        if probe is None or not configured:
            result += [{"kind": kind, "name": name, "status": "configured" if kind == "model" else "unknown"}
                       for kind, name, _ in configured]
        else:
            result += self._run_probes(probe, configured)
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
