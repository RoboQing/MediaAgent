"""Link plans against the library: validation, apply, rollback, migration, scraping and server refresh.

Relies on Service attributes: config, store, files, executor and integrations, plus settings() and bounds()
from ConfigurationService.
"""

import time
from collections import defaultdict
from ..domain import MediaIdentity
from ..integrations import ScrapeTarget
from ..library.nfo import language_mismatches, missing_metadata
from ..capabilities import capability
from ..config import AgentError


TMM_SETTLE_SECONDS = 15
TMM_SUBMISSIONS = 3


class LibraryService:
    """Execute link plans and coordinate scraper and library verification."""

    @capability('propose', audiences=('mcp',), to={"enum": ["symlink", "hardlink"]},
                targets={"maxItems": 2000, "items": {"type": "string"}})
    def migrate_links(self, limit: int = 100, to: str = "symlink", targets: list[str] | None = None):
        self.bounds(limit, maximum=2000)
        if to not in {"symlink", "hardlink"}:
            raise AgentError("invalid_arguments", "Select hardlink or symlink")
        if targets is not None and (not isinstance(targets, list) or not 1 <= len(targets) <= 2000
                                    or not all(isinstance(value, str) for value in targets)
                                    or len({value.casefold() for value in targets}) != len(targets)):
            raise AgentError("invalid_arguments", "Supply between one and 2000 distinct library targets")
        items, skipped = self.files.migration(limit, to, targets)
        if not items:
            return {"status": "empty", "items": [], "skipped": skipped}
        body = {"items": [item.record() for item in items], "skipped": skipped, "approval_required": True,
                "policy": self.config.policy_version, "storage": self.config.storage_version}
        return self.store.save_plan("migration", body)

    def _check_plan_policy(self, plan_id):
        self.executor.check_configuration()
        if self.get_plan(plan_id)["policy"] != self.config.policy_version:
            raise AgentError("policy_changed", "Plan policy has changed. Generate a plan with the current configuration.")

    @capability('read', audiences=('mcp',))
    def validate_plan(self, plan_id: str, full_scan: bool = False, preview: bool = False):
        if type(full_scan) is not bool:
            raise AgentError("invalid_arguments", "Full scan must be true or false")
        return self.executor.validate(self.store.plan(plan_id), full_scan=full_scan, preview=preview)

    @capability('read', audiences=('mcp',))
    def get_plan(self, plan_id: str):
        return self.store.plan(plan_id)

    @capability('mutate')
    def apply_plan(self, plan_id: str):
        return self.executor.apply(plan_id)

    @capability('read', audiences=('mcp',))
    def check_links(self, limit: int = 100, offset: int = 0):
        self.bounds(limit, offset)
        return self.files.check(limit, offset, self.store.managed_links(self.config.storage_version))

    @capability("read")
    def preview_rollback(self, plan_id: str, job_id: str | None = None):
        return self.executor.rollback(plan_id, preview=True, job_id=job_id)

    @capability('mutate')
    def rollback(self, plan_id: str, expected_digest: str | None = None, job_id: str | None = None):
        return self.executor.rollback(plan_id, expected_digest, job_id=job_id)

    @capability('mutate')
    def scrape_media(self, plan_id: str):
        self.config.require("scrape_metadata")
        with self.store.lock():
            plan = self._verified_organization(plan_id)
            library = self.files.root("library")
            pending = missing_metadata(plan["items"], library)
            if pending:
                adapter = self.integrations.scraper(self.settings("tmm"), self.config.path_space)
                targets_by_kind = defaultdict(list)
                for item in plan["items"]:
                    if item["target"] in pending:
                        targets_by_kind[item["type"]].append(ScrapeTarget(item["target"], MediaIdentity.from_record(item)))
                if adapter.asynchronous:
                    if adapter.busy():
                        return {"verified": False, "missing": pending, "waiting": True}
                    for kind, targets in sorted(targets_by_kind.items()):
                        scope = f"tmm:{plan_id}:{kind}"
                        record = self.store.recall(scope)
                        if isinstance(record, (int, float)):  # recorded by earlier versions
                            record = {"at": record, "count": 1}
                        if record and time.time() - record["at"] < TMM_SETTLE_SECONDS:
                            return {"verified": False, "missing": pending, "waiting": True}
                        if not record or record["count"] < TMM_SUBMISSIONS:
                            adapter.submit(kind, targets, library, retry=bool(record))
                            self.store.remember(scope, {"at": time.time(), "count": (record or {}).get("count", 0) + 1})
                            return {"verified": False, "missing": pending, "waiting": True}
                    return {"verified": False, "missing": pending, "exhausted": True}
                for kind, targets in targets_by_kind.items():
                    adapter.submit(kind, targets, library)
                pending = missing_metadata(plan["items"], library)
            result = {"verified": not pending, "missing": pending}
            if not pending:
                result["language_mismatches"] = language_mismatches(plan["items"], library)
            return result

    def _reset_scrape(self, plan_id):
        for kind in ("movie", "tv"):
            self.store.remember(f"tmm:{plan_id}:{kind}", None)

    def _verified_organization(self, plan_id):
        plan = self.store.plan(plan_id)
        if plan["status"] != "applied" or plan["kind"] != "organization":
            raise AgentError("invalid_state", "Expected an applied organization plan")
        self.executor.validate(plan)
        return plan

    @capability('mutate')
    def refresh_library(self, plan_id: str):
        self.config.require("refresh_plex")
        with self.store.lock():
            plan = self._verified_organization(plan_id)
            self.integrations.media_server(self.settings("plex"), self.config.path_space).refresh({item["type"] for item in plan["items"]})
        return {"requested": True}

    @capability('read', audiences=('mcp',))
    def verify_library(self, plan_id: str):
        plan = self._verified_organization(plan_id)
        missing = self.integrations.media_server(self.settings("plex"), self.config.path_space).verify(plan["items"], self.files.root("library"))
        return {"verified": not missing, "missing": missing}
