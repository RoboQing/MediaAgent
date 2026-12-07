from dataclasses import asdict
from .adapters import HTTP, secret, tmm_language
from .capabilities import SETUP_KINDS, SETUP_SETTINGS, capability
from .config import AgentError
from .setup import CREDENTIALS, change, get_proposal, propose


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
        return propose(self.store, kind, name, settings)

    @capability('read', audiences=('mcp',))
    def get_setup_proposal(self, proposal_id: str):
        return get_proposal(self.store, proposal_id)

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
