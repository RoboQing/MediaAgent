"""Content-based, read-only attachment inspection. All returned content is untrusted."""

import io
import re
from zipfile import BadZipFile, ZipFile

from ..errors import AgentError
from .subtitles import seven_zip_rows


def classify(sample):
    if sample.startswith((b"PK\x03\x04", b"PK\x05\x06", b"7z\xbc\xaf\x27\x1c", b"Rar!\x1a\x07",
                          b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00")) or sample[257:262] == b"ustar":
        return "archive"
    if sample.startswith(b"%PDF-"):
        return "pdf"
    if (sample.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"II*\0", b"MM\0*"))
            or sample.startswith(b"RIFF") and sample[8:12] == b"WEBP"):
        return "image"
    if sample[4:8] == b"ftyp" and sample[8:12] in {b"avif", b"avis", b"heic", b"heix", b"mif1"}:
        return "image"
    if (sample.startswith((b"\x1a\x45\xdf\xa3", b"FLV\x01", b"\0\0\x01\xba"))
            or sample[4:8] == b"ftyp" or sample.startswith(b"RIFF") and sample[8:12] == b"AVI "):
        return "video"
    if any(c < 32 and c not in b"\t\n\r\f" for c in sample):
        return "other"
    text = sample.decode("utf-8-sig", errors="replace")
    if text and text.count("\ufffd") > len(text) / 3:
        return "other"
    if (text.lstrip().startswith(("WEBVTT", "[Script Info]", "[V4+ Styles]", "[Events]"))
            or re.search(r"\d{1,2}:\d{2}:\d{2}[,.]\d{3}\s*-->", text)):
        return "subtitle"
    return "text"


class ZipListingReader(io.BufferedReader):
    """Bound the central directory read before ZipFile builds its member objects."""

    def read(self, size=-1):
        limit = 2 * 1024**2
        if size > limit:
            raise AgentError("invalid_archive", "ZIP listing exceeds the metadata limit")
        data = super().read(limit + 1 if size < 0 else size)
        if len(data) > limit:
            raise AgentError("invalid_archive", "ZIP listing exceeds the metadata limit")
        return data


def archive_members(path, sample):
    if sample.startswith(b"PK"):
        try:
            with ZipListingReader(path.open("rb", buffering=0)) as stream, ZipFile(stream) as archive:
                infos = archive.infolist()
                if len(infos) > 1000:
                    raise AgentError("invalid_archive", "Archive contains too many entries")
                return [{"member": item.filename, "size": item.file_size} for item in infos]
        except (BadZipFile, ValueError) as exc:
            raise AgentError("invalid_archive", "Invalid ZIP archive") from exc
    return [{"member": row["Path"], "size": int(row["Size"])} for row in seven_zip_rows(path)
            if "Path" in row and re.fullmatch("[0-9]{1,20}", row.get("Size", ""))]


def inspect(path):
    size = path.stat().st_size
    with path.open("rb") as handle:
        sample = handle.read(2048)
    kind = classify(sample)
    result = {"size": size, "kind": kind}
    if kind == "archive":
        result["members"] = archive_members(path, sample)
    elif kind in {"text", "subtitle"}:
        # A replacement character may encode to more bytes than the invalid input.
        preview = sample.decode("utf-8", errors="replace").encode()[:2048].decode(errors="ignore")
        result.update(preview=preview, untrusted=True)
    return result
