"""Setup status, reviewable setup proposals and integration settings.

Relies on Service attributes: config, store, integrations and setup_active.
Provides settings(), bounds(), tmdb() and qbit() to the other services.
"""

from dataclasses import asdict
from ..integrations.http import HTTP, secret
from ..integrations.scrapers.tmm import tmm_language
from ..capabilities import OFFSET, PAGE_100, SETUP_KINDS, SETUP_SETTINGS, capability
from ..config import AgentError
from ..config.proposals import (CREDENTIALS, PROPOSAL_STATES, change, file_references, get_proposal, list_proposals,
                                matching_proposals, proposal_status, propose, propose_rotation)
from ..store.store import AUDIT_INTERFACE
from . import secrets


def credential_fields(proposal):
    change = proposal["after"]
    return [(field, reference) for field in CREDENTIALS.get(change["kind"], ())
            if (reference := change["settings"].get(field + "_file"))]


def with_credentials(proposal, in_use):
    return {**proposal, "credentials": [
        {"field": field, "reference": reference, "provided": secrets.private_value_provided(reference),
         "in_use": reference in in_use}
        for field, reference in credential_fields(proposal)
        if reference in in_use or reference not in proposal.get("inherited", ())]}


class ConfigurationService:
    """Configuration, credentials, and adapter construction."""

    def reload_setup(self):
        active = self.store.recall("setup:active") or {}
        if active != self.setup_active:
            self.config.configure({key: value for key, value in active.items() if value["kind"] != "mounts"})
            self.setup_active = active
            self.config.active_setup = active

    @capability('read', audiences=('mcp', 'chat'))
    def setup_status(self):
        result = {"ai_configured": bool(self.config.data.get("intelligence", {}).get("default")),
                  "storage_configured": bool(self.config.roots and self.config.library), "integrations": [],
                  "automation": asdict(self.config.automation), "destinations": list(self.config.destinations),
                  "permissions": self.config.permissions,
                  "metadata_language": {"library": self.config.language,
                                        "tmm_scraper_language": tmm_language(self.config.language)},
                  "recognition_verify": self.config.verify_rules}
        for kind, fields in CREDENTIALS.items():
            settings = self.config.data.get(kind, {})
            integrations = settings if kind == "qbittorrent" else ({"default": settings} if settings else {})
            for name, settings in integrations.items():
                credentials = {}
                for field in fields:
                    try:
                        credentials[field] = bool(secret(settings, field))
                    except AgentError:
                        credentials[field] = False
                public = {key: settings[key] for key in ("visible_root", "mappings", "category", "sections") if key in settings}
                if "url" in settings:
                    try:
                        public["url"] = HTTP(settings["url"]).url
                    except AgentError:
                        pass
                result["integrations"].append({"kind": kind, "name": name, "credentials_ready": credentials,
                                               "settings": public})
        return result

    @capability('propose', audiences=('mcp', 'chat'), kind=SETUP_KINDS, settings=SETUP_SETTINGS)
    def propose_service(self, kind: str, name: str, settings: dict):
        with self.store.lock("setup"):
            return propose(self.store, self.config, kind, name, settings)

    @capability('propose', audiences=('mcp', 'chat'), kind={"enum": list(CREDENTIALS)},
                description="Propose fresh credential references for an existing integration. "
                            "The operator enters all new values privately and approves after verification.")
    def propose_credential_rotation(self, kind: str, name: str):
        with self.store.lock("setup"):
            return propose_rotation(self.store, self.config, kind, name)

    @capability('read', audiences=('mcp', 'chat', 'goal'))
    def get_setup_proposal(self, proposal_id: str):
        with self.store.lock("setup"):
            draft = get_proposal(self.store, proposal_id)
            active = self.store.recall("setup:active") or {}
            return with_credentials({**draft, "status": proposal_status(draft, active)},
                                    self.active_credential_references(active))

    @capability('read', audiences=('mcp',), status={"enum": list(PROPOSAL_STATES)}, limit=PAGE_100, offset=OFFSET,
                description="List setup proposals, newest first, as waiting for approval, applied or superseded")
    def list_setup_proposals(self, status: str | None = None, limit: int = 100, offset: int = 0):
        """List setup proposals, newest first, as waiting for approval, applied or superseded."""
        self.bounds(limit, offset, 100)
        with self.store.lock("setup"):
            active = self.store.recall("setup:active") or {}
            in_use = self.active_credential_references(active)
            return [with_credentials(item, in_use) for item in list_proposals(self.store, active, status, limit, offset)]

    def retire_loaded_credentials(self):
        # A worker retains its TOML even if the file is later edited. Retire web
        # permissions for any staged fields it could read from that configuration.
        loaded = {ref for ref in file_references(self.config.base) if secrets.PRIVATE_REFERENCE.fullmatch(ref)}
        if loaded and any(loaded.intersection(file_references(draft["after"]))
                          for _, draft, _ in self.store.recall_all("setup:draft:")):
            with self.store.lock("setup"):
                self.store.remember_many([], forget=[f"setup:staged:{ref}" for ref in loaded])

    def active_credential_references(self, active):
        return set(file_references(self.config.effective_data(active, from_disk=True)))

    def replace_private_credential(self, reference, value):
        """Terminal-only replacement, including files referenced by the live setup."""
        with self.store.lock("setup"):
            secrets.write_private_value(reference, value)
            self.store.remember_many([], forget=[f"setup:staged:{reference}"])

    def provide_credential(self, reference, value):
        # Serialize the eligibility check and write with setup approval and rollback.
        with self.store.lock("setup"):
            active = self.store.recall("setup:active") or {}
            if reference in self.active_credential_references(active):
                raise AgentError("invalid_state", "Credential is in use. Propose a credential change instead.")
            pending = matching_proposals(self.store, active, "NEEDS_APPROVAL")
            owners = [proposal["id"] for proposal in pending if reference not in proposal.get("inherited", ())
                      and any(ref == reference for _, ref in credential_fields(proposal))]
            scope = f"setup:staged:{reference}"
            identity = (secrets.private_file_identity(reference)
                        if isinstance(reference, str) and secrets.PRIVATE_REFERENCE.fullmatch(reference) else None)
            if identity is not None:
                marker = self.store.recall(scope) or {}
                if marker.get("proposal") not in owners or marker.get("file") != identity:
                    raise AgentError("invalid_state", "Credential file already exists. Propose a credential change.")
                owner = marker["proposal"]
            elif owners:
                owner = owners[0]
            else:
                raise AgentError("not_found", "Unknown pending credential")
            written = secrets.write_private_value(reference, value, expected_file=identity)
            self.store.remember(scope, {"proposal": owner, "file": written})
            context = AUDIT_INTERFACE.set("web")
            try:
                self.store.audit(reference, "credential_provided")
            finally:
                AUDIT_INTERFACE.reset(context)
        return {"reference": reference, "provided": True}

    @capability('mutate')
    def approve_setup(self, proposal_id: str):
        return change(self, proposal_id)

    @capability('mutate')
    def rollback_setup(self, proposal_id: str):
        return change(self, proposal_id, rollback=True)

    @staticmethod
    def bounds(limit, offset=0, maximum=1000):
        if type(limit) is not int or type(offset) is not int or not 1 <= limit <= maximum or offset < 0:
            raise AgentError("invalid_arguments", f"Expected 1 <= limit <= {maximum} and nonnegative offset")

    def settings(self, key):
        value = self.config.data.get(key)
        if not value:
            raise AgentError("configuration", f"Configure {key} to use this capability")
        return value

    def tmdb(self, required=True):
        settings = self.config.data.get("tmdb")
        if settings:
            return self.integrations.metadata(settings, self.config.language)
        if required:
            return self.integrations.metadata(self.settings("tmdb"), self.config.language)
        return None

    def qbit(self, name):
        settings = self.config.data.get("qbittorrent", {}).get(name)
        if not settings:
            raise AgentError("not_found", "Unknown qBittorrent instance")
        return self.integrations.downloader(name, settings, self.config.roots, self.config.path_space)
