"""Recognition and link-plan creation from source file references.

Relies on Service attributes: config, store, files, executor and router, plus tmdb() from
ConfigurationService.
"""

from contextlib import contextmanager
from dataclasses import replace
import hashlib
from http.client import HTTPException
from pathlib import Path
from ..i18n import language, msg
from ..capabilities import REFS, capability
from ..config import AgentError
from ..config.preferences import correction_match, match_ignore
from ..domain import MEDIA, SUBTITLE, VIDEO, ExcludedWork, FileRecord, LinkPlan, MediaIdentity, MediaRef, OrganizationBody
from ..library.duplicates import existing_work_dirs
from ..library.files import fingerprint, readable_stat
from ..paths.validation import relative, source_relative
from ..intelligence import DecisionRequest
from ..recognition.recognition import (identity, make_items, media_identity, parse, recognize, rule_risks,
                                       subtitle_pairs, verify_backend_mappings)
from ..store.file_records import unpair_replaced_video
from ..store.store import encode, source_revision
from .explanations import TASK_MESSAGES, correction_text, explain, hint_question, unresolved_question
from .library import explain_mount_warning
from .secrets import public_diagnostic_path
from .uploads import upload_path


PARTIAL_REVIEW = ("\nThe proposal covers only the files it lists. The others stay in the download directory for "
                  "operator review; judge only the proposed decisions.")




@contextmanager
def recognition_request():
    try:
        yield
    except AgentError as exc:
        exc.details = {**(exc.details or {}), "recognition_failed": True}
        raise
    except (OSError, HTTPException) as exc:
        raise AgentError("remote_unavailable", msg("app_recognition_timeout"),
                         details={"recognition_failed": True}) from exc
    except Exception as exc:
        raise AgentError("invalid_response", msg("app_invalid_recognition"),
                         details={"recognition_failed": True}) from exc


