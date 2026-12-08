"""Summaries for the WebUI home page and for finishing setup: container mounts and path verification.

Relies on Service attributes: config, store, files and integrations, plus _task_policy() from TaskService
and storage_status(), inspect_paths() and _path_inspection() from InspectionService.
"""

import json
import shlex
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from itertools import islice
from pathlib import Path

from ..capabilities import capability
from ..config import AgentError
from ..domain import VIDEO
from ..library.files import media_files
from ..paths.topology import absolute
from .chat import resolve_chat_backend

SAMPLE_SCAN_LIMIT = 500  # media files looked at per root when choosing a path sample
PROBE_TIMEOUT = 3  # seconds each integration gets to answer the home page probe
PROBED_KINDS = ("qbittorrent", "tmdb", "tmm", "plex", "model")
OVERVIEW_JOB_STATES = ("NEEDS_APPROVAL", "NEEDS_INPUT", "RUNNING", "FAILED")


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

    @capability('read')
    def web_overview(self):
        """Home page summary of policy, chat availability, integrations, jobs and storage."""
        policy = self._task_policy("manual")
        _, reason = resolve_chat_backend(self.config.data.get("intelligence", {}))
        return {"mode": self.config.mode, "approval": policy.approval, "execution": policy.execution,
                "chat": {"available": reason is None, "reason": reason},
                "integrations": self._probe_integrations(), "jobs": self.store.job_counts(OVERVIEW_JOB_STATES),
                "storage": self.storage_status()}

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
