"""Recognition and link-plan creation from source file references.

Relies on Service attributes: config, store, files, executor and router, plus tmdb() from
ConfigurationService.
"""

from contextlib import contextmanager
import hashlib
from http.client import HTTPException
from pathlib import Path
from ..capabilities import REFS, capability
from ..config import AgentError
from ..domain import MEDIA, VIDEO, ExcludedWork, LinkPlan, MediaIdentity, MediaRef
from ..library.duplicates import existing_work_dirs
from ..library.files import fingerprint, readable_stat
from ..paths.validation import source_relative
from ..intelligence import DecisionRequest
from ..recognition.recognition import (identity, make_items, media_identity, packaged_extra, parse,
                                       recognize, rule_risks, verify_backend_mappings)
from ..store.store import encode
from .explanations import NO_MODEL_QUESTION, TASK_MESSAGES, hint_question, unresolved_question
from .library import explain_mount_warning
from .uploads import upload_path


PARTIAL_REVIEW = ("\nThe proposal covers only the files it lists. The others stay in the download directory for "
                  "operator review; judge only the proposed decisions.")


CHANGED_SOURCE_HELP = "请运行 mediaagent jobs show 查看当前文件，将对应行的 source_revision 复制到映射中。"


def source_revision(ref):
    return hashlib.sha256(encode([ref["root"], ref["path"], ref["fingerprint"]]).encode()).hexdigest()


@contextmanager
def recognition_request():
    try:
        yield
    except AgentError as exc:
        exc.details = {**(exc.details or {}), "recognition_failed": True}
        raise
    except (OSError, HTTPException) as exc:
        raise AgentError("remote_unavailable", "Recognition service did not respond",
                         details={"recognition_failed": True}) from exc
    except Exception as exc:
        raise AgentError("invalid_response", "Recognition service returned invalid data",
                         details={"recognition_failed": True}) from exc


