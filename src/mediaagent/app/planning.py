"""Recognition and link-plan creation from source file references.

Relies on Service attributes: config, store, files, executor and router, plus tmdb() from
ConfigurationService.
"""

from pathlib import Path
from ..capabilities import REFS, capability
from ..config import AgentError
from ..domain import MEDIA, VIDEO, ExcludedWork, MediaIdentity, MediaRef
from ..library.duplicates import existing_work_dirs
from ..library.files import fingerprint
from ..paths.validation import source_relative
from ..intelligence import DecisionRequest
from ..recognition.recognition import identity, make_items, media_identity, parse, recognize, rule_risks, verify_backend_mappings
from ..store.store import encode
from .uploads import upload_path


PARTIAL_REVIEW = ("\nThe proposal covers only the files it lists. The others stay in the download directory for "
                  "operator review; judge only the proposed decisions.")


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
        return self._plan(self.refs(files), mappings, "organize_and_scrape", None)

    @staticmethod
    def _guess(match):
        return {key: value for key, value in match.record().items() if key not in ("aliases", "edition")}

    def _refresh_plan_sources(self, refs):
        """Pin sources to their observed files and return indices whose prior evidence changed."""
        changed = set()
        for index, ref in enumerate(refs):
            if Path(ref["path"]).suffix.lower() not in MEDIA:
                continue
            path = self.files.file(self.files.root(ref["root"]), ref["path"])
            observed = fingerprint(path.stat())
            if "fingerprint" in ref and ref["fingerprint"] != observed:
                changed.add(index)
            refs[index] = {**ref, "fingerprint": observed}
        return changed

    @staticmethod
    def _changed_review(refs, changed):
        paths = ", ".join(refs[i]["path"] for i in sorted(changed))
        return {"status": "needs_input", "unresolved": sorted(changed), "question": f"Source changed: {paths}"}

    def _job_plan(self, job, refs, mappings=None):
        """Plan and preflight under the worker lock, including replacements during recognition."""
        plan = None
        try:
            plan = self._plan(refs, mappings, job.goal, job.id, remember=mappings is not None)
            return self._skip_existing(plan) if "id" in plan else plan
        except AgentError as exc:
            if plan and exc.code in {"target_conflict", "duplicate_media"}:
                return {**plan, "status": "needs_input", "question": str(exc)}
            if exc.code == "source_changed":
                changed = self._refresh_plan_sources(refs)
                if changed:
                    return self._changed_review(refs, changed)
            raise

    def _plan(self, refs, mappings, goal, task_id, remember=False):
        tmdb = self.tmdb(required=False)
        resolved = {}
        unresolved = []
        hints = {}  # index -> filename-rule guess and why it was not trusted
        rule_based = set()
        skips = {}
        deferred = []  # uncertain files left in place and listed for review
        excluded = {}  # files skipped by rule because their title is adult while adult titles are disabled
        manual = mappings is not None
        partial = (self.store.recall(f"review:{task_id}") or {}) if remember else {}

        # Pin every manual decision to the file observed during review, including inherited mappings.
        changed = self._refresh_plan_sources(refs)
        if changed and not manual:
            return self._changed_review(refs, changed)

        def merge(proposals, allowed):
            seen = set()
            for candidate in proposals:
                if not isinstance(candidate, dict):
                    raise AgentError("invalid_mapping", "Expected an object for each mapping")
                index = candidate.get("index")
                if type(index) is not int or index not in allowed or index in seen:
                    raise AgentError("invalid_mapping", "Mapping contains an unexpected or duplicate index")
                seen.add(index)
                if "source" in candidate and candidate["source"] != {k: refs[index][k] for k in ("root", "path")}:
                    raise AgentError("source_changed", "The source list changed during review")
                if index in changed:
                    continue
                if candidate.get("ignore") is True:
                    resolved[index] = "ignore"
                    skips[index] = {"reason": "operator"}
                else:
                    if tmdb is None:
                        raise AgentError("configuration", "TMDB is needed to verify work and episode identity")
                    resolved[index] = identity(tmdb, candidate, candidate.get("tmdb_id"))

        video_indices = [i for i, ref in enumerate(refs) if Path(ref["path"]).suffix.lower() in VIDEO]
        if manual:
            if not isinstance(mappings, list):
                raise AgentError("invalid_mapping", "Mappings must be a list")
            merge(mappings, set(video_indices))
        for index in video_indices:
            if index in resolved:
                continue
            ref = refs[index]
            file = self.files.file(self.files.root(ref["root"]), ref["path"])
            scope = encode([ref["root"], ref["path"], ref["fingerprint"]])
            if index in changed or partial.get(scope) == "needs_review":
                unresolved.append(index)
                continue
            match = partial.get(scope) or self.store.recall(scope)  # reviewed identity for this exact file
            if match == "ignore":
                resolved[index] = "ignore"
                skips[index] = {"reason": "operator"}
                continue
            if match:
                resolved[index] = MediaIdentity.from_record(match)
                continue
            if goal == "organize_and_scrape":
                # Filename rules only propose. A guess is trusted when nothing in the metadata
                # suggests another numbering; otherwise it goes to the backend or the operator.
                parsed = parse(file.stem)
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
        task_type = "complex_collection" if len(video_indices) > 1 else "recognition"
        if unresolved and rule_based and task_id and not manual and self.router.available(task_type):
            # Offsets show up across a collection, so the backend judges the whole collection.
            for index in sorted(rule_based):
                hints[index] = {"rule_guess": self._guess(resolved.pop(index)), "risks": ["collection_context"]}
            unresolved = sorted({*unresolved, *rule_based})
        decision_status = "needs_input"
        question = ""
        if hints:
            question = "Confirm mappings that filename rules could not verify: " + "; ".join(
                f"{Path(refs[index]['path']).name} ({', '.join(hint['risks'])})" for index, hint in sorted(hints.items()))
        if unresolved and task_id and not manual:
            parents = {Path(ref["path"]).parent.as_posix() for ref in refs}
            context = [{"index": index, "name": Path(ref["path"]).name, "source": ref["root"],
                        **({"path": ref["path"]} if len(parents) > 1 else {}),
                        **hints.get(index, {})}
                       for index, ref in enumerate(refs)]
            context_goal = f"{goal}\nSource collection directory: {next(iter(parents))}" if len(parents) == 1 else goal
            request = DecisionRequest(task_id, context_goal, context, unresolved)
            self.store.remember(f"decision:{task_id}", {"planner_status": "requested", "question": question,
                                                        "rule_hints": hints, "backend_indices": unresolved})
            result = self.router.solve(request, task_type)
            self.store.remember(f"decision:{task_id}", {"planner_status": result.status,
                                                        "question": result.question or question,
                                                        "rule_hints": hints, "backend_indices": unresolved})
            decision_status, question = result.status, result.question or question
            if decision_status in {"resolved", "needs_input"}:
                matched, skips, issues, unexpected = verify_backend_mappings(tmdb, result.mappings, set(unresolved),
                                                                            refs, resolved)
                resolved.update(matched)
                proposed = {entry.get("index"): entry for entry in result.mappings if isinstance(entry, dict)}
                rejected = sorted(index for index in issues if proposed.get(index, {}).get("ignore") is not True)
                if rejected and not unexpected:
                    # Give the backend one chance to correct mappings that failed verification.
                    feedback = "\nYour previous mappings for these files failed verification. Correct them or omit them:\n" + \
                        "\n".join(f"index {index}: {encode(media_identity(proposed[index]))}: {issues[index]}" for index in rejected)
                    try:
                        retry = self.router.solve(DecisionRequest(task_id, context_goal + feedback, context, rejected), task_type)
                    except AgentError as exc:
                        if exc.code not in {"decision_budget", "invalid_decision", "remote_error", "remote_unavailable"}:
                            raise
                        retry = None
                    if retry is not None and retry.status in {"resolved", "needs_input"}:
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
                            for index, value in sorted(resolved.items())]
                remaining = [index for index in unresolved if index not in resolved]
                if not question and issues:
                    question = "; ".join(f"{Path(refs[index]['path']).name}: {reason}" for index, reason in list(issues.items())[:5])
                decision = {"planner_status": result.status, "question": question, "rule_hints": hints,
                            "backend_indices": unresolved, "verified_mappings": proposal, "file_issues": issues,
                            "unexpected_indices": unexpected, "review_status": "partial"}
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
                        return review.question or "Independent review disputed the proposed mapping"
                    return None

                if not remaining and not unexpected and decision_status == "resolved":
                    dispute = independent_review(video_indices)
                    if dispute:
                        decision["question"] = dispute
                        self.store.remember(f"decision:{task_id}", decision)
                        return {"status": "needs_input", "unresolved": video_indices, "question": dispute}
                elif remaining and not unexpected and any(isinstance(resolved.get(index), MediaIdentity) for index in video_indices):
                    # Organize the verified files now. Uncertain ones stay in the download directory and
                    # are listed for review instead of holding back the whole collection.
                    dispute = independent_review(sorted(index for index in resolved if index in video_indices), PARTIAL_REVIEW)
                    if dispute:
                        decision["question"] = dispute
                        self.store.remember(f"decision:{task_id}", decision)
                        return {"status": "needs_input", "unresolved": video_indices, "question": dispute}
                    deferred = [{"root": refs[index]["root"], "path": refs[index]["path"],
                                 "reason": f"unverified_{proposed[index].get('reason') or 'supplement'}"
                                 if proposed.get(index, {}).get("ignore") is True else "unresolved",
                                 "detail": (issues.get(index) or result.question or question or "")[:300]}
                                for index in remaining]
                    decision["deferred"] = deferred
                    remaining = []
                elif not remaining:
                    remaining = unresolved
                    question = question or "Review the backend's incomplete or unexpected decision"
                    decision["question"] = question
                self.store.remember(f"decision:{task_id}", decision)
                unresolved = remaining
        changed.update(self._refresh_plan_sources(refs))
        if changed:
            review = self._changed_review(refs, changed)
            if task_id is None:
                raise AgentError("source_changed", review["question"])
            question = review["question"]
            decision_status = "needs_input"
            unresolved = sorted(set(unresolved) | changed)
        if unresolved:
            if manual and remember:
                partial = {}
                for index in video_indices:
                    ref = refs[index]
                    scope = encode([ref["root"], ref["path"], ref["fingerprint"]])
                    if index in unresolved:
                        partial[scope] = "needs_review"
                    else:
                        match = resolved[index]
                        partial[scope] = match.record() if isinstance(match, MediaIdentity) else match
                self.store.remember(f"review:{task_id}", partial)
            return {"status": "waiting" if decision_status == "waiting" else "needs_input",
                    "unresolved": unresolved, "question": question}
        works = [value.record() for value in resolved.values() if isinstance(value, MediaIdentity)]
        existing, ambiguous = ({}, [])
        if any(work["type"] == "tv" for work in works):
            existing, ambiguous = existing_work_dirs(self.files.root("library"), self.store, works)
        items = make_items(self.files, refs, resolved, self.config.link_mode,
                           self.config.destinations, existing)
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
        if ambiguous:
            body["notes"] = {"ambiguous_existing_works": ambiguous}
        if deferred:
            body.setdefault("notes", {})["needs_review"] = deferred
        if skipped_sources:
            body.setdefault("notes", {})["skipped_sources"] = skipped_sources
        plan = self.store.save_plan("organization", body)
        if manual and remember:
            for item in items:
                if item.details.get("tmdb_id"):
                    scope = encode([item.root, item.source, item.fingerprint])
                    self.store.remember(scope, MediaIdentity.from_record(item.details).record())
        return plan

    def _skip_existing(self, plan):
        conflicts = self.executor.validate(plan, preview=True)["conflicts"]
        if not conflicts:
            return plan
        items, skipped = [], []
        for item in plan["items"]:
            if item["target"] in conflicts or item.get("video_target") in conflicts:
                skipped.append(item)
            else:
                items.append(item)
        if not any(Path(item["target"]).suffix.lower() in VIDEO for item in items):
            target, paths = next(iter(conflicts.items()))
            raise AgentError("duplicate_media", f"{target} conflicts with {', '.join(paths)}")
        body = {"items": items, "policy": plan["policy"], "storage": plan["storage"], "skipped": conflicts}
        body["notes"] = {**plan.get("notes", {}), "skipped_items": skipped}
        return self.store.save_plan("organization", body)
