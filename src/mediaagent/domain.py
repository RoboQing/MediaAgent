import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, NamedTuple

VIDEO = {".mkv", ".mp4", ".avi", ".mov", ".m4v", ".ts", ".webm", ".mpg", ".wmv", ".m2ts"}
SUBTITLE = {".ass", ".ssa", ".srt", ".vtt", ".sub", ".idx", ".sup"}
MEDIA = VIDEO | SUBTITLE
PLEX_SECTION_ID = r"^[1-9][0-9]{0,17}$"


def valid_section_id(value):
    return isinstance(value, str) and re.fullmatch(PLEX_SECTION_ID, value) is not None


@dataclass(frozen=True)
class MediaRef:
    root: str
    path: str
    fingerprint: tuple[int, ...] | None = None
    size: int | None = None
    index: int | None = None
    source_changed: bool = False

    @classmethod
    def from_record(cls, value):
        fingerprint = value.get("fingerprint")
        return cls(value["root"], value["path"], tuple(fingerprint) if fingerprint is not None else None,
                   value.get("size"), value.get("index"), value.get("source_changed", False))

    def record(self):
        value = {"root": self.root, "path": self.path}
        if self.fingerprint is not None:
            value["fingerprint"] = list(self.fingerprint)
        if self.source_changed:
            value["source_changed"] = True
        if self.size is not None:
            value["size"] = self.size
        if self.index is not None:
            value["index"] = self.index
        return value


class Placement(NamedTuple):
    state: str = "absent"
    target: str | None = None
    job_id: str | None = None
    skip_reason: str | None = None
    item: dict | None = None
    at: float | None = None


class JobStatus(StrEnum):
    READY = "READY"
    RUNNING = "RUNNING"
    WAITING_EVENT = "WAITING_EVENT"
    NEEDS_INPUT = "NEEDS_INPUT"
    NEEDS_APPROVAL = "NEEDS_APPROVAL"
    DRY_RUN = "DRY_RUN"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class JobStep(StrEnum):
    DOWNLOAD = "download"
    DOWNLOAD_WAIT = "download_wait"
    ADDED_WAIT = "added_wait"
    PLAN = "plan"
    APPLY = "apply"
    ROLLBACK = "rollback"
    SCRAPE = "scrape"
    REFRESH = "refresh"
    VERIFY = "verify"
    DONE = "done"


@dataclass(frozen=True)
class TaskPolicy:
    approval: str
    execution: str
    trigger: str = "legacy"
    explicit: tuple[str, ...] = field(default=(), compare=False)

    attributes: dict[str, Any] | None = field(default=None, compare=False)
    settings_mode: str | None = field(default=None, compare=False)

    @property
    def mode(self):
        return "dry_run" if self.execution == "dry_run" else self.approval

    @classmethod
    def from_record(cls, value):
        trigger = value.get("trigger", "legacy")
        return cls(value["approval"], value["execution"], trigger, tuple(value.get("explicit", ())),
                   value.get("attributes"), value.get("settings_mode"))

    def stored_record(self):
        return {**self.record(), "explicit": list(self.explicit),
                **({"attributes": self.attributes} if self.attributes is not None else {}),
                **({"settings_mode": self.settings_mode} if self.settings_mode else {})}

    def record(self):
        return {"approval": self.approval, "execution": self.execution, "trigger": self.trigger}


@dataclass(frozen=True)
class DownloadRequest:
    resource_id: str
    torrent_hash: str
    size: int
    instance: str
    policy_version: str

    @classmethod
    def from_record(cls, value):
        if "resource_id" not in value:
            return None
        return cls(value["resource_id"], value["hash"], value["size"], value["instance"], value["policy"])

    def record(self):
        return {"resource_id": self.resource_id, "hash": self.torrent_hash, "size": self.size,
                "instance": self.instance, "policy": self.policy_version}


