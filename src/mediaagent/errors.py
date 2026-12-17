import json
from enum import StrEnum
from functools import cache
from pathlib import Path


@cache
def settings_catalog():
    """Shared field labels and diagnostics used by settings and integration errors."""
    path = Path(__file__).parent / "interfaces/web/static/settings-catalog.json"
    return json.loads(path.read_text(encoding="utf-8"))


class ErrorCode(StrEnum):
    AUTH_FAILED = "auth_failed"
    MODEL_NOT_FOUND = "model_not_found"
    NO_TOOL_CALL = "no_tool_call"
    NO_TOOL_SUPPORT = "no_tool_support"
    UNREACHABLE = "unreachable"
    INVALID_RESPONSE = "invalid_response"
    AUTHENTICATION = "authentication"
    BACKEND_UNAVAILABLE = "backend_unavailable"
    BACKEND_WAITING = "backend_waiting"
    BUSY = "busy"
    CONFIRMATION_REQUIRED = "confirmation_required"
    CONFIGURATION = "configuration"
    CONFIGURATION_CHANGED = "configuration_changed"
    DATABASE_VERSION = "database_version"
    DECISION_BUDGET = "decision_budget"
    DOWNLOAD_CHANGED = "download_changed"
    DOWNLOAD_DENIED = "download_denied"
    DOWNLOAD_FAILED = "download_failed"
    DOWNLOAD_TIMEOUT = "download_timeout"
    DUPLICATE_MEDIA = "duplicate_media"
    QBITTORRENT_FILE_MISSING = "qbittorrent_file_missing"
    FILE_UNAVAILABLE = "file_unavailable"
    SIZE_CHANGED = "size_changed"
    EMPTY_COLLECTION = "empty_collection"
    INVALID_ARCHIVE = "invalid_archive"
    INVALID_ARGUMENTS = "invalid_arguments"
    INVALID_DATA = "invalid_data"
    INVALID_DECISION = "invalid_decision"
    INVALID_DOWNLOAD_DATA = "invalid_download_data"
    INVALID_MAPPING = "invalid_mapping"
    INVALID_MEDIA = "invalid_media"
    INVALID_PASSWORD = "invalid_password"
    INVALID_PATH = "invalid_path"
    INVALID_STATE = "invalid_state"
    INVALID_SUBTITLE = "invalid_subtitle"
    HARDLINK_CROSS_MOUNT = "hardlink_cross_mount"
    IO_ERROR = "io_error"
    MISSING_DEPENDENCY = "missing_dependency"
    NOT_FOUND = "not_found"
    PAL_PROBE_FAILED = "pal_probe_failed"
    PAL_REVISION = "pal_revision"
    PERMISSION_DENIED = "permission_denied"
    PLAN_IMPACT = "plan_impact"
    PLAN_CHANGED = "plan_changed"
    PLEX_PENDING = "plex_pending"
    POLICY_CHANGED = "policy_changed"
    PROBE_FAILED = "probe_failed"
    PROBE_TIMEOUT = "probe_timeout"
    RATE_LIMITED = "rate_limited"
    REMOTE_ERROR = "remote_error"
    REMOTE_QUOTA = "remote_quota"
    REMOTE_UNAVAILABLE = "remote_unavailable"
    ROLLBACK_CHANGED = "rollback_changed"
    SCRAPE_FAILED = "scrape_failed"
    SCRAPE_UNRESOLVED = "scrape_unresolved"
    SOURCE_CHANGED = "source_changed"
    STORAGE_CHANGED = "storage_changed"
    STORAGE_UNAVAILABLE = "storage_unavailable"
    TARGET_CHANGED = "target_changed"
    TARGET_CONFLICT = "target_conflict"
    TEMPORARY_CONFLICT = "temporary_conflict"
    TMM_BUSY = "tmm_busy"
    TMM_PENDING = "tmm_pending"
    UNMAPPED_DOWNLOAD = "unmapped_download"
    UNSAFE_PATH = "unsafe_path"
    UPLOAD_TOO_LARGE = "upload_too_large"
    VERIFICATION_FAILED = "verification_failed"


class AgentError(Exception):
    def __init__(self, code: ErrorCode | str, message: str, *, details=None):
        super().__init__(message)
        self.details = details
        self.code = ErrorCode(code)


class SourceOwned(AgentError):
    def __init__(self, owner):
        self.owner_job_id = owner
        super().__init__("invalid_state", settings_catalog()["taskMessages"]["sourceOwned"].format(job=owner),
                         details={"owner_job_id": owner, "hint": "source_owned"})


class PlanImpact(AgentError):
    def __init__(self, count, token):
        super().__init__("plan_impact", settings_catalog()["planImpact"]["warning"].format(count=count),
                         details={"count": count, "token": token})


class HardlinkCrossMount(AgentError):
    def __init__(self, source_root, library, *, exdev=False):
        cause = "创建硬链接时系统返回 EXDEV。" if exdev else "预检发现两端的挂载 ID 不同。"
        super().__init__(ErrorCode.HARDLINK_CROSS_MOUNT,
                         f"下载源 {source_root}，媒体库 {library}。{cause}"
                         "硬链接要求源文件和媒体库在同一个挂载中。请将共同的上级目录整体可写挂载到容器。"
                         "若已整体挂载，请确认两端位于同一文件系统。使用 Btrfs 时还须位于同一子卷。"
                         '也可改用软链接（[library] link_mode = "symlink"）。')


class SettingError(AgentError):
    """A setting key and a diagnostic safe to display without its value."""

    def __init__(self, code, location, reason):
        super().__init__(code, f"{location}: {reason}")
        self.location = location


class RedirectConfirmation(SettingError):
    def __init__(self, key, acknowledgement):
        super().__init__("permission_denied", key, "更改地址将向新端点发送现有凭据，请明确确认。")
        self.acknowledgement = acknowledgement
