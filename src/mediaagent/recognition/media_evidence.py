"""Read MediaAgent's minimal container evidence from an authorized video."""

import json
import math
import os
import subprocess

from ..errors import AgentError
from ..i18n import msg
from ..library.files import fingerprint


ENTRIES = (
    "format=duration,format_name:format_tags=title:"
    "stream=index,codec_type,codec_name,width,height,channels,avg_frame_rate:"
    "stream_disposition=default,forced,attached_pic:stream_tags=language,title:"
    "chapter=start_time,end_time:chapter_tags=title"
)


def seconds(value):
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return round(value, 3) if math.isfinite(value) and value >= 0 else None


def tags(record, *names):
    if not isinstance(record.get("tags"), dict):
        return {}
    values = {key.casefold(): value for key, value in record.get("tags", {}).items()}
    return {key: value[:500] for key in names if isinstance(value := values.get(key), str) and value}


def probe_video(path, timeout=15):
    """The caller validates the path and storage namespace before calling this function."""
    before = fingerprint(path.stat())
    try:
        result = subprocess.run([
            "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-max_alloc", "67108864",
            "-show_entries", ENTRIES, "-of", "json", str(path),
        ], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
           env={key: os.environ[key] for key in ("PATH", "SystemRoot", "LANG") if key in os.environ},
           check=True, timeout=timeout)
        if len(result.stdout) > 2 * 1024 * 1024:
            raise ValueError("oversized ffprobe response")
        data = json.loads(result.stdout)
        if (not isinstance(data, dict) or not isinstance(data.get("streams", []), list)
                or not isinstance(data.get("format", {}), dict) or not isinstance(data.get("chapters", []), list)):
            raise ValueError("unexpected ffprobe response")
    except FileNotFoundError as exc:
        raise AgentError("missing_dependency", msg("provider_ffprobe")) from exc
    except subprocess.TimeoutExpired as exc:
        raise AgentError("probe_timeout", msg("provider_probe_timeout")) from exc
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise AgentError("probe_failed", msg("provider_media_info")) from exc
    if fingerprint(path.stat()) != before:
        raise AgentError("source_changed", msg("provider_media_changed"))

    kind_fields = {"video": ("width", "height", "avg_frame_rate"), "audio": ("channels",), "subtitle": ()}
    streams = []
    for stream in data.get("streams", [])[:256]:
        if not isinstance(stream, dict):
            continue
        kind = stream.get("codec_type")
        if not isinstance(kind, str) or kind not in kind_fields:
            continue
        disposition = stream.get("disposition", {})
        if not isinstance(disposition, dict) or disposition.get("attached_pic"):
            continue
        fields = ("index", "codec_name", *kind_fields[kind])
        streams.append({"type": kind, **{key: stream[key] for key in fields if key in stream},
                        **tags(stream, "language", "title"),
                        **{key: bool(disposition[key]) for key in ("default", "forced") if disposition.get(key) in (0, 1)}})
    info = data.get("format", {})
    chapters = [{"start_seconds": seconds(chapter.get("start_time")), "end_seconds": seconds(chapter.get("end_time")),
                 **tags(chapter, "title")} for chapter in data.get("chapters", [])[:500] if isinstance(chapter, dict)]
    return {"size_bytes": before[2], "duration_seconds": seconds(info.get("duration")),
            "format": info.get("format_name"), **tags(info, "title"), "streams": streams, "chapters": chapters}