class PlanningService:
    """Resolve media identities and prepare organization plans."""

    def refs(self, files, *, allow_uploads=False):
        if not isinstance(files, list) or not 1 <= len(files) <= 2000:
            raise AgentError("invalid_arguments", "Provide 1–2000 source file references")
        result = []
        seen = set()
        for entry in files:
            if allow_uploads and isinstance(entry, dict) and entry.get("root") == "uploads":
                upload_path(self, entry)
            elif isinstance(entry, dict) and entry.get("root") in self.config.roots:
                source_relative(entry.get("path"))
            else:
                raise AgentError("invalid_arguments", "Unknown source root")
            key = (entry["root"], entry["path"])
            if key in seen:
                raise AgentError("invalid_arguments", "Duplicate source reference")
            seen.add(key)
            result.append(MediaRef(*key).record())
        return result

    @capability('propose', audiences=('mcp',), files=REFS)
    def create_plan(self, files: list[dict], mappings: list[dict] | None = None):
        return self.executor.review_mounts(self._plan(self.refs(files), mappings, "organize_and_scrape", None))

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
                    raise AgentError("unmapped_download", "Unknown source root")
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

    def _invalidate_source_decisions(self, task_id, refs, changed):
        current = {encode([ref["root"], ref["path"], ref.get("fingerprint")]) for ref in refs}
        partial = self.store.recall(f"review:{task_id}") or {}
        partial = {key: value for key, value in partial.items() if key in current}
        for index in changed:
            ref = refs[index]
            partial[encode([ref["root"], ref["path"], ref["fingerprint"]])] = "needs_review"
        updates = [(f"review:{task_id}", partial)]
        decision = self.store.recall(f"decision:{task_id}") or {}
        for field in ("verified_mappings", "proposal"):
            if field in decision:
                decision[field] = [item for item in decision[field] if item["index"] not in changed]
        for index in changed:
            decision.get("rule_hints", {}).pop(str(index), None)
        if decision:
            updates.append((f"decision:{task_id}", decision))
        self.store.remember_many(updates)

    def _changed_review(self, refs, changed, task_id=None):
        if task_id:
            self._invalidate_source_decisions(task_id, refs, changed)
        paths = ", ".join(refs[i]["path"] for i in sorted(changed))
        return {"status": "needs_input", "unresolved": sorted(changed), "question": f"源文件已变化，请重新核对：{paths}。{CHANGED_SOURCE_HELP}"}

    def _restore_plan_review(self, job_id, plan):
        """Recover fingerprint-bound decisions from the job's own plan across upgrades."""
        partial = self.store.recall(f"review:{job_id}") or {}
        notes = plan.get("notes", {})
        if "task_policy" not in plan:
            # v0.3.0 saved manual mappings by file fingerprint. Plan items alone may be automatic.
            for item in [*plan["items"], *notes.get("skipped_items", [])]:
                if item.get("tmdb_id") and item.get("fingerprint"):
                    scope = encode([item["root"], item["source"], item["fingerprint"]])
                    reviewed = self.store.recall(scope)
                    if reviewed == MediaIdentity.from_record(item).record():
                        partial.setdefault(scope, reviewed)
        for item in notes.get("skipped_sources", []):
            if item.get("reason") == "operator" and item.get("fingerprint"):
                partial[encode([item["root"], item["path"], item["fingerprint"]])] = "ignore"
        if partial:
            self.store.remember(f"review:{job_id}", partial)

    def _job_plan(self, job, refs, mappings=None, *, confirmed=None):
        """Plan and preflight under the worker lock, including replacements during recognition."""
        plan = None
        try:
            plan = self._plan(refs, mappings, job.goal, job.id, remember=mappings is not None,
                              task_policy=self._job_policy(job), use_shared_cache=job.plan_id is None,
                              review_missing=job.task.download is None, confirmed=confirmed)
            return self._skip_existing(plan) if plan["status"] == "ready" and not plan.get("blocking_plan") else plan
        except AgentError as exc:
            if plan and exc.code in {"target_conflict", "duplicate_media"}:
                return {**plan, "status": "needs_input", "question": str(exc)}
            if exc.code == "source_changed":
                changed = self._refresh_plan_sources(refs)
                if changed:
                    if any(m.get("index") in changed and "source_revision" in m for m in mappings or []):
                        raise AgentError("plan_changed", CHANGED_SOURCE_HELP) from exc
                    return self._changed_review(refs, changed, job.id)
            raise

    @staticmethod
    def _check_mapping_source(candidate, ref):
        if "source" in candidate and candidate["source"] != {k: ref[k] for k in ("root", "path")}:
            raise AgentError("source_changed", "文件清单已变化，请重新核对来源和文件名。")
        if "source_revision" in candidate and candidate["source_revision"] != source_revision(ref):
            raise AgentError("plan_changed", CHANGED_SOURCE_HELP)

    @staticmethod
    def _manual_identity(tmdb, candidate):
        with recognition_request():
            if tmdb is None:
                raise AgentError("configuration", "请先配置 TMDB，再核对影片或剧集。")
            try:
                return identity(tmdb, candidate, candidate.get("tmdb_id"))
            except AgentError as exc:
                if exc.code == "invalid_mapping" or getattr(exc, "http_status", None) == 404:
                    message = TASK_MESSAGES["mappingErrors"].get(str(exc), TASK_MESSAGES["checkMapping"])
                    raise AgentError("invalid_mapping", message) from exc
                raise

    def _organization_items(self, refs, resolved, listing=None):
        works = [value.record() for value in resolved.values() if isinstance(value, MediaIdentity)]
        existing, ambiguous = ({}, [])
        if any(work["type"] == "tv" for work in works):
            existing, ambiguous = existing_work_dirs(self.files.root("library"), self.store, works,
                                                       self.config.storage_version, listing)
        items = make_items(self.files, refs, resolved, self.config.link_mode,
                           self.config.destinations, existing, self.config.layout["libraries"])
        return items, ambiguous

    def _preview_mapping(self, refs, mapping, resolved):
        index = mapping["index"]
        ref = refs[index]
        match = resolved[index]
        # Share this read-only directory listing between show lookup and conflict validation.
        listing = {}
        items, ambiguous = self._organization_items(refs, resolved, listing)
        plan = LinkPlan("", "organization", "ready", self.config.policy_version, self.config.storage_version,
                        tuple(items), {})
        report = explain_mount_warning(self.executor.validate(plan, preview=True, listing=listing))
        report.pop("id")
        target = next(item.target for item in items if (item.root, item.source) == (ref["root"], ref["path"]))
        records = [item.record() for item in items]
        if report["conflicts"]:
            kept, skipped = self._partition_conflicts(records, report["conflicts"])
            # A conflict on the edited video or its subtitles still needs the operator's attention.
            if not any(item.get("video_target", item["target"]) == target for item in skipped):
                records = kept
                report.update(valid="mount_warning" not in report, conflicts={}, skipped_items=skipped)
        unavailable = [{"root": r["root"], "path": r["path"], "explanation": r["explanation"]}
                       for r in refs if r.get("explanation")]
        verified = match.record()
        submit = {key: mapping[key] for key in ("index", "source", "source_revision")}
        submit.update(media_identity(verified))
        if "edition" in mapping:
            submit["edition"] = match.edition or ""
        return {**report, "identity": verified, "mapping": submit, "target": target, "unavailable": unavailable,
                "items": records, "ambiguous_existing_works": ambiguous}

    def _plan(self, refs, mappings, goal, task_id, remember=False, task_policy=None, use_shared_cache=True,
              review_missing=False, confirmed=None, preview=False):
        with recognition_request():
            tmdb = self.tmdb(required=False)
        resolved = {}
        unresolved = []
        hints = {}  # index -> filename-rule guess and why it was not trusted
        rule_based = set()
        skips = {}
        restored = set()
        deferred = []  # uncertain files left in place and listed for review
        excluded = {}  # files skipped by rule because their title is adult while adult titles are disabled
        manual = mappings is not None
        revising = manual and task_id is not None
        partial = (self.store.recall(f"review:{task_id}") or {}) if task_id else {}

        inherited = {}
        # Pin every manual decision to the file observed during review, including inherited mappings.
        unavailable = {} if task_id and (manual or review_missing) else None
        if preview:
            # The review already observed these files. Keep preview upstream of all writes.
            changed = {i for i, ref in enumerate(refs) if ref.get("source_changed")}
            unavailable = {i for i, ref in enumerate(refs) if not ref.get("fingerprint")}
        else:
            changed = self._refresh_plan_sources(refs, unavailable=unavailable)
        if unavailable and not preview:
            self.queue_health({scope for index, code in unavailable.items()
                               for scope in self.health_signals(code, source=refs[index]["root"])})
        if changed and not manual:
            return self._changed_review(refs, changed, task_id)

        if unavailable and not manual:
            return {"status": "needs_input", "unresolved": sorted(unavailable),
                    "question": "部分源文件暂时无法读取。请检查文件清单，仍可核对其他视频。"}

        def merge(proposals, allowed):
            seen = set()
            reviewed_replacements = set()
            for candidate in proposals:
                if not isinstance(candidate, dict):
                    raise AgentError("invalid_mapping", "Expected an object for each mapping")
                index = candidate.get("index")
                if type(index) is not int or index not in allowed or index in seen:
                    raise AgentError("invalid_mapping", "Mapping contains an unexpected or duplicate index")
                seen.add(index)
                if unavailable and index in unavailable:
                    if "source_revision" in candidate:
                        raise AgentError("file_unavailable", "请先恢复这个文件的读取权限，再核对它的识别结果。")
                    continue
                self._check_mapping_source(candidate, refs[index])
                if "source_revision" in candidate:
                    if index in changed:
                        refs[index].pop("source_changed", None)
                        reviewed_replacements.add(index)
                elif index in changed:
                    continue
                if candidate.get("ignore") is False and "tmdb_id" not in candidate:
                    restored.add(index)
                elif candidate.get("ignore") is True:
                    resolved[index] = "ignore"
                    skips[index] = {"reason": "operator"}
                else:
                    resolved[index] = self._manual_identity(tmdb, candidate)
            if reviewed_replacements:
                if task_id and not preview:
                    self._invalidate_source_decisions(task_id, refs, reviewed_replacements)
                changed.difference_update(reviewed_replacements)

        video_indices = [i for i, ref in enumerate(refs) if Path(ref["path"]).suffix.lower() in VIDEO]
        if revising:
            # Keep all refs for subtitle ownership and original mapping indices.
            videos = {(refs[i]["root"], refs[i]["path"]): i for i in video_indices}
            placements = self.executor.placements(videos)
            selected = {edit["index"] for edit in mappings}
            if any(videos[key] in selected for key in placements):
                raise AgentError("invalid_state", TASK_MESSAGES["placementLocked"])
            placed = {videos[key] for key, result in placements.items() if result.state == "placed"}
            video_indices = [i for i in video_indices if i not in placed]
        verified_skips = {}
        carried_skips = {}
        if manual:
            if not isinstance(mappings, list):
                raise AgentError("invalid_mapping", "Mappings must be a list")
            merge(mappings, set(video_indices))
            if task_id and not confirmed:
                decision = self.store.recall(f"decision:{task_id}") or {}
                verified_skips = {row["index"]: row for row in decision.get("verified_mappings", []) if row.get("ignore")}
        for index in video_indices:
            if index in resolved or unavailable and index in unavailable:
                continue
            ref = refs[index]
            scope = encode([ref["root"], ref["path"], ref["fingerprint"]])
            match = (confirmed or {}).get(scope, partial.get(scope))
            if index in changed or index in restored or match == "needs_review":
                unresolved.append(index)
                continue
            if isinstance(match, dict) and "reason" in match:
                carried_skips[index] = match
                continue
            # Keep a current verified skip when another row is confirmed in a disputed review.
            skip = verified_skips.get(index)
            if match is None and skip and skip.get("source_revision") == source_revision(ref):
                carried_skips[index] = skip
                continue
            # A correction may only carry decisions already verified for this job.
            if match is None and use_shared_cache and not revising:
                match = self.store.recall(scope)
                if task_id and isinstance(match, dict):
                    inherited[scope] = match
            if match == "ignore":
                resolved[index] = "ignore"
                skips[index] = {"reason": "operator"}
                continue
            if match and match != "packaged_extra":
                resolved[index] = MediaIdentity.from_record(match)
                continue
            if packaged_extra(ref["path"]):
                resolved[index] = "ignore"
                skips[index] = {"reason": "packaged_extra"}
                continue
            if goal == "organize_and_scrape" and not revising:
                # Filename rules only propose. A guess is trusted when nothing in the metadata
                # suggests another numbering; otherwise it goes to the backend or the operator.
                with recognition_request():
                    parsed = parse(Path(ref["path"]).stem)
                    try:
                        match = recognize(tmdb, parsed)
                    except AgentError as exc:
                        if exc.code != "invalid_mapping":
                            raise
                        hints[index] = {"rule_guess": parsed, "risks": ["rule_error"], "rule_error": str(exc)}
                        match = None
                    if isinstance(match, ExcludedWork):
                        # The name matches only a TMDB title marked adult while adult titles are disabled.
                        resolved[index] = "ignore"
                        excluded[index] = {"reason": "adult_content", "type": match.kind, "tmdb_id": match.tmdb_id}
                        continue
                    if match:
                        risks = rule_risks(tmdb, match, self.config.verify_rules)
                        if not risks:
                            resolved[index] = match
                            rule_based.add(index)
                            continue
                        hints[index] = {"rule_guess": self._guess(match), "risks": risks}
            unresolved.append(index)
        if preview:
            return self._preview_mapping(refs, mappings[0], resolved)
        if inherited:
            # Capture identities used at first admission before another job updates the shared cache.
            partial.update(inherited)
            self.store.remember(f"review:{task_id}", partial)
        task_type = "complex_collection" if len(video_indices) > 1 else "recognition"
        with recognition_request():
            check_collection = unresolved and rule_based and task_id and not manual and self.router.available(task_type)
        if check_collection:
            # Offsets show up across a collection, so the backend judges the whole collection.
            for index in sorted(rule_based):
                hints[index] = {"rule_guess": self._guess(resolved.pop(index)), "risks": ["collection_context"]}
            unresolved = sorted({*unresolved, *rule_based})
        decision_status = "needs_input"
        question = hint_question(hints, refs) if hints else ""
        codes = {}
        for index, hint in hints.items():
            hint["source_revision"] = source_revision(refs[index])
        if unresolved and task_id and not manual:
            with recognition_request():
                extras = {index for index, skip in skips.items() if skip["reason"] == "packaged_extra"}
                parents = {Path(ref["path"]).parent.as_posix() for ref in refs}
                context = [{"index": index, "name": Path(ref["path"]).name, "source": ref["root"],
                            **({"path": ref["path"]} if len(parents) > 1 else {}),
                            **hints.get(index, {})}
                           for index, ref in enumerate(refs) if index not in extras]
                context_goal = f"{goal}\nSource collection directory: {next(iter(parents))}" if len(parents) == 1 else goal
                request = DecisionRequest(task_id, context_goal, context, unresolved)
                self.store.remember(f"decision:{task_id}", {"planner_status": "requested", "question": question,
                                                            "rule_hints": hints, "backend_indices": unresolved})
                result = self.router.solve(request, task_type)
                if not (result.mappings or result.question or self.router.available(task_type)):
                    # Without a recognition model only the filename rules decide. Say so instead of an empty question.
                    codes = {"question_code": "no_recognition_model"}
                    question = NO_MODEL_QUESTION + (question or unresolved_question(refs, unresolved))
                self.store.remember(f"decision:{task_id}", {"planner_status": result.status,
                                                            "question": result.question or question,
                                                            "rule_hints": hints, "backend_indices": unresolved, **codes})
                decision_status, question = result.status, result.question or question
                if decision_status in {"resolved", "needs_input"}:
                    # The local packaging rule owns these skips. Model replies only concern the remaining files.
                    proposals = [entry for entry in result.mappings if type(entry.get("index")) is not int or entry["index"] not in extras]
                    matched, model_skips, issues, unexpected = verify_backend_mappings(
                        tmdb, proposals, set(unresolved), refs, resolved)
                    skips.update(model_skips)
                    resolved.update(matched)
                    proposed = {entry.get("index"): entry for entry in result.mappings if isinstance(entry, dict)}
                    rejected = sorted(index for index in issues if proposed.get(index, {}).get("ignore") is not True)
                    if rejected and not unexpected:
                        # Give the backend one chance to correct mappings that failed verification.
                        feedback = "\nYour previous mappings for these files failed verification. Correct them or omit them:\n" + \
                            "\n".join(f"index {index}: {encode(media_identity(proposed[index]))}: {issues[index]}" for index in rejected)
                        retry = self.router.solve(DecisionRequest(task_id, context_goal + feedback, context, rejected), task_type)
                        if retry.status == "waiting":
                            raise AgentError("backend_waiting", "Backend requested another review")
                        if retry.status == "failed":
                            raise AgentError("invalid_decision", "Backend could not correct the mappings")
                        fixed, fixed_skips, fixed_issues, _ = verify_backend_mappings(
                            tmdb, [entry for entry in retry.mappings if isinstance(entry, dict)
                                   and entry.get("index") in rejected], set(rejected), refs, resolved)
                        resolved.update(fixed)
                        skips.update(fixed_skips)
                        for index in rejected:
                            if index in fixed:
                                issues.pop(index)
                            elif index in fixed_issues:
                                issues[index] = fixed_issues[index]
                        proposed.update({entry["index"]: entry for entry in retry.mappings
                                         if isinstance(entry, dict) and entry.get("index") in rejected})
                        decision_retry = {"indices": rejected, "corrected": [index for index in rejected if index not in issues]}
                    proposal = [{"index": index, "ignore": True, **skips.get(index, {})} if value == "ignore"
                                else {"index": index, **{key: field for key, field in value.record().items()
                                                    if key not in ("title", "year", "aliases")}}
                                for index, value in sorted(resolved.items()) if index not in extras]
                    remaining = [index for index in unresolved if index not in resolved]
                    if not question and issues:
                        question = "; ".join(f"{Path(refs[index]['path']).name}: {reason}" for index, reason in list(issues.items())[:5])
                    decision = {"planner_status": result.status, "question": question, "rule_hints": hints,
                                "backend_indices": unresolved,
                                "verified_mappings": [{**item, **excluded.get(item["index"], {}),
                                                       "source_revision": source_revision(refs[item["index"]])}
                                                      for item in proposal], "file_issues": issues,
                                "unexpected_indices": unexpected, "review_status": "partial", **codes}
                    if rejected and not unexpected:
                        decision["correction"] = decision_retry
                    fields = {"index", "type", "tmdb_id", "season", "episodes", "edition", "ignore", "reason", "retained_index"}

                    def normalized(values):
                        return sorted(encode({k: v for k, v in value.items() if k in fields}) for value in values)

                    def independent_review(indices, note=""):
                        """None when the proposal may proceed, otherwise the dispute question."""
                        review = self.router.review(DecisionRequest(task_id, context_goal + note, context, indices, proposal),
                                                    task_type)
                        agreed = review is not None and review.status == "resolved" and normalized(review.mappings) == normalized(proposal)
                        decision.update(proposal=proposal, review_status=("agreed" if agreed else "disputed") if review else "not_configured")
                        if review is not None and not agreed:
                            return review.question or "复核模型不同意这些识别结果，请逐个确认。"
                        return None

                    if not remaining and not unexpected and decision_status == "resolved":
                        dispute = independent_review([i for i in video_indices if i not in extras])
                        if dispute:
                            decision["question"] = dispute
                            self.store.remember(f"decision:{task_id}", decision)
                            return {"status": "needs_input", "unresolved": video_indices, "question": dispute}
                    elif remaining and not unexpected and any(isinstance(resolved.get(index), MediaIdentity) for index in video_indices):
                        # Organize the verified files now. Uncertain ones stay in the download directory and
                        # are listed for review instead of holding back the whole collection.
                        dispute = independent_review(sorted(index for index in resolved if index in video_indices and index not in extras), PARTIAL_REVIEW)
                        if dispute:
                            decision["question"] = dispute
                            self.store.remember(f"decision:{task_id}", decision)
                            return {"status": "needs_input", "unresolved": video_indices, "question": dispute}
                        deferred = [{**refs[index],
                                     "reason": f"unverified_{proposed[index].get('reason') or 'supplement'}"
                                     if proposed.get(index, {}).get("ignore") is True else "unresolved",
                                     "detail": (issues.get(index) or result.question or question or "")[:300]}
                                    for index in remaining]
                        decision["deferred"] = deferred
                        remaining = []
                    elif not remaining:
                        remaining = unresolved
                        question = question or "模型给出的识别结果不完整，或包含意外的文件，请逐个确认。"
                        decision["question"] = question
                    self.store.remember(f"decision:{task_id}", decision)
                    unresolved = remaining
        changed.update(self._refresh_plan_sources(refs, unavailable=unavailable))
        if unavailable:
            unresolved = sorted(set(unresolved).union(unavailable))
        if changed:
            if manual and any(m.get("index") in changed and "source_revision" in m for m in mappings):
                raise AgentError("plan_changed", CHANGED_SOURCE_HELP)
            review = self._changed_review(refs, changed, task_id)
            if task_id is None:
                raise AgentError("source_changed", review["question"])
            question = review["question"]
            decision_status = "needs_input"
            unresolved = sorted(set(unresolved) | changed)
        # A verified duplicate depends on the retained row's identity in this revision of the plan.
        for index, skip in carried_skips.items():
            if index in changed:
                continue
            if not skip.get("reason"):
                unresolved.append(index)
                continue
            if skip["reason"] == "duplicate_version":
                retained = skip.get("retained_index")
                match = resolved.get(retained)
                if (retained in changed or not isinstance(match, MediaIdentity)
                        or media_identity(match.record()) != media_identity(skip)):
                    unresolved.append(index)
                    continue
            resolved[index] = "ignore"
            skips[index] = {k: v for k, v in skip.items() if k not in {"index", "source_revision", "ignore"}}
        # A packaging hint alone cannot dispose of the entire download.
        if not any(isinstance(value, MediaIdentity) for value in resolved.values()):
            extras = [index for index, skip in skips.items() if skip["reason"] == "packaged_extra"]
            if extras:
                for index in extras:
                    skips.pop(index)
                    resolved.pop(index)
                unresolved = sorted(set(unresolved).union(extras))
                question = question or "没有可保留的正片，请核对样片或花絮。"
                decision_status = "needs_input"
        if unresolved:
            if task_id and (manual and remember or any(s["reason"] == "packaged_extra" for s in skips.values())):
                partial = self.store.recall(f"review:{task_id}") or {}
                if manual:
                    # Rebuild the readable rows. Keep only the last observed revision for an unavailable row.
                    unreadable_scopes = {encode([refs[i]["root"], refs[i]["path"], refs[i].get("fingerprint")])
                                         for i in unavailable}
                    partial = {scope: value for scope, value in partial.items() if scope in unreadable_scopes}
                for index in video_indices:
                    if unavailable and index in unavailable:
                        continue
                    ref = refs[index]
                    scope = encode([ref["root"], ref["path"], ref["fingerprint"]])
                    if skips.get(index, {}).get("reason") == "packaged_extra" and index not in changed:
                        partial[scope] = "packaged_extra"
                    elif not manual:
                        continue
                    elif index in unresolved:
                        partial[scope] = "needs_review"
                    elif index not in carried_skips:
                        # Carried skips keep their evidence in verified_mappings across partial confirmations.
                        match = resolved[index]
                        partial[scope] = match.record() if isinstance(match, MediaIdentity) else match
                self.store.remember(f"review:{task_id}", partial)
            return {"status": "waiting" if decision_status == "waiting" else "needs_input",
                    "unresolved": unresolved, "question": question or unresolved_question(refs, unresolved)}
        items, ambiguous = self._organization_items(refs, resolved)
        skips = {**excluded, **skips}
        skipped_sources = [
            {**refs[index], **skip, **({"retained_source": refs[skip["retained_index"]]} if "retained_index" in skip else {})}
            for index, skip in skips.items()]
        if not items:
            if video_indices and all(resolved.get(index) == "ignore" for index in video_indices):
                if task_id:
                    self.store.remember(f"decision:{task_id}", {**(self.store.recall(f"decision:{task_id}") or {}),
                                                                "skipped_sources": skipped_sources})
                return {"status": "ignored", "skipped_sources": skipped_sources}
            raise AgentError("invalid_media", "No supported video files in collection")
        body = {"items": [item.record() for item in items], "policy": self.config.policy_version, "storage": self.config.storage_version}
        if task_policy:
            body["task_policy"] = {"approval": task_policy.approval, "execution": task_policy.execution}
        if ambiguous:
            body["notes"] = {"ambiguous_existing_works": ambiguous}
        if deferred:
            body.setdefault("notes", {})["needs_review"] = deferred
        if skipped_sources:
            body.setdefault("notes", {})["skipped_sources"] = skipped_sources
        plan = self.store.save_plan("organization", body, renew_applied=task_id is not None)
        if manual and remember:
            for item in items:
                if item.details.get("tmdb_id"):
                    scope = encode([item.root, item.source, item.fingerprint])
                    self.store.remember(scope, MediaIdentity.from_record(item.details).record())
        return plan

    @staticmethod
    def _partition_conflicts(records, conflicts):
        items, skipped = [], []
        for item in records:
            if item["target"] in conflicts or item.get("video_target") in conflicts:
                skipped.append(item)
            else:
                items.append(item)
        return items, skipped

    def _skip_existing(self, plan):
        preview = self.executor.validate(plan, preview=True)
        conflicts = preview["conflicts"]
        if not conflicts:
            return {**plan, "mount_warning": preview["mount_warning"]} if "mount_warning" in preview else plan
        items, skipped = self._partition_conflicts(plan["items"], conflicts)
        if not any(Path(item["target"]).suffix.lower() in VIDEO for item in items):
            target, paths = next(iter(conflicts.items()))
            raise AgentError("duplicate_media", f"{target} conflicts with {', '.join(paths)}")
        body = {"items": items, "policy": plan["policy"], "storage": plan["storage"], "skipped": conflicts}
        if "task_policy" in plan:
            body["task_policy"] = plan["task_policy"]
        body["notes"] = {**plan.get("notes", {}), "skipped_items": skipped}
        return self.executor.review_mounts(self.store.save_plan("organization", body, renew_applied=True))
