import re
from dataclasses import asdict, dataclass, field, fields
from enum import StrEnum
from typing import Any, NamedTuple, TypedDict

VIDEO = {".mkv", ".mp4", ".avi", ".mov", ".m4v", ".ts", ".webm", ".mpg", ".wmv", ".m2ts"}
SUBTITLE = {".ass", ".ssa", ".srt", ".vtt", ".sub", ".idx", ".sup"}
MEDIA = VIDEO | SUBTITLE
NUMERIC_SECTION_ID = r"[1-9][0-9]{0,17}"
GUID_SECTION_ID = r"[0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
SECTION_ID = rf"^(?:{NUMERIC_SECTION_ID}|{GUID_SECTION_ID})$"


def valid_section_id(value, server_type=None):
    if not isinstance(value, str):
        return False
    if server_type in ("plex", "emby"):
        return re.fullmatch(NUMERIC_SECTION_ID, value) is not None
    pattern = GUID_SECTION_ID if server_type == "jellyfin" else SECTION_ID
    return re.fullmatch(pattern, value) is not None and bool(value.strip("-0"))


def matches_tmdb_season(record, tmdb_id, season):
    """TMDB may omit these fields on a season or episode, but supplied values must agree."""
    if not isinstance(record, dict):
        return False
    show = record.get("show_id", tmdb_id)
    number = record.get("season_number", season)
    return type(show) is int and show == tmdb_id and type(number) is int and number == season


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


# This order also defines how a path-only or missing job list is supplemented.
PLAN_NOTES = {"conflict": "skipped_items", "review": "needs_review", "skip": "skipped_sources"}


def reviewed_items(plan):
    """Yield each reviewed item with its part, ordinal and original source key."""
    notes = plan.get("notes") or {}
    parts = {"link": plan["items"], **{part: notes.get(key) or () for part, key in PLAN_NOTES.items()}}
    for part, items in parts.items():
        path = "source" if part in ("link", "conflict") else "path"
        for ordinal, item in enumerate(items):
            yield part, ordinal, (item["root"], item[path]), item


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
class BatchDecision:
    planner_status: str | None = None
    question: str | None = None
    question_code: str | None = None
    backend_indices: list[int] | None = None
    review_status: str | None = None
    unexpected_indices: list[int | None] | None = None
    correction: dict[str, list[int]] | None = None

    @classmethod
    def from_record(cls, value):
        return cls(**{f.name: value[f.name] for f in fields(cls) if f.name in value})

    def record(self):
        return {key: value for key, value in vars(self).items() if value is not None}


