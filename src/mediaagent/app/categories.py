"""Read-only library selection shared by category previews and new plans."""

from copy import deepcopy

from ..capabilities import capability
from ..config.preferences import CATEGORY_PRESETS, validate_categories
from ..errors import AgentError
from ..i18n import msg
from ..integrations.metadata.tmdb import category_facts
from ..library.duplicates import existing_work_dirs
from ..recognition.recognition import select_library, work_details
from ..store.store import Store
from .planning import recognition_request


def classification_text(result):
    library = result["library"] or result["folder"]
    reason = result["reason"]
    if reason == "default" and result.get("missing"):
        reason = "missing"
    parts = [msg("category_" + reason, library=library)]
    for match in result["matches"]:
        fields = [msg("category_" + key, values=", ".join(map(str, match[key])))
                  for key in ("genres", "countries", "languages") if key in match]
        parts.append(msg("category_match", index=match["index"] + 1, library=match["library"],
                         conditions=", ".join(fields)))
    return " ".join(parts)


class CategoryService:
    def _existing_show(self, work):
        if work.kind != "tv" or not self.config.library:
            return None
        # A CLI preview must not create a database or persist the directory listing.
        with Store.read_existing(self.config.state) as reader:
            shows, _ = existing_work_dirs(self.files.root("library"), reader, [work.record()],
                                           self.config.storage_version, listing={})
        return shows.get((work.kind, work.tmdb_id))

    def _classification(self, work, source, tmdb, *, preferred=None, existing=None, rules=None, details=None):
        libraries = self.config.layout["libraries"]
        choices = {row["name"] for row in libraries if row["type"] == work.kind}
        rules = self.config.categories if rules is None else rules
        if details is None and tmdb is not None and any(r["library"] in choices for r in rules):
            # The planning request's TMDB adapter already caches this work by type and ID.
            with recognition_request():
                _, details = work_details(tmdb, work.kind, work.tmdb_id)
        facts = category_facts(work.kind, details or {})
        matches, missing = [], set()
        for index, rule in enumerate(rules):
            if rule["library"] not in choices:
                continue
            fields = rule.keys() - {"library"}
            missing.update(fields - facts.keys())
            hits = {key: [value for value in rule[key] if value in facts.get(key, ())] for key in fields}
            if all(hits.values()):
                matches.append({"index": index, "library": rule["library"], **hits})
        result = select_library(work, source, preferred, existing, self.config.destinations, libraries, matches)
        return {**result, "matches": matches, "facts": facts, "missing": sorted(missing)}

    @capability("read")
    def preview_category(self, kind: str | None = None, tmdb_id: int | None = None, source: str | None = None,
                         rules: list[dict] | None = None):
        """List available presets and optionally try a TMDB work against the draft rules."""
        libraries = self.config.layout["libraries"]
        rules = self.config.categories if rules is None else validate_categories(rules, libraries)
        response = {"presets": deepcopy(CATEGORY_PRESETS), "rules": rules, "libraries": libraries,
                    "revision": self.config.fingerprint[2]}
        if kind is None and tmdb_id is None and source is None:
            return response
        if kind not in ("movie", "tv") or type(tmdb_id) is not int or tmdb_id < 1:
            raise AgentError("invalid_arguments", msg("category_work"))
        if source is not None and (not isinstance(source, str) or source not in self.config.roots):
            raise AgentError("invalid_arguments", msg("app_source_root"))
        with recognition_request():
            tmdb = self.tmdb()
            work, details = work_details(tmdb, kind, tmdb_id, respect_content_filter=True)
        result = self._classification(work, source, tmdb, existing=self._existing_show(work), rules=rules, details=details)
        return {**response, **result, "reason_text": classification_text(result), "work": work.record()}
