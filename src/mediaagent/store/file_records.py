"""Version 3 source records, decisions and reviewed operations."""

import json
from dataclasses import fields, replace

from ..i18n import msg
from ..domain import PLAN_NOTES, FileRecord, MediaIdentity, MediaRef, reviewed_items
from ..errors import AgentError


def create_schema(db):
    """Create job files and immutable plan entries in the startup transaction."""
    db.execute("""CREATE TABLE file_records (
        id INTEGER PRIMARY KEY,
        job_id TEXT REFERENCES jobs(id),
        position INTEGER,
        root TEXT NOT NULL,
        path TEXT NOT NULL,
        fingerprint TEXT,
        size INTEGER,
        download_index INTEGER,
        source_changed INTEGER NOT NULL DEFAULT 0,
        identity TEXT,
        origin TEXT,
        review TEXT,
        candidate TEXT,
        proposal TEXT,
        rule_hint TEXT,
        issue TEXT,
        skip_reason TEXT,
        skip_evidence TEXT,
        review_reason TEXT,
        review_detail TEXT,
        confirmed_identity TEXT,
        confirmed_at REAL,
        preferred_library TEXT,
        video_index INTEGER,
        CHECK ((job_id IS NULL) = (position IS NULL)),
        CHECK (position >= 0),
        UNIQUE (job_id, position),
        UNIQUE (job_id, root, path)
    )""")
    db.execute("""CREATE TABLE plan_items (
        plan_id TEXT NOT NULL REFERENCES plans(id),
        part TEXT NOT NULL CHECK (part IN ('link', 'conflict', 'skip', 'review')),
        ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
        root TEXT NOT NULL,
        path TEXT NOT NULL,
        fingerprint TEXT,
        item TEXT NOT NULL,
        PRIMARY KEY (plan_id, part, ordinal)
    )""")
    db.execute("CREATE INDEX plan_items_source ON plan_items(root, path, plan_id)")
    db.execute("CREATE INDEX file_records_source ON file_records(root, path, fingerprint)")


_IDENTITIES = ("identity", "confirmed_identity")
_JSON = ("fingerprint", *_IDENTITIES, "candidate", "proposal", "rule_hint", "issue", "skip_evidence")


def save_record(db, record: FileRecord) -> FileRecord:
    """Allocate a row once and edit the same row on correction."""
    from .store import encode

    source = record.source
    values = {f.name: getattr(record, f.name) for f in fields(FileRecord) if f.name not in ("id", "source")}
    values.update(root=source.root, path=source.path, fingerprint=source.fingerprint, size=source.size,
                  download_index=source.index, source_changed=source.source_changed)
    for key in _IDENTITIES:
        if values[key] is not None:
            values[key] = values[key].record()
    for key in _JSON:
        if values[key] is not None:
            values[key] = encode(values[key])
    if record.id is None:
        columns = ", ".join(values)
        params = ", ".join("?" for _ in values)
        cursor = db.execute(f"INSERT INTO file_records ({columns}) VALUES ({params})", tuple(values.values()))
        return replace(record, id=cursor.lastrowid)
    assignments = ", ".join(f"{key}=?" for key in values)
    result = db.execute(f"UPDATE file_records SET {assignments} WHERE id=?", (*values.values(), record.id))
    if not result.rowcount:
        raise AgentError("not_found", msg("fs_unknown_record"))
    return record


def file_record(row) -> FileRecord:
    values = dict(row)
    for key in _JSON:
        if values[key] is not None:
            values[key] = json.loads(values[key])
    for key in _IDENTITIES:
        if values[key] is not None:
            values[key] = MediaIdentity.from_record(values[key])
    source = MediaRef.from_record({
        "root": values.pop("root"), "path": values.pop("path"), "fingerprint": values.pop("fingerprint"),
        "size": values.pop("size"), "index": values.pop("download_index"),
        "source_changed": bool(values.pop("source_changed")),
    })
    return FileRecord(source=source, **values)