@dataclass(frozen=True)
class TaskPayload:
    files: tuple[MediaRef, ...] = ()
    policy: TaskPolicy | None = None
    download: dict[str, Any] | None = None
    added: dict[str, Any] | None = None
    request: DownloadRequest | None = None
    step_notes: dict[str, str | dict] | None = None
    review_required: bool = False

    @classmethod
    def from_record(cls, value, *, files=None):
        policy = value.get("task_policy")
        if files is None:
            files = map(MediaRef.from_record, value.get("files", ()))
        return cls(tuple(files), TaskPolicy.from_record(policy) if policy else None, value.get("download"),
                   value.get("added"), DownloadRequest.from_record(value), value.get("step_notes"), value.get("review_required", False))

    def refs(self):
        return [item.record() for item in self.files]

    def record(self):
        return {"files": self.refs(), **self.stored_record()}

    def stored_record(self):
        value = {}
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
        if self.review_required:
            value["review_required"] = True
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
    event_key: str | None = None
    updated: float | None = None
    next_run: float | None = None
    error: str | None = None
    error_details: dict[str, Any] | None = None

    @classmethod
    def from_record(cls, value, *, files=None):
        started = (value.get("error_details") or {}).get("scrape_wait_since")
        if started is None and value["step"] == JobStep.SCRAPE and value["status"] == JobStatus.WAITING_EVENT:
            started = value.get("updated") or value["created"]
        return cls(value["id"], value["goal"], TaskPayload.from_record(value["body"], files=files),
                   JobStatus(value["status"]), JobStep(value["step"]), value["plan"], value["attempts"],
                   value["created"], started, value.get("event_key"), value.get("updated"), value.get("next_run"),
                   value.get("error"), value.get("error_details"))

    def record(self):
        return {**self._columns(), "body": self.task.record()}

    def stored_record(self):
        return {**self._columns(), "body": self.task.stored_record()}

    def _columns(self):
        details = self.error_details
        if self.scrape_wait_since is not None:
            details = {**(details or {}), "scrape_wait_since": self.scrape_wait_since}
        return {"id": self.id, "goal": self.goal, "status": self.status.value,
                "step": self.step.value, "plan": self.plan_id, "attempts": self.attempts, "created": self.created,
                "event_key": self.event_key, "updated": self.updated, "next_run": self.next_run, "error": self.error,
                **({"error_details": details} if details is not None else {})}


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
class FileRecord:
    """A job source and its mutable recognition and review evidence."""
    source: MediaRef
    job_id: str | None = None
    position: int | None = None
    id: int | None = None
    identity: MediaIdentity | None = None
    origin: str | None = None
    review: str | None = None
    candidate: dict[str, Any] | None = None
    proposal: dict[str, Any] | None = None
    rule_hint: dict[str, Any] | None = None
    issue: dict[str, Any] | str | None = None
    skip_reason: str | None = None
    skip_evidence: dict[str, Any] | None = None
    review_reason: str | None = None
    review_detail: str | None = None
    confirmed_identity: MediaIdentity | None = None
    confirmed_at: float | None = None
    preferred_library: str | None = None
    video_index: int | None = None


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
    identity: MediaIdentity | None = None
    library: str | None = None
    video_target: str | None = None
    destination: str | None = None
    existing_work: str | None = None
    link_type: str | None = None
    previous_mode: str | None = None
    previous_link: str | None = None
    relative_link: str | None = None
    links: int | None = None

    @classmethod
    def from_record(cls, value):
        identity = MediaIdentity.from_record(value) if "tmdb_id" in value else None
        return cls(value["root"], value["source"], value["target"], value["mode"], tuple(value["fingerprint"]),
                   identity=identity, link_type=None if identity else value.get("type"),
                   library=value.get("library"), destination=value.get("destination"),
                   existing_work=value.get("existing_work"), video_target=value.get("video_target"),
                   previous_mode=value.get("previous_mode"), previous_link=value.get("previous_link"),
                   relative_link=value.get("relative_link"), links=value.get("links"))

    def record(self):
        value = {"root": self.root, "source": self.source, "target": self.target, "mode": self.mode,
                 "fingerprint": list(self.fingerprint)}
        if self.identity:
            value.update(self.identity.record())
        elif self.link_type is not None:
            value["type"] = self.link_type
        for key in ("library", "destination", "existing_work", "video_target", "previous_mode", "previous_link",
                    "relative_link", "links"):
            if (item := getattr(self, key)) is not None:
                value[key] = item
        return value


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
class OrganizationBody:
    policy: str
    storage: str | None
    task_policy: TaskPolicy | None = None
    ambiguous_existing_works: list[str] | None = None
    has_storage: bool = True
    empty_notes: bool = False
    corrections: list[dict] | None = None
    classifications: list[dict] | None = None

    @classmethod
    def from_record(cls, value):
        policy = value.get("task_policy")
        return cls(value["policy"], value.get("storage"), TaskPolicy.from_record(policy) if policy else None,
                   value.get("notes", {}).get("ambiguous_existing_works"),
                   has_storage="storage" in value, empty_notes=value.get("notes") == {},
                   corrections=value.get("notes", {}).get("corrections"),
                   classifications=value.get("notes", {}).get("classifications"))

    def stored_record(self):
        value = {"policy": self.policy}
        if self.has_storage:
            value["storage"] = self.storage
        if self.task_policy:
            value["task_policy"] = {"approval": self.task_policy.approval, "execution": self.task_policy.execution}
        if self.ambiguous_existing_works is not None:
            value["notes"] = {"ambiguous_existing_works": self.ambiguous_existing_works}
        elif self.empty_notes:
            value["notes"] = {}
        if self.corrections is not None:
            value.setdefault("notes", {})["corrections"] = self.corrections
        if self.classifications is not None:
            value.setdefault("notes", {})["classifications"] = self.classifications
        return value

    def record(self, items, *, skipped=None, skipped_items=None, skipped_sources=None, needs_review=None):
        value = self.stored_record()
        value["items"] = [item.record() for item in items]
        if skipped is not None:
            value["skipped"] = skipped
        if skipped_items is not None:
            value.setdefault("notes", {})["skipped_items"] = [item.record() for item in skipped_items]
        if skipped_sources is not None:
            value.setdefault("notes", {})["skipped_sources"] = skipped_sources
        if needs_review is not None:
            value.setdefault("notes", {})["needs_review"] = needs_review
        return value