class PlanningService:
    """Resolve media identities and prepare organization plans."""

    def refs(self, files, *, allow_uploads=False):
        if not isinstance(files, list) or not 1 <= len(files) <= 2000:
            raise AgentError("invalid_arguments", msg("app_source_refs"))
        result = []
        seen = set()
        for entry in files:
            if allow_uploads and isinstance(entry, dict) and entry.get("root") == "uploads":
                upload_path(self, entry)
            elif isinstance(entry, dict) and entry.get("root") in self.config.roots:
                source_relative(entry.get("path"))
            else:
                raise AgentError("invalid_arguments", msg("app_source_root"))
            key = (entry["root"], entry["path"])
            if key in seen:
                raise AgentError("invalid_arguments", msg("app_source_duplicate"))
            seen.add(key)
            result.append(MediaRef(*key).record())
        return result

    @capability('propose', audiences=('mcp',), files=REFS)
    def create_plan(self, files: list[dict], mappings: list[dict] | None = None):
        return self.executor.review_mounts(self._plan(self.refs(files), mappings))

    @staticmethod
    def _guess(match):
        return {key: value for key, value in match.record().items() if key not in ("aliases", "edition")}

    def _refresh_plan_sources(self, refs, *, unavailable=None):
        """Pin sources to their observed files and return indices whose prior evidence changed."""
        changed = set()
        for index, ref in enumerate(refs):
            if Path(ref["path"]).suffix.lower() not in MEDIA:
                continue
            try:
                if ref["root"] not in self.config.roots:
                    raise AgentError("unmapped_download", msg("app_source_root"))
                path = self.files.file(self.files.root(ref["root"]), ref["path"])
                observed = fingerprint(path.stat() if unavailable is None else readable_stat(path))
            except (AgentError, OSError) as exc:
                if unavailable is None:
                    raise
                unavailable[index] = getattr(exc, "code", "file_unavailable")
                continue
            current = {**ref, "fingerprint": observed}
            if ref.get("source_changed") or "fingerprint" in ref and ref["fingerprint"] != observed:
                changed.add(index)
                if Path(ref["path"]).suffix.lower() in VIDEO:
                    current["source_changed"] = True
            refs[index] = current
        return changed

    def _job_plan(self, job, refs, mappings=None, *, preview=False, review_token=None, approve=False):
        """Only a reviewed revision may change the files' decisions or start a write."""
        try:
            return self._plan(refs, mappings, job, preview=preview, review_token=review_token, approve=approve)
        except AgentError as exc:
            if exc.code == "source_changed" and not preview:
                changed = self._refresh_plan_sources(refs)
                if changed:
                    if review_token or any(m.get("index") in changed and "source_revision" in m for m in mappings or []):
                        raise AgentError("plan_changed", msg("source_help")) from exc
                    return self._changed_review(refs, changed)
            raise

    @staticmethod
    def _changed_review(refs, changed):
        paths = ", ".join(refs[i]["path"] for i in sorted(changed))
        return {"status": "needs_input", "unresolved": sorted(changed),
                "question": msg("source_changed", paths=paths, help=msg("source_help"))}

    @staticmethod
    def _check_mapping_source(candidate, ref):
        if "source" in candidate and candidate["source"] != {k: ref[k] for k in ("root", "path")}:
            raise AgentError("source_changed", msg("list_changed"))
        if "source_revision" in candidate and candidate["source_revision"] != source_revision(ref):
            raise AgentError("plan_changed", msg("source_help"))

    @staticmethod
    def _manual_identity(tmdb, candidate):
        with recognition_request():
            if tmdb is None:
                raise AgentError("configuration", msg("tmdb_required"))
            try:
                return identity(tmdb, candidate, candidate.get("tmdb_id"))
            except AgentError as exc:
                if exc.code == "invalid_mapping" or getattr(exc, "http_status", None) == 404:
                    reason = (exc.details or {}).get("mapping_error")
                    message = TASK_MESSAGES["mappingErrors"].get(reason, TASK_MESSAGES["checkMapping"])
                    raise AgentError("invalid_mapping", message) from exc
                raise

    def _source_records(self, task_id, refs):
        saved = self.store.records(task_id) if task_id else []
        records = []
        for index, ref in enumerate(refs):
            source = MediaRef.from_record(ref)
            row = saved[index] if index < len(saved) else None
            if row and (source.root, source.path) == (row.source.root, row.source.path):
                if not source.fingerprint or row.source.fingerprint == source.fingerprint:
                    records.append(row)
                    continue
            records.append(FileRecord(source, task_id, index))
        return records

    def _edit_records(self, records, refs, mappings, tmdb, unavailable, changed):
        if not isinstance(mappings, list):
            raise AgentError("invalid_mapping", msg("app_mapping_list"))
        selected = set()
        for edit in mappings:
            i = edit.get("index") if isinstance(edit, dict) else None
            if type(i) is not int or not 0 <= i < len(refs) or i in selected:
                raise AgentError("invalid_mapping", msg("app_mapping_index"))
            selected.add(i)
            if i in unavailable:
                if "source_revision" in edit:
                    raise AgentError("file_unavailable", msg("restore_access"))
                continue
            ref, row = refs[i], records[i]
            self._check_mapping_source(edit, ref)
            if i in changed:
                if "source_revision" not in edit:
                    continue
                changed.remove(i)
                ref.pop("source_changed", None)
                row = replace(row, source=MediaRef.from_record(ref))
            suffix = Path(ref["path"]).suffix.lower()
            if suffix in SUBTITLE and "video_index" in edit:
                owner = edit["video_index"]
                if owner is not None and (type(owner) is not int or not 0 <= owner < len(refs)
                        or refs[owner]["root"] != ref["root"] or Path(refs[owner]["path"]).suffix.lower() not in VIDEO
                        or Path(refs[owner]["path"]).parent != Path(ref["path"]).parent):
                    raise AgentError("invalid_mapping", msg("same_folder_video"))
                records[i] = replace(row, video_index=owner)
                continue
            if suffix not in VIDEO:
                raise AgentError("invalid_mapping", msg("choose_video"))
            library = edit.get("library", row.preferred_library)
            if library is not None and not isinstance(library, str):
                raise AgentError("invalid_mapping", msg("choose_sublibrary"))
            row = replace(row, preferred_library=library or None, review_reason=None, review_detail=None)
            correction = (row.rule_hint or {}).get("correction")
            if correction and ("ignore" in edit or "tmdb_id" in edit):
                prior = row.identity.record() if row.identity else row.rule_hint.get("rule_guess", {})
                if edit.get("ignore") is True or "tmdb_id" not in edit or media_identity(prior) != media_identity(edit):
                    row = replace(row, rule_hint=None)
                else:
                    accepted = {key: value for key, value in correction.items() if key != "risks"}
                    row = replace(row, rule_hint={"correction": accepted})
            if edit.get("ignore") is True:
                row = replace(row, identity=None, review="ignore", origin="operator", skip_reason="operator", skip_evidence=None)
            elif edit.get("ignore") is False and "tmdb_id" not in edit:
                row = replace(row, identity=None, review="restored", origin=None, skip_reason=None, skip_evidence=None,
                              candidate=None if (row.candidate or {}).get("ignore") else row.candidate)
            elif "tmdb_id" in edit or "library" not in edit or not row.identity:
                prior = row.identity.record() if row.identity else row.candidate or {}
                if (edit.get("type") == "movie" and "edition" not in edit and prior.get("edition")
                        and prior.get("tmdb_id") == edit.get("tmdb_id")):
                    edit = {**edit, "edition": prior["edition"]}
                match = self._manual_identity(tmdb, edit)
                row = replace(row, identity=match, review="confirmed", origin="operator", skip_reason=None,
                              skip_evidence=None, confirmed_identity=match, confirmed_at=None)
            records[i] = row
        return selected

    def _ignore_rule(self, row):
        return match_ignore(self.config.ignore_rules, row.source.root, row.source.path,
                            filters=self.config.enabled_filters)

    @staticmethod
    def _apply_ignore_rule(row, rule):
        return replace(row, origin="rule", skip_reason="packaged_extra", skip_evidence={"rule": rule},
                       review_reason=None, review_detail=None)

    def _verify_correction(self, tmdb, mapping):
        """Preview and planning verify the file's own episodes with the same provider checks."""
        if tmdb is None:
            raise AgentError("configuration", msg("tmdb_required"))
        try:
            with recognition_request():
                match = identity(tmdb, mapping, mapping.get("tmdb_id"), respect_content_filter=True)
                return match, rule_risks(tmdb, match, self.config.verify_rules)
        except AgentError as exc:
            if exc.code == "invalid_mapping" or getattr(exc, "http_status", None) == 404:
                restricted = (exc.details or {}).get("mapping_error") == "adult_content"
                reason = "correction_restricted" if restricted else "correction_unverified"
                code = "invalid_mapping"
            else:
                reason, code = "correction_unavailable", "remote_unavailable"
            raise AgentError(code, msg(reason), details={"correction_reason": reason}) from exc

    def _apply_correction(self, row, tmdb, matches, confirmed):
        rule, mapping = matches[0]
        evidence = {"rule": rule}
        if "episodes" in mapping:
            evidence["episodes"] = mapping["episodes"]
        hint = {"correction": evidence}
        row = replace(row, origin="correction", rule_hint=hint)
        if len(matches) > 1:
            evidence.update(reason="correction_ambiguous", other=matches[1][0])
        elif ignored := self._ignore_rule(row):
            evidence.update(reason="correction_ignore_conflict", ignored=ignored)
        elif confirmed and media_identity(confirmed.record()) != mapping:
            evidence.update(reason="correction_cache_conflict", other=confirmed.record())
        else:
            try:
                match, risks = self._verify_correction(tmdb, mapping)
            except AgentError as exc:
                evidence["reason"] = (exc.details or {}).get("correction_reason", "tmdb_required")
                return row
            if confirmed and confirmed.edition:
                match = replace(match, edition=confirmed.edition)
            if not risks:
                return replace(row, identity=match)
            evidence["risks"] = risks
            hint["rule_guess"] = match.record()
        return row

    def _recognize(self, row, tmdb, goal, inherit):
        if row.review and row.origin != "inherited":
            # A regenerated plan relies on the operator's choice, even if the saved rule is gone.
            if (row.rule_hint or {}).get("correction"):
                return replace(row, rule_hint=None)
            return row
        confirmed = row.identity if row.origin == "inherited" else None
        row = FileRecord(row.source, row.job_id, row.position, row.id, preferred_library=row.preferred_library)
        matches = [(rule, mapping) for rule in self.config.corrections
                   if (mapping := correction_match(rule, row.source.root, row.source.path))]
        if inherit or matches:
            confirmed = self.store.confirmed_identity(row.source)
        if matches:
            return self._apply_correction(row, tmdb, matches, confirmed)
        if confirmed:
            return replace(row, identity=confirmed, origin="inherited", review="confirmed")
        if rule := self._ignore_rule(row):
            return self._apply_ignore_rule(row, rule)
        if goal != "organize_and_scrape":
            return row
        parsed = parse(Path(row.source.path).stem)
        try:
            match = recognize(tmdb, parsed)
        except AgentError as exc:
            if exc.code != "invalid_mapping":
                raise
            return replace(row, rule_hint={"rule_guess": parsed, "risks": ["rule_error"], "rule_error": str(exc)})
        if isinstance(match, ExcludedWork):
            return replace(row, origin="rule", skip_reason="adult_content",
                           skip_evidence={"type": match.kind, "tmdb_id": match.tmdb_id})
        if not match:
            return row
        risks = rule_risks(tmdb, match, self.config.verify_rules)
        if risks:
            return replace(row, rule_hint={"rule_guess": self._guess(match), "risks": risks})
        return replace(row, identity=match, origin="rule")

    @staticmethod
    def _resolved(records, videos):
        return {i: records[i].identity or "ignore" for i in videos if records[i].identity or records[i].skip_reason}

    def _identify(self, refs, records, videos, pairs, tmdb, task_id, goal, inherit):
        task_type = "complex_collection" if len(videos) > 1 else "recognition"
        for i in videos:
            records[i] = self._recognize(records[i], tmdb, goal, inherit)
        # A retry cannot undo an operator's skip or ask the model to skip a restored file again.
        excluded = {i for i in videos if records[i].skip_reason == "packaged_extra"
                    or records[i].review in {"ignore", "restored"} or records[i].origin == "correction"}
        videos = [i for i in videos if i not in excluded]
        unresolved = sorted(set(videos) - self._resolved(records, videos).keys())
        if not unresolved or not task_id:
            return {}, unresolved
        # A numbering offset can affect all files in a collection.
        rules = [i for i in videos if records[i].origin == "rule" and records[i].identity]
        if rules and self.router.available(task_type):
            for i in rules:
                hint = {"rule_guess": self._guess(records[i].identity), "risks": ["collection_context"]}
                records[i] = replace(records[i], identity=None, rule_hint=hint)
            unresolved = sorted(unresolved + rules)
        hints = {i: records[i].rule_hint for i in videos if records[i].rule_hint}
        question = hint_question(hints, refs) if hints else ""
        batch = {"planner_status": "requested", "question": question, "backend_indices": unresolved}
        if inherit:
            # Model requests may wait or fail. Commit rule skips with their subtitles
            # only once the batch has a main video in _finish_plan.
            provisional = [replace(row, skip_reason=None) if row.skip_reason == "packaged_extra" else row
                           for row in records]
            self.store.save_decisions(task_id, provisional, batch)
        excluded.update(i for i, (owner, _) in pairs.items() if owner in excluded)
        parents = {Path(ref["path"]).parent.as_posix() for i, ref in enumerate(refs) if i not in excluded}
        context = [{"index": i, "name": Path(ref["path"]).name, "source": ref["root"],
                    **({"path": ref["path"]} if len(parents) > 1 else {}), **hints.get(i, {})}
                   for i, ref in enumerate(refs) if i not in excluded]
        if len(parents) == 1:
            goal += f"\nSource collection directory: {next(iter(parents))}"
        request = DecisionRequest(task_id, goal, context, unresolved)
        result = self.router.solve(request, task_type)
        if not (result.mappings or result.question or self.router.available(task_type)):
            batch.update({"question_code": "no_recognition_model"})
            question = msg("no_model") + (" " if language() == "en" else "") + (
                question or unresolved_question(refs, unresolved))
        batch.update(planner_status=result.status, question=result.question or question)
        if result.status not in {"resolved", "needs_input"}:
            return batch, unresolved
        return self._verify_result(tmdb, request, task_type, result, batch, refs, records, videos, excluded)

    def _verify_result(self, tmdb, request, task_type, result, batch, refs, records, videos, excluded):
        allowed = set(request.unresolved)
        current = self._resolved(records, videos)
        entries = [m for m in result.mappings if type(m.get("index")) is not int or m["index"] not in excluded]
        matched, skips, issues, unexpected = verify_backend_mappings(tmdb, entries, allowed, refs, current)
        proposed = {m["index"]: m for m in entries if type(m.get("index")) is int}
        rejected = sorted(i for i in issues if proposed[i].get("ignore") is not True)
        if rejected and not unexpected:
            feedback = "\nYour previous mappings for these files failed verification. Correct them or omit them:\n" + \
                "\n".join(f"index {i}: {encode(media_identity(proposed[i]))}: {issues[i]}" for i in rejected)
            retry = self.router.solve(replace(request, goal=request.goal + feedback, unresolved=rejected), task_type)
            if retry.status == "waiting":
                raise AgentError("backend_waiting", msg("app_review_again"))
            if retry.status == "failed":
                raise AgentError("invalid_decision", msg("app_correction_failed"))
            corrections = [m for m in retry.mappings if type(m.get("index")) is int and m["index"] in rejected]
            fixed, revised, errors, _ = verify_backend_mappings(tmdb, corrections, set(rejected), refs, {**current, **matched})
            proposed.update({m["index"]: m for m in corrections})
            matched.update(fixed)
            skips.update(revised)
            issues.update(errors)
            for i in fixed:
                issues.pop(i, None)
            batch["correction"] = {"indices": rejected, "corrected": [i for i in rejected if i in fixed]}
        if not batch["question"] and issues:
            batch["question"] = "; ".join(f"{Path(refs[i]['path']).name}: {reason}" for i, reason in list(issues.items())[:5])
        batch.update(unexpected_indices=unexpected, review_status="partial")
        for i in allowed:
            row, skip = records[i], skips.get(i, {})
            records[i] = replace(row, issue=issues.get(i), origin="model", identity=matched.get(i) if not skip else None,
                                 skip_reason=skip.get("reason"), skip_evidence={k: v for k, v in skip.items() if k != "reason"} or None)
        proposal = []
        for i, value in sorted(self._resolved(records, videos).items()):
            row = records[i]
            if value == "ignore":
                candidate = {"ignore": True, "reason": row.skip_reason, **(row.skip_evidence or {})}
                entry = {"ignore": True} if row.skip_reason == "adult_content" and row.origin == "rule" else candidate
            else:
                candidate = entry = {k: v for k, v in value.record().items() if k not in ("title", "year", "aliases")}
            records[i] = replace(row, candidate=candidate)
            proposal.append({"index": i, **entry})
        remaining = sorted(allowed - matched.keys())
        complete = not remaining and result.status == "resolved"
        partial = remaining and any(records[i].identity for i in videos)
        if not unexpected and (complete or partial):
            for entry in proposal:
                i = entry["index"]
                records[i] = replace(records[i], proposal={k: v for k, v in entry.items() if k != "index"})
            dispute = self._independent_review(request, task_type, proposal, not complete, batch)
            if not dispute:
                for i in remaining:
                    entry = proposed.get(i, {})
                    reason = "unverified_supplement" if entry.get("ignore") is True else "unresolved"
                    if entry.get("ignore") is True and entry.get("reason") in ("adult_content", "duplicate_version"):
                        reason = "unverified_" + entry["reason"]
                    records[i] = replace(records[i], review_reason=reason, review_detail=(issues.get(i) or batch["question"])[:300])
                return batch, []
            batch["question"] = dispute
        elif not remaining:
            batch["question"] = batch["question"] or msg("model_incomplete")
        # Candidates from a disputed or incomplete collection must not become accepted identities.
        for i in videos:
            if records[i].review != "confirmed":
                records[i] = replace(records[i], identity=None)
        return batch, request.unresolved

    def _independent_review(self, request, task_type, proposal, partial, batch):
        fields = {"index", "type", "tmdb_id", "season", "episodes", "edition", "ignore", "reason", "retained_index"}

        def normalized(values):
            return sorted(encode({k: v for k, v in value.items() if k in fields}) for value in values)

        review = self.router.review(replace(request, goal=request.goal + (PARTIAL_REVIEW if partial else ""),
                                            unresolved=[m["index"] for m in proposal], proposal=proposal), task_type)
        if review is None:
            batch["review_status"] = "not_configured"
        elif review.status == "resolved" and normalized(review.mappings) == normalized(proposal):
            batch["review_status"] = "agreed"
        else:
            batch["review_status"] = "disputed"
            return review.question or msg("reviewer_disagrees")

    def _plan(self, refs, mappings, job=None, *, preview=False, review_token=None, approve=False):
        task_id = job.id if job else None
        manual = mappings is not None
        unavailable = {} if job and (manual or job.task.download is None) else None
        changed = self._refresh_plan_sources(refs, unavailable=unavailable)
        if unavailable and not preview and not review_token:
            self.queue_health({scope for i, code in unavailable.items()
                               for scope in self.health_signals(code, source=refs[i]["root"])})
        if not manual:
            if changed:
                return self._changed_review(refs, changed)
            if unavailable:
                return {"status": "needs_input", "unresolved": sorted(unavailable),
                        "question": msg("some_unreadable")}
        records = self._source_records(task_id, refs)
        if changed:
            records = [unpair_replaced_video(row, changed) for row in records]
        videos = [i for i, row in enumerate(records) if Path(row.source.path).suffix.lower() in VIDEO]
        selected, batch, unresolved = set(), {}, []
        with recognition_request():
            tmdb = self.tmdb(required=False)
        if manual:
            selected = self._edit_records(records, refs, mappings, tmdb, unavailable or {}, changed)
        download_files = job.task.download["files"] if job and job.task.download else ()
        pairs = subtitle_pairs(records, download_files)
        for i in pairs:
            if records[i].skip_reason:
                records[i] = replace(records[i], skip_reason=None, skip_evidence=None)
        if manual and task_id:
            batch = self.store.batch(task_id)
            sources = {(r.source.root, r.source.path): r.position for r in records}
            placements = self.executor.placements(sources)
            if any(sources[key] in selected for key in placements):
                raise AgentError("invalid_state", TASK_MESSAGES["placementLocked"])
            placed = {sources[key] for key, p in placements.items() if p.state == "placed"}
            videos = [i for i in videos if i not in placed]
            for i in videos:
                row = records[i]
                # Partial review can restore a tentative match, but never apply a newly enabled rule.
                rule = (row.skip_evidence or {}).get("rule")
                if rule and not job.plan_id and not (row.identity or row.skip_reason or row.review or row.review_reason
                                                     or row.origin == "correction"):
                    records[i] = self._apply_ignore_rule(row, rule)
        else:
            with recognition_request():
                batch, unresolved = self._identify(refs, records, videos, pairs, tmdb, task_id,
                                                   job.goal if job else "organize_and_scrape", not job or not job.plan_id)
        changed.update(self._refresh_plan_sources(refs, unavailable=unavailable))
        if changed and (review_token or any(m["index"] in changed and "source_revision" in m for m in mappings or [])):
            raise AgentError("plan_changed", msg("source_help"))
        if changed and not task_id:
            raise AgentError("source_changed", self._changed_review(refs, changed)["question"])
        for i in changed:
            records[i] = FileRecord(MediaRef.from_record(refs[i]), task_id, i)
        question = "" if manual else batch.get("question", "")
        if changed:
            records = [unpair_replaced_video(row, changed) for row in records]
            pairs = subtitle_pairs(records, download_files)
            question = self._changed_review(refs, changed)["question"]
        pending = set(unresolved).union(changed, unavailable or {})
        result = self._finish_plan(refs, records, videos, pairs, pending, question, selected, job,
                                   preview, review_token, unavailable or {}, mappings, approve, tmdb)
        if task_id and not preview:
            if result["status"] == "needs_input" and batch.get("planner_status") == "waiting" and not manual:
                result["status"] = "waiting"
            result["_decisions"] = records, batch
        return result

    def _finish_plan(self, refs, records, videos, pairs, pending, question, selected, job,
                     preview, review_token, unavailable, mappings, approve, tmdb):
        policy = self._job_policy(job) if job else None
        resolved = self._resolved(records, videos)
        retained = any(records[i].identity for i in videos if i not in unavailable)
        skips, deferred, corrections = {}, [], []
        for i in videos:
            row = records[i]
            if i in unavailable:
                resolved.pop(i, None)
                continue
            if correction := (row.rule_hint or {}).get("correction"):
                corrections.append({"root": row.source.root, "path": row.source.path, **correction})
                if not row.identity:
                    question = question or correction_text(correction)
            if not selected and pending and row.skip_reason == "duplicate_version":
                continue
            if row.review_reason:
                deferred.append({**refs[i], "reason": row.review_reason, "detail": row.review_detail or ""})
            elif row.skip_reason:
                skip = {**refs[i], "reason": row.skip_reason, **(row.skip_evidence or {})}
                if row.skip_reason == "duplicate_version":
                    kept = skip["retained_index"]
                    match = resolved.get(kept)
                    if not isinstance(match, MediaIdentity) or media_identity(match.record()) != media_identity(skip):
                        pending.add(i)
                        records[i] = replace(row, skip_reason=None, skip_evidence=None, candidate=None, review="needs_review")
                        continue
                    skip["retained_source"] = refs[kept]
                if row.skip_reason == "packaged_extra" and not retained:
                    pending.add(i)
                    records[i] = replace(row, skip_reason=None)
                    question = question or msg("only_extras")
                    continue
                skips[i] = skip
            elif not row.identity:
                pending.add(i)
        for i, (owner, _) in pairs.items():
            if owner not in skips or i in pending:
                continue
            video = skips[owner]
            evidence = {"video_index": owner}
            if "rule" in video:
                evidence["rule"] = video["rule"]
            records[i] = replace(records[i], skip_reason=video["reason"], skip_evidence=evidence)
            skips[i] = {**refs[i], "reason": video["reason"], **evidence}
        skipped = [skips[i] for i in sorted(skips)]
        if pending:
            incomplete = {"status": "needs_input", "unresolved": sorted(pending),
                          "question": question or unresolved_question(refs, pending), "skipped_sources": skipped}
            if not (preview or review_token):
                return incomplete
        listing = {}
        works = [v.record() for v in resolved.values() if isinstance(v, MediaIdentity)]
        existing, ambiguous = {}, []
        if any(work["type"] == "tv" for work in works):
            existing, ambiguous = existing_work_dirs(self.files.root("library"), self.store, works,
                                                       self.config.storage_version, listing)
        classifications = {}
        if self.config.categories:
            for index, work in resolved.items():
                if isinstance(work, MediaIdentity):
                    row = records[index]
                    classifications[index] = self._classification(
                        work, row.source.root, tmdb, preferred=row.preferred_library,
                        existing=existing.get((work.kind, work.tmdb_id)))
        readable = [{k: v for k, v in ref.items() if k != "fingerprint"} if i in unavailable else ref
                    for i, ref in enumerate(refs)]
        items = make_items(self.files, readable, resolved, self.config.link_mode, self.config.destinations,
                           existing, self.config.layout["libraries"], records, pairs, naming=self.config.naming,
                           classifications=classifications)
        if self.config.link_mode == "move":
            for item in items:
                if self._download_source(item.root, item.source) or job and job.task.download:
                    raise AgentError("permission_denied", msg("move_download"))
        selections = [{"root": refs[i]["root"], "path": refs[i]["path"], **selection}
                      for i, selection in classifications.items()]
        body = OrganizationBody(self.config.policy_version, self.config.storage_version, policy, ambiguous or None,
                                corrections=corrections or None, classifications=selections or None)
        plan = LinkPlan("", "organization", "ready", body, tuple(items), {},
                        skipped_sources=skipped or None, needs_review=deferred or None)
        report = {"valid": True, "conflicts": {}}
        problem = None
        if items and policy:
            try:
                edited = {(refs[i]["root"], refs[i]["path"]) for i in selected}
                plan, report = self._preflight(plan, listing, edited)
                if report["conflicts"]:
                    target, paths = next(iter(report["conflicts"].items()))
                    problem = msg("fs_conflict", target=target, conflicts=", ".join(paths))
            except AgentError as exc:
                if exc.code not in {"target_conflict", "duplicate_media"} or preview == "single":
                    raise
                problem = str(exc)
                report = {"valid": False, "conflicts": {exc.code: [problem]}, "blocking_error": exc.code}
        if preview or review_token:
            draft = self._review_result(plan, report, refs, mappings, pending, unavailable, job)
            if preview:
                if preview == "single":
                    self._single_preview(draft, mappings[0], records)
                return draft
            if draft["review_token"] != review_token or problem or (approve and not draft["valid"]):
                raise AgentError("plan_changed", problem or msg("plan_changed"))
            if pending:
                return incomplete
            if approve:
                self.executor.authorize(plan)
        if not items:
            if videos and all(resolved.get(i) == "ignore" for i in videos):
                return {"status": "ignored", "skipped_sources": skipped}
            raise AgentError("invalid_media", msg("app_no_video"))
        saved = self.store.save_plan("organization", plan.record(), renew_applied=policy is not None)
        if review_token and (saved.get("blocking_plan") or saved["status"] != "ready"):
            raise AgentError("plan_changed", msg("already_handled"))
        if problem and not saved.get("blocking_plan") and saved["status"] == "ready":
            saved.update(status="needs_input", question=problem, unresolved=[])
        if "mount_warning" in report:
            saved["mount_warning"] = report["mount_warning"]
        return saved if job else self._review_conflicts(saved, listing)

    def _review_conflicts(self, plan, listing):
        """Annotate standalone episode plans without changing their content, ID or execution policy."""
        if (plan["kind"] != "organization" or plan["status"] != "ready" or plan.get("task_policy")
                or plan.get("storage") != self.config.storage_version
                or not any(item.get("type") == "tv" for item in plan["items"])):
            return plan
        try:
            # An in-memory listing keeps this preview from updating the library directory cache.
            conflicts = self.executor.validate(plan, preview=True, listing=listing)["conflicts"]
        except AgentError as exc:
            if exc.code not in {"duplicate_media", "target_conflict"}:
                return plan  # An offline or changed source must still be reviewable.
            conflicts = (exc.details or {}).get("conflicts", {})
            warning = {"code": exc.code, "message": msg("duplicate_in_plan")}
        except OSError:
            return plan
        else:
            if not conflicts:
                return plan
            code = "target_conflict" if any(target in paths for target, paths in conflicts.items()) else "duplicate_media"
            warning = {"code": code, "message": explain(code)["what"]}

        def visible(path):
            try:
                relative(path)
            except AgentError:
                return False
            return public_diagnostic_path(self.config.data, path) is not None

        warning["conflicts"] = {target: paths for target, paths in conflicts.items()
                                if visible(target) and all(visible(path) for path in paths)}
        return {**plan, "conflict_warning": warning}

    def _preflight(self, plan, listing=None, selected=()):
        report = self.executor.validate(plan, preview=True, listing=listing)
        conflicts = report["conflicts"]
        if conflicts:
            # Treat a video and all of its subtitles as one operation group.
            blocked = {item.video_target or item.target for item in plan.items if item.target in conflicts}
            skipped = tuple(i for i in plan.items if (i.video_target or i.target) in blocked)
            kept = tuple(i for i in plan.items if (i.video_target or i.target) not in blocked)
            if kept and not any((i.root, i.source) in selected for i in skipped):
                plan = replace(plan, items=kept, conflicts=conflicts, skipped_items=skipped)
                report = self.executor.validate(plan, preview=True, listing=listing)
        return plan, report

    def _review_result(self, plan, report, refs, mappings, pending, unavailable, job):
        report = explain_mount_warning(report)
        report.pop("id", None)
        # Another episode can create the same series folder between review and submit.
        # The library, full paths, identities, link modes and file versions still have to match.
        body = plan.record()
        for item in [*body["items"], *body.get("notes", {}).get("skipped_items", ())]:
            item.pop("existing_work", None)
            item.pop("destination", None)
        # Localized explanations are presentation, not part of the operator's decision.
        validation = {k: v for k, v in report.items() if k not in {"mount_explanation", "mount_warning"}}
        if report.get("blocking_error"):
            validation.pop("conflicts", None)  # A rejected preview has no actionable paths, only a localized explanation.
        if warning := report.get("mount_warning"):
            validation["mount_warning"] = warning["code"]
        evidence = [job.id, job.updated, job.plan_id, body, refs, mappings, sorted(pending), validation]
        return {**report, "valid": report["valid"] and bool(plan.items) and not pending,
                "review_token": hashlib.sha256(encode(evidence).encode()).hexdigest(),
                "items": [i.record() for i in plan.items], "skipped_items": [i.record() for i in plan.skipped_items or ()],
                **({"corrections": plan.body.corrections} if plan.body.corrections else {}),
                **({"classifications": plan.body.classifications} if plan.body.classifications else {}),
                "skipped_sources": plan.skipped_sources or [], "ambiguous_existing_works": plan.body.ambiguous_existing_works or [],
                "deferred_sources": [*(plan.needs_review or []), *({**refs[i], "reason": "unresolved"} for i in sorted(pending))],
                "unavailable": [{"root": refs[i]["root"], "path": refs[i]["path"], "explanation": explain(code)}
                                for i, code in unavailable.items()]}

    @staticmethod
    def _single_preview(draft, mapping, records):
        row = records[mapping["index"]]
        if not row.identity:
            raise AgentError("invalid_mapping", msg("choose_video"))
        submit = {key: mapping[key] for key in ("index", "source", "source_revision")}
        submit.update(media_identity(row.identity.record()))
        if "edition" in mapping or row.identity.edition:
            submit["edition"] = row.identity.edition or ""
        target = next(item["target"] for item in draft["items"] if
                      (item["root"], item["source"]) == (row.source.root, row.source.path))
        for field in ("review_token", "deferred_sources", "skipped_sources"):
            draft.pop(field)
        if not draft["skipped_items"]:
            draft.pop("skipped_items")
        draft.update(identity=row.identity.record(), mapping=submit, target=target,
                     valid=not draft["conflicts"] and "mount_warning" not in draft)
