"""Bounded subtitle inventory and archive reads through authorized storage roots."""

import os
import json
import re
import stat
import subprocess
from itertools import islice
from pathlib import Path
from shutil import which
from tempfile import NamedTemporaryFile
from threading import Thread
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from .config import AgentError
from .files import VIDEO, fingerprint, media_files, relative, reparse, walk_error


TEXT = {".ass", ".ssa", ".srt", ".vtt"}
INPUTS = TEXT | {".zip", ".7z"}
MAX_SUBTITLE = 512 * 1024
MAX_ARCHIVE = 64 * 1024 * 1024
LANGUAGE = re.compile(r"[a-z]{2,3}(?:-[A-Z]{2})?")


def language(value):
    if not isinstance(value, str) or not LANGUAGE.fullmatch(value):
        raise AgentError("invalid_arguments", "Expected a subtitle language such as zh-CN or zh-TW")
    return value


def run_7z(arguments, limit):
    try:
        executable = which("7z") or which("7zz")
        if not executable:
            raise FileNotFoundError("7z")
        with subprocess.Popen([str(Path(executable).absolute()), *arguments], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL, env={key: os.environ[key] for key in ("PATH", "SystemRoot", "LANG")
                                                            if key in os.environ}) as process:
            chunks = []

            def read():
                chunks.append(process.stdout.read(limit + 1))
                if len(chunks[0]) > limit and process.poll() is None:
                    process.kill()

            reader = Thread(target=read, daemon=True)
            reader.start()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise AgentError("invalid_archive", "7z exceeded the processing time limit") from None
            finally:
                reader.join()
            if process.returncode or not chunks or len(chunks[0]) > limit:
                raise AgentError("invalid_archive", "7z failed or exceeded the output limit")
            return chunks[0]
    except OSError as exc:
        raise AgentError("missing_dependency", "Install 7-Zip to read .7z subtitle archives") from exc


def member(name, size):
    try:
        path = relative(name)
    except AgentError:
        return None
    if path.suffix.lower() not in TEXT or not 0 < size <= MAX_SUBTITLE or "\n" in name or "\r" in name:
        return None
    return {"member": name, "size": size}


def validate_members(members):
    seen = set()
    for entry in members:
        key = entry["member"].casefold()
        if key in seen:
            raise AgentError("invalid_archive", "Duplicate subtitle member name")
        seen.add(key)
    return members


def list_inputs(path):
    extension = path.suffix.lower()
    size = path.stat().st_size
    if extension not in INPUTS or not 0 < size <= MAX_ARCHIVE:
        raise AgentError("invalid_subtitle", "Expected a supported subtitle file or an archive up to 64 MiB")
    if extension in TEXT:
        return [{"member": "", "size": size}] if size <= MAX_SUBTITLE else []
    members = []
    if extension == ".zip":
        try:
            with ZipFile(path) as archive:
                infos = archive.infolist()
                if len(infos) > 1000:
                    raise AgentError("invalid_archive", "Archive contains too many entries")
                for info in infos:
                    if not info.is_dir() and not info.flag_bits & 1 and not stat.S_ISLNK(info.external_attr >> 16):
                        if entry := member(info.filename, info.file_size):
                            members.append(entry)
        except BadZipFile as exc:
            raise AgentError("invalid_archive", "Invalid ZIP archive") from exc
    else:
        listing = run_7z(["l", "-slt", "-sccUTF-8", "--", str(path)], 2 * 1024 * 1024).decode("utf-8")
        sections = listing.replace("\r\n", "\n").partition("\n----------\n")[2].strip().split("\n\n")
        if len(sections) > 1000:
            raise AgentError("invalid_archive", "Archive contains too many entries")
        for section in sections:
            pairs = [line.split(" = ", 1) for line in section.splitlines()]
            if any(len(pair) != 2 for pair in pairs) or len({pair[0] for pair in pairs}) != len(pairs):
                continue
            row = dict(pairs)
            attributes = row.get("Attributes", "").split()
            if (row.get("Encrypted") == "-" and "Symbolic Link" not in row and "Hard Link" not in row
                    and not any(attr.startswith(("l", "D")) for attr in attributes)
                    and row.get("Size", "").isascii() and row["Size"].isdigit()):
                if entry := member(row.get("Path", ""), int(row["Size"])):
                    members.append(entry)
    return validate_members(members)