def confirmed_identity(db, source: MediaRef) -> MediaIdentity | None:
    """Recognition reuse requires the original reference and the same file version."""
    from .store import encode

    row = db.execute("""SELECT confirmed_identity FROM file_records
                        WHERE root=? AND path=? AND fingerprint=? AND confirmed_identity IS NOT NULL
                        ORDER BY confirmed_at DESC, id DESC LIMIT 1""",
                     (source.root, source.path, encode(source.fingerprint))).fetchone()
    return MediaIdentity.from_record(json.loads(row[0])) if row else None


def job_records(db, job_id):
    return [file_record(row) for row in db.execute(
        "SELECT * FROM file_records WHERE job_id=? ORDER BY position", (job_id,))]


def archive_confirmation(db, row):
    if row.confirmed_identity is not None:
        save_record(db, FileRecord(row.source, confirmed_identity=row.confirmed_identity,
                                   confirmed_at=row.confirmed_at))


def unpair_replaced_video(row, changed):
    """A subtitle's manual pairing and inherited skip belong to a particular video."""
    owner = (row.skip_evidence or {}).get("video_index")
    if row.video_index in changed or owner in changed:
        return replace(row, video_index=None, skip_reason=None, skip_evidence=None)
    return row


def save_sources(db, job_id, files, *, video_indices: dict[int, int] | None = None):
    incoming = {}
    for source in files:
        key = source.root, source.path
        if key in incoming:
            raise AgentError("invalid_download_data", msg("fs_duplicate_source"))
        incoming[key] = source
    rows = job_records(db, job_id)
    changed = set()
    for row in rows:
        new = incoming.get((row.source.root, row.source.path))
        if new is None or (row.source.fingerprint and new.fingerprint and row.source.fingerprint != new.fingerprint):
            changed.add(row.position)
    position = 0
    for row in rows:
        source = incoming.pop((row.source.root, row.source.path), None)
        if source is None:
            if row.confirmed_identity is None:
                db.execute("DELETE FROM file_records WHERE id=?", (row.id,))
            else:
                db.execute("UPDATE file_records SET job_id=NULL, position=NULL WHERE id=?", (row.id,))
            continue
        if source.fingerprint is None and row.source.fingerprint is not None:
            source = row.source
        if source.fingerprint != row.source.fingerprint:
            archive_confirmation(db, row)
            save_record(db, FileRecord(source, job_id, position, row.id))
        else:
            current = unpair_replaced_video(row, changed)
            if current is not row or row.source != source or row.position != position:
                save_record(db, replace(current, source=source, position=position))
        position += 1
    for index, source in enumerate(incoming.values(), position):
        save_record(db, FileRecord(source, job_id, index, video_index=(video_indices or {}).get(index)))


def write_decision(db, job_id, record, previous, now):
    """Resolve the row within this job. A replacement keeps the position, not the old decisions."""
    if record.job_id not in (None, job_id) or (record.id is not None and (not previous or record.id != previous.id)):
        raise AgentError("plan_changed", msg("files_updated"))
    record = replace(record, job_id=job_id, id=previous.id if previous else None)
    if previous:
        if previous.source.fingerprint != record.source.fingerprint:
            archive_confirmation(db, previous)
        elif previous.confirmed_identity and record.confirmed_identity is None:
            record = replace(record, confirmed_identity=previous.confirmed_identity, confirmed_at=previous.confirmed_at)
    if record.confirmed_identity and record.confirmed_at is None:
        record = replace(record, confirmed_at=now)
    if previous != record:
        save_record(db, record)


def skipped_records(records):
    """A subtitle follows a skip only while its video is still skipped in the same job."""
    skipped = [r for r in records if r.skip_reason]
    positions = {(r.job_id, r.position) for r in skipped}
    for row in skipped:
        owner = (row.skip_evidence or {}).get("video_index")
        if owner is None or (row.job_id, owner) in positions:
            yield row