class ConversionSkip(TypedDict):
    target: str
    reason: str


@dataclass(frozen=True)
class ConversionBody:
    policy: str
    storage: str | None
    approval_required: bool | None
    skipped: list[ConversionSkip] | None
    omitted: frozenset[str] = frozenset()
    goal_id: str | None = None

    @classmethod
    def from_record(cls, value):
        omitted = frozenset(("storage", "approval_required", "skipped")).difference(value)
        return cls(value["policy"], value.get("storage"), value.get("approval_required", True),
                   value.get("skipped"), omitted, value.get("goal_id"))

    def stored_record(self):
        value = {"policy": self.policy, "storage": self.storage, "approval_required": self.approval_required,
                 "skipped": self.skipped}
        if self.goal_id:
            value["goal_id"] = self.goal_id
        return {k: v for k, v in value.items() if k not in self.omitted}

    def record(self, items):
        return {**self.stored_record(), "items": [item.record() for item in items]}


@dataclass(frozen=True)
class LinkPlan:
    id: str
    kind: str
    status: str
    body: OrganizationBody | ConversionBody
    items: tuple[LinkItem, ...]
    operations: dict[int, str]
    executing_job: str | None = None
    conflicts: dict[str, list[str]] | None = None
    skipped_items: tuple[LinkItem, ...] | None = None
    skipped_sources: list[dict] | None = None
    needs_review: list[dict] | None = None

    @property
    def ignored_sources(self):
        return tuple(MediaRef.from_record(ref) for ref in self.skipped_sources or ()
                     if ref.get("reason") in {"operator", "packaged_extra"})

    @classmethod
    def from_record(cls, value):
        conversion = value["kind"] == "migration"
        body = ConversionBody if conversion else OrganizationBody
        notes = value.get("notes", {})
        return cls(value["id"], value["kind"], value["status"], body.from_record(value),
                   tuple(map(LinkItem.from_record, value["items"])), value["operations"], value.get("executing_job"),
                   None if conversion else value.get("skipped"),
                   tuple(map(LinkItem.from_record, notes["skipped_items"])) if "skipped_items" in notes else None,
                   notes.get("skipped_sources"), notes.get("needs_review"))

    def record(self):
        """Reviewed content only. Execution metadata never enters the plan hash."""
        if isinstance(self.body, ConversionBody):
            return self.body.record(self.items)
        return self.body.record(self.items, skipped=self.conflicts, skipped_items=self.skipped_items,
                                skipped_sources=self.skipped_sources, needs_review=self.needs_review)


@dataclass(frozen=True)
class SubtitleCopyItem:
    input: int
    member: str
    video: str
    language: str
    target: str
    source_fingerprint: list[int]
    video_fingerprint: list[int]
    sha256: str
    extension: str

    def record(self):
        return asdict(self)


@dataclass(frozen=True)
class SubtitleCopyBody:
    policy: str
    files: tuple[MediaRef, ...]
    items: tuple[SubtitleCopyItem, ...]
    goal_id: str | None = None
    legacy: bool = False

    @classmethod
    def from_record(cls, value):
        return cls(value["policy"], tuple(map(MediaRef.from_record, value["files"])),
                   tuple(SubtitleCopyItem(**item) for item in value["items"]), value.get("goal_id"),
                   legacy="goal_id" not in value)

    def record(self):
        value = {"policy": self.policy, "files": [ref.record() for ref in self.files],
                 "items": [item.record() for item in self.items]}
        if not self.legacy:
            value["goal_id"] = self.goal_id
        return value

    stored_record = record