def read_member(path, name, members):
    match = next((item for item in members if item["member"] == name), None)
    if match is None:
        raise AgentError("invalid_subtitle", "Subtitle member is unavailable")
    ext = Path(name or path.name).suffix.lower()
    if not name:
        with path.open("rb") as handle:
            content = handle.read(MAX_SUBTITLE + 1)
    elif path.suffix.lower() == ".zip":
        with ZipFile(path) as archive, archive.open(name) as handle:
            content = handle.read(MAX_SUBTITLE + 1)
    else:
        content = run_7z(["x", "-so", "-spd", "-sccUTF-8", f"-i!{name}", "--", str(path)], MAX_SUBTITLE)
    if not 0 < len(content) == match["size"] <= MAX_SUBTITLE or b"\0" in content:
        raise AgentError("invalid_subtitle", "Subtitle is not a supported text track")
    sample = content[:65536].lower()
    if ((ext in {".ass", ".ssa"} and b"[events]" not in sample)
            or (ext == ".vtt" and not content.removeprefix(b"\xef\xbb\xbf").startswith(b"WEBVTT"))
            or (ext == ".srt" and b"-->" not in sample)):
        raise AgentError("invalid_subtitle", "Subtitle contents do not match the track format")
    return ext, content


def inventory(root, directory, languages, limit, offset):
    page = islice(((path, info) for path, info in media_files(directory) if path.suffix.lower() in VIDEO),
                 offset, offset + limit)
    rows = []
    directories = {}
    for video, _ in page:
        present = set()
        if video.parent not in directories:
            directories[video.parent] = [path for path in video.parent.iterdir() if path.suffix.lower() in TEXT]
        for path in directories[video.parent]:
            if path.stem == video.stem and path.is_file():
                present.add("und")
            if not path.name.startswith(video.stem + "."):
                continue
            suffix = path.stem[len(video.stem) + 1:]
            if path.is_file():
                present.add(suffix or "und")
        rows.append({"video": video.relative_to(root).as_posix(), "external": sorted(present),
                     "missing_external": [item for item in languages if item not in present],
                     "embedded_checked": False, "accessible": video.is_file()})
    return rows


def input_file(service, ref):
    if not isinstance(ref, dict) or set(ref) != {"root", "path"} or not isinstance(ref["root"], str):
        raise AgentError("invalid_arguments", "Subtitle inputs require a source root and relative path")
    if ref["root"] == "uploads":
        root = service.config.state / "subtitle-uploads"
        if not root.is_dir() or reparse(root.lstat()):
            raise AgentError("not_found", "Subtitle upload directory is unavailable")
    else:
        ref = service.refs([ref])[0]
        root = service.files.root(ref["root"])
    path = service.files.file(root, ref["path"])
    return path, fingerprint(path.stat())


def discover(root, directory, limit, offset):
    def entries():
        for folder, children, files in os.walk(directory, onerror=walk_error):
            folder = Path(folder)
            children[:] = sorted(child for child in children if not reparse((folder / child).lstat()))
            for name in sorted(files):
                path = folder / name
                if path.suffix.lower() not in INPUTS:
                    continue
                entry = path.lstat()
                if stat.S_ISREG(entry.st_mode) and not reparse(entry):
                    yield path.relative_to(root).as_posix()
    return list(islice(entries(), offset, offset + limit))


def stage(service, name, stream):
    name = relative(name)
    if len(name.parts) != 1 or name.suffix.lower() not in INPUTS:
        raise AgentError("invalid_subtitle", "Expected a supported subtitle upload filename")
    root = service.config.state / "subtitle-uploads"
    root.mkdir(mode=0o700, exist_ok=True)
    if reparse(root.lstat()):
        raise AgentError("unsafe_path", "Unsafe subtitle upload directory")
    filename = f"{uuid4().hex}-{name.name}"
    temp = None
    try:
        with NamedTemporaryFile(dir=root, delete=False) as handle:
            temp = Path(handle.name)
            remaining = MAX_ARCHIVE
            while chunk := stream.read(min(1024 * 1024, remaining + 1)):
                remaining -= len(chunk)
                if remaining < 0:
                    raise AgentError("invalid_subtitle", "Subtitle upload exceeds 64 MiB")
                handle.write(chunk)
            if remaining == MAX_ARCHIVE:
                raise AgentError("invalid_subtitle", "Empty subtitle upload")
        os.link(temp, root / filename)
        return {"root": "uploads", "path": filename}
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def embedded_tracks(video):
    try:
        result = subprocess.run([
            "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "s",
            "-show_entries", "stream=index,codec_name:stream_tags=language,title", "-of", "json", str(video),
        ], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=15,
            env={key: os.environ[key] for key in ("PATH", "SystemRoot", "LANG") if key in os.environ})
        data = json.loads(result.stdout)
    except FileNotFoundError as exc:
        raise AgentError("missing_dependency", "Install ffprobe for embedded subtitle checks") from exc
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise AgentError("invalid_media", "Unable to inspect embedded subtitle tracks") from exc
    return [{"index": track.get("index"), "codec": track.get("codec_name"),
             "language": track.get("tags", {}).get("language"), "label": track.get("tags", {}).get("title")}
            for track in data.get("streams", [])[:256]]
