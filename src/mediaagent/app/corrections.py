"""Explicit, source-scoped corrections for future plans. A save never edits the current job."""

import hashlib

from ..capabilities import capability
from ..config.preferences import correction_match, correction_pattern, validate_corrections
from ..domain import FileRecord, MediaRef
from ..errors import AgentError
from ..i18n import msg
from ..recognition.recognition import media_identity
from ..store.store import encode
from .explanations import correction_text, file_title
from .planning import recognition_request
from .settings import settings_locks


KEY = "preferences.corrections"


def _scope(job):
    """Compare stable identifiers, not titles localized by the current interface."""
    return [job["id"], job["updated"], job["review_version"], [
        (r["root"], r["path"], r["source_revision"], r["candidate"], r["placement"], r["reason"])
        for r in job["work_rows"]
    ]]


def _same_pattern(a, b):
    return a["source"] == b["source"] and a["pattern"].casefold() == b["pattern"].casefold()


class CorrectionService:
    def _correction_job(self, job_id, expected_plan_id, mapping):
        if self.config.mode == "consult":
            raise AgentError("permission_denied", msg("app_consult_resume"))
        index = mapping.get("index") if isinstance(mapping, dict) else None
        if (type(index) is not int or index < 0 or mapping.get("ignore") is not None
                or not {"source", "source_revision", "tmdb_id", "type"} <= mapping.keys()):
            raise AgentError("invalid_mapping", msg("submit_source"))
        job = self.store.job(job_id)
        self._review_details(job)
        if not expected_plan_id or job.get("review_version") != expected_plan_id:
            raise AgentError("plan_changed", msg("files_updated"))
        rows = job["work_rows"]
        if index >= len(rows) or rows[index]["index"] != index or not rows[index]["video"]:
            raise AgentError("invalid_mapping", msg("choose_video"))
        row = rows[index]
        if not row["editable"] or not row["source_revision"]:
            raise AgentError("invalid_state", msg("app_job_edit"))
        if (mapping["source"] != {"root": row["root"], "path": row["path"]}
                or mapping["source_revision"] != row["source_revision"]):
            raise AgentError("plan_changed", msg("source_help"))
        return job, row

    def _correction_preview(self, job_id, expected_plan_id, mapping):
        job, selected = self._correction_job(job_id, expected_plan_id, mapping)
        pattern = correction_pattern(selected["path"], mapping["type"])
        if not pattern:
            raise AgentError("invalid_mapping", msg("correction_pattern"))
        tmdb = self.tmdb()
        chosen, _ = self._verify_correction(tmdb, media_identity(mapping))
        rule = {"source": selected["root"], "pattern": pattern, "type": chosen.kind,
                "tmdb_id": chosen.tmdb_id, "title": chosen.title, "year": chosen.year}
        if chosen.kind == "tv":
            rule["season"] = chosen.season
        rules = self.config.corrections
        previous = next((r for r in rules if _same_pattern(r, rule)), None)
        updated = [rule if r is previous else r for r in rules] if previous else [*rules, rule]
        validate_corrections(updated, self.config.roots)

        items, results = [], []
        for source, row in zip(job["review_files"], job["work_rows"], strict=True):
            if not row["video"]:
                continue
            root, path = row["root"], row["path"]
            candidate = correction_match(rule, root, path)
            before = row["title"] if row["candidate"] else row["status_text"]
            after = before
            if candidate:
                # Use the planner's decision for this file, including clashes with
                # previous corrections, confirmed identities and ignore rules.
                ref = MediaRef.from_record(source)
                matches = [(rule, candidate)]
                for other in updated:
                    if other is not rule and (identity := correction_match(other, root, path)):
                        matches.append((other, identity))
                decision = self._apply_correction(FileRecord(ref), tmdb, matches, self.store.confirmed_identity(ref))
                evidence = decision.rule_hint["correction"]
                verified = decision.identity.record() if decision.identity else None
                results.append((row["index"], verified, evidence))
                after = file_title(verified, path) if verified else correction_text(evidence)
            items.append({"index": row["index"], "root": root, "path": path,
                          "matched": bool(candidate), "before": before, "after": after})

        revision = self.config.fingerprint[2]
        scope = _scope(job)
        token = hashlib.sha256(encode([scope, revision, mapping, rule, results]).encode()).hexdigest()
        return {"rule": rule, "previous": previous, "items": items, "token": token, "revision": revision}, updated, scope

    @capability("read")
    def preview_correction(self, job_id: str, expected_plan_id: str, mapping: dict):
        """Verify a corrected title and preview the matching and unaffected files in this batch."""
        preview, _, _ = self._correction_preview(job_id, expected_plan_id, mapping)
        return preview

    @capability("mutate")
    def save_correction(self, job_id: str, expected_plan_id: str, mapping: dict, token: str):
        """Save a reviewed correction for new plans without approving or editing the source job."""
        # Recheck metadata before taking locks. Under the settings locks re-read the
        # entire source list so a replacement during a provider call aborts the save.
        preview, rules, scope = self._correction_preview(job_id, expected_plan_id, mapping)
        if preview["token"] != token:
            raise AgentError("plan_changed", msg("correction_stale"))
        with settings_locks(self.store):
            job, _ = self._correction_job(job_id, expected_plan_id, mapping)
            if _scope(job) != scope:
                raise AgentError("plan_changed", msg("correction_stale"))
            result = self.save_settings({KEY: rules}, expected_revision=preview["revision"], locks_held=True)
        return {**result, "rule": preview["rule"]}

    @capability("mutate", season={"minimum": 0, "maximum": 99})
    def change_correction(self, rule: dict, expected_revision: str, season: int | None = None, remove: bool = False):
        """Change the destination season of one saved rule or remove it."""
        if not expected_revision or expected_revision != self.config.fingerprint[2]:
            raise AgentError("configuration_changed", msg("revision"))
        rules = list(self.config.corrections)
        index = next((i for i, saved in enumerate(rules) if encode(saved) == encode(rule)), None)
        if index is None:
            raise AgentError("configuration_changed", msg("revision"))
        if remove is True and season is None:
            rules.pop(index)
        elif remove is False and rule["type"] == "tv" and type(season) is int and 0 <= season <= 99:
            tmdb = self.tmdb()
            with recognition_request():
                episodes = tmdb.episodes(rule["tmdb_id"], season)
                first = next((e["episode_number"] for e in episodes if isinstance(e, dict)
                              and type(e.get("episode_number")) is int and e["episode_number"] > 0), None)
            if first is None:
                raise AgentError("invalid_mapping", msg("correction_unverified"))
            work, _ = self._verify_correction(tmdb, {"type": "tv", "tmdb_id": rule["tmdb_id"],
                                                     "season": season, "episodes": [first]})
            rules[index] = {**rule, "season": season, "title": work.title, "year": work.year}
        else:
            raise AgentError("invalid_arguments", msg("correction_change"))
        return self.save_settings({KEY: rules or None}, expected_revision=expected_revision)
