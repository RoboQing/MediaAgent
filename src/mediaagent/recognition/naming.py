"""Filename fields for reviewed identities. Only the quality field needs media inspection."""

from ..config.preferences import NAME_FIELD
from ..errors import AgentError, SettingError
from ..i18n import msg
from ..library.files import fingerprint, readable_stat
from ..paths.validation import relative
from .media_evidence import probe_video


def quality_label(streams):
    videos = [stream for stream in streams if isinstance(stream, dict) and stream.get("type") == "video"
              and not stream.get("attached_pic")
              and all(type(stream.get(k)) is int and 0 < stream[k] <= 65535 for k in ("width", "height"))]
    if not videos:
        return "unknown"
    stream = max(videos, key=lambda s: (s.get("default") is True, s["width"] * s["height"]))
    return f"{stream['width']}x{stream['height']}"


def source_values(files, ref, work, template):
    quality = source_quality(files, ref) if "{quality}" in template else ""
    return filename_values(work, quality)


def source_quality(files, ref):
    path = files.file(files.root(ref.root), ref.path)
    if tuple(fingerprint(readable_stat(path))) != ref.fingerprint:
        raise AgentError("source_changed", msg("provider_changed_video", path=ref.path))
    try:
        return quality_label(probe_video(path, timeout=10)["streams"])
    except AgentError as exc:
        if exc.code not in {"missing_dependency", "probe_timeout", "probe_failed"}:
            raise
        # make_items checks the source fingerprint again after a failed probe.
        return "unknown"


def filename_values(work, quality=""):
    values = {"title": work.title, "year": str(work.year), "tmdb_id": str(work.tmdb_id), "quality": quality}
    if work.kind == "movie":
        values["edition"] = " {edition-" + work.edition + "}" if work.edition else ""
    else:
        values["season"] = f"{work.season:02d}"
        values["episodes"] = "-".join(f"E{n:02d}" for n in work.episodes)
    return values


def checked_filename(kind, name, extension):
    """Check the complete component, including the extension or subtitle language suffix."""
    result = name + extension
    try:
        if name and "/" not in result and len(result.encode()) <= 255:
            relative(name)
            relative(result)
            return result
    except (AgentError, UnicodeError):
        pass
    raise SettingError("invalid_path", "preferences." + kind, msg("naming_invalid"))


def render_filename(path, work, template, values):
    name = NAME_FIELD.sub(lambda field: values[field[1]], template).strip()
    return checked_filename(work.kind, name, path.suffix.lower())