@dataclass(frozen=True)
class TaskPayload:
    files: tuple[MediaRef, ...] = ()
    policy: TaskPolicy | None = None
    download: dict[str, Any] | None = None
    added: dict[str, Any] | None = None
    request: DownloadRequest | None = None
    step_notes: dict[str, str] | None = None

    @classmethod
    def from_record(cls, value):
        policy = value.get("task_policy")
        return cls(tuple(MediaRef.from_record(file) for file in value.get("files", ())),
                   TaskPolicy.from_record(policy) if policy else None, value.get("download"),
                   value.get("added"), DownloadRequest.from_record(value), value.get("step_notes"))

    def refs(self):
        return [item.record() for item in self.files]

    def record(self):
        value = {"files": self.refs()}
        if self.policy is not None:
            value["task_policy"] = self.policy.stored_record()
        if self.download is not None:
            value["download"] = self.download
        if self.added is not None:
            value["added"] = self.added
        if self.request is not None:
            value.update(self.request.record())
        if self.step_notes:
            value["step_notes"] = self.step_notes
        return value


@dataclass(frozen=True)
class Job:
    id: str
    goal: str
    task: TaskPayload
    status: JobStatus
    step: JobStep
    plan_id: str | None
    attempts: int
    created: float
    scrape_wait_since: float | None = None

    @classmethod
    def from_record(cls, value):
        started = (value.get("error_details") or {}).get("scrape_wait_since")
        if started is None and value["step"] == JobStep.SCRAPE and value["status"] == JobStatus.WAITING_EVENT:
            started = value.get("updated") or value["created"]
        return cls(value["id"], value["goal"], TaskPayload.from_record(value["body"]), JobStatus(value["status"]),
                   JobStep(value["step"]), value["plan"], value["attempts"], value["created"], started)


@dataclass(frozen=True)
class MediaIdentity:
    kind: str
    tmdb_id: int
    title: str
    year: int
    season: int | None = None
    episodes: tuple[int, ...] = ()
    aliases: tuple[str, ...] = ()
    edition: str | None = None

    @classmethod
    def from_record(cls, row):
        return cls(row["type"], row["tmdb_id"], row["title"], row["year"], row.get("season"),
                   tuple(row.get("episodes", ())), tuple(row.get("aliases", ())), row.get("edition"))

    def record(self):
        value = {"type": self.kind, "tmdb_id": self.tmdb_id, "title": self.title, "year": self.year}
        if self.season is not None:
            value.update(season=self.season, episodes=list(self.episodes))
        if self.aliases:
            value["aliases"] = list(self.aliases)
        if self.edition is not None:
            value["edition"] = self.edition
        return value


@dataclass(frozen=True)
class ExcludedWork:
    kind: str
    tmdb_id: int


@dataclass(frozen=True)
class LinkItem:
    root: str
    source: str
    target: str
    mode: str
    fingerprint: tuple[int, ...]
    details: dict[str, Any]

    @classmethod
    def from_record(cls, value):
        return cls(value["root"], value["source"], value["target"], value["mode"], tuple(value["fingerprint"]),
                   {key: item for key, item in value.items()
                    if key not in ("root", "source", "target", "mode", "fingerprint")})

    def record(self):
        return {"root": self.root, "source": self.source, "target": self.target, "mode": self.mode,
                "fingerprint": list(self.fingerprint), **self.details}


JOURNAL_STATES = {
    "ready": set(),
    "applying": {"applying", "applied", "preexisting"},
    "applied": {"applied", "preexisting"},
    "rolling_back": {"applying", "applied", "preexisting", "reverting", "reverted"},
    "rolled_back": {"preexisting", "reverted"},
}


def valid_journal(status, size, operations):
    """The executor records a contiguous prefix, complete once the plan is applied."""
    count = len(operations)
    return (count <= size and (status != "applied" or count == size)
            and operations.keys() == set(range(count))
            and status in JOURNAL_STATES and set(operations.values()) <= JOURNAL_STATES[status])


@dataclass(frozen=True)
class LinkPlan:
    id: str
    kind: str
    status: str
    policy: str
    storage: str | None
    items: tuple[LinkItem, ...]
    operations: dict[int, str]
    ignored_sources: tuple[MediaRef, ...] = ()

    @classmethod
    def from_record(cls, value):
        return cls(value["id"], value["kind"], value["status"], value["policy"], value.get("storage"),
                   tuple(map(LinkItem.from_record, value["items"])), value["operations"],
                   tuple(MediaRef.from_record(ref) for ref in value.get("notes", {}).get("skipped_sources", [])
                         if ref.get("reason") in {"operator", "packaged_extra"}))