def decision(batch, records):
    """Project the public recognition report from one batch and its ordered file decisions."""
    from .store import source_revision

    result = dict(batch)
    if "backend_indices" in batch:
        result["rule_hints"] = {}
    if "review_status" in batch:
        result.update(verified_mappings=[], file_issues={})
    for row in records:
        source, index = row.source.record(), row.position
        if row.source.fingerprint and (row.candidate is not None or row.rule_hint is not None):
            revision = source_revision(source)
            if row.candidate is not None:
                result.setdefault("verified_mappings", []).append(
                    {**row.candidate, "index": index, "source_revision": revision})
            if row.rule_hint is not None:
                result.setdefault("rule_hints", {})[str(index)] = {**row.rule_hint, "source_revision": revision}
        if row.proposal is not None:
            result.setdefault("proposal", []).append({**row.proposal, "index": index})
        if row.issue is not None:
            result.setdefault("file_issues", {})[str(index)] = row.issue
        if row.review_reason:
            result.setdefault("deferred", []).append(
                {**source, "reason": row.review_reason, "detail": row.review_detail or ""})
    for row in skipped_records(records):
        result.setdefault("skipped_sources", []).append(
            {**row.source.record(), **(row.skip_evidence or {}), "reason": row.skip_reason})
    return result


def split_plan(body):
    """Move only the ordered lists out of the exact body used for hashing."""
    stored = body.copy()
    del stored["items"]
    if notes := stored.get("notes"):
        remaining = {k: v for k, v in notes.items() if k not in PLAN_NOTES.values() or not v}
        if remaining:
            stored["notes"] = remaining
        else:
            del stored["notes"]
    return stored, list(reviewed_items(body))


def save_parts(db, plan_id, parts):
    from .store import encode

    for part, ordinal, key, item in parts:
        stamp = item.get("fingerprint")
        db.execute("""INSERT INTO plan_items(plan_id, part, ordinal, root, path, fingerprint, item)
                      VALUES (?,?,?,?,?,?,?)""",
                   (plan_id, part, ordinal, *key,
                    encode(stamp) if stamp is not None else None, encode(item)))


def reviewed_record(record, part, item):
    if record.source.fingerprint is None and item.get("fingerprint"):
        record = replace(record, source=replace(record.source, fingerprint=tuple(item["fingerprint"])))
    skip = part == "skip"
    review = part == "review"
    identity = MediaIdentity.from_record(item) if part in ("link", "conflict") and "tmdb_id" in item else None
    evidence = None
    if skip:
        evidence = {k: item[k] for k in item.keys() - MediaRef.from_record(item).record().keys() - {"reason"}}
    return replace(record, identity=identity, skip_reason=item["reason"] if skip else None,
                   skip_evidence=evidence or None, review_reason=item["reason"] if review else None,
                   review_detail=item.get("detail") if review else None)


def select_plan(db, job_id, plan_id):
    """Use the selected plan's results only for matching, already admitted sources."""
    if plan_id is None:
        return
    rows = db.execute("""SELECT f.*, i.part, i.item FROM jobs j
                         JOIN file_records f ON f.job_id=j.id
                         JOIN plans p ON p.id=? AND p.kind='organization'
                         JOIN plan_items i ON i.plan_id=p.id AND i.root=f.root AND i.path=f.path
                           AND (f.fingerprint IS NULL OR i.fingerprint IS f.fingerprint)
                         WHERE j.id=? AND j.plan IS NOT p.id AND NOT f.source_changed""", (plan_id, job_id))
    for row in rows:
        values = dict(row)
        part, raw = values.pop("part"), values.pop("item")
        record = file_record(values)
        revised = reviewed_record(record, part, json.loads(raw))
        if revised != record:
            save_record(db, revised)


def load_parts(db, plans):
    """Restore the ordered parts for one plan or a batch of pending plans."""
    for body in plans.values():
        body["items"] = []
    for plan, part, item in db.execute("""SELECT plan_id, part, item FROM plan_items
            WHERE plan_id IN (SELECT value FROM json_each(?)) ORDER BY plan_id, part, ordinal""",
                                      (json.dumps(list(plans)),)):
        body = plans[plan]
        if part == "link":
            body["items"].append(json.loads(item))
        else:
            body.setdefault("notes", {}).setdefault(PLAN_NOTES[part], []).append(json.loads(item))
