from enum import StrEnum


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
    IO_ERROR = "io_error"
    MISSING_DEPENDENCY = "missing_dependency"
    NOT_FOUND = "not_found"
    PAL_PROBE_FAILED = "pal_probe_failed"
    PAL_REVISION = "pal_revision"
    PERMISSION_DENIED = "permission_denied"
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
    TMM_PENDING = "tmm_pending"
    UNMAPPED_DOWNLOAD = "unmapped_download"
    UNSAFE_PATH = "unsafe_path"
    UPLOAD_TOO_LARGE = "upload_too_large"
    VERIFICATION_FAILED = "verification_failed"


class AgentError(Exception):
    def __init__(self, code: ErrorCode | str, message: str):
        super().__init__(message)
        self.code = ErrorCode(code)


class SettingError(AgentError):
    """A setting key and a diagnostic safe to display without its value."""

    def __init__(self, code, location, reason):
        super().__init__(code, f"{location}: {reason}")
        self.location = location


class RedirectConfirmation(SettingError):
    def __init__(self, key, acknowledgement):
        super().__init__("permission_denied", key, "更改地址将向新端点发送现有凭据，请明确确认。")
        self.acknowledgement = acknowledgement
