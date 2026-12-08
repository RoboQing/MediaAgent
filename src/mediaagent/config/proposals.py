"""Reviewable configuration changes and opaque credential references.

Credential values are written by app.secrets, never here.
"""

import hashlib
import re
from pathlib import Path

from ..integrations.http import HTTP, secret
from .settings import PROPOSABLE_PERMISSIONS, AgentError, Automation, Config, parse_destinations, parse_permissions
from ..library.files import Files
from ..store.store import encode
from ..paths.topology import absolute, translate


CREDENTIALS = {"qbittorrent": ("username", "password"), "tmm": ("key",), "plex": ("token",)}


def normalize(kind, name, settings):
    if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", name) or not isinstance(settings, dict):
        raise AgentError("invalid_arguments", "Provide an integration name and settings object")
    if kind == "storage":
        if set(settings) != {"sources", "library"} or not isinstance(settings["sources"], dict):
            raise AgentError("invalid_arguments", "Provide sources and library mount paths")
        for key, path in settings["sources"].items():
            if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", key) or key in {"library", "uploads"}:
                raise AgentError("invalid_arguments", "Invalid source name")
            absolute(path)
        absolute(settings["library"])
        return settings
    if kind == "mounts":
        if set(settings) != {"mounts"}:
            raise AgentError("invalid_arguments", "Provide mount evidence rows")
        translate(Path.cwd(), settings["mounts"])
        return settings
    # Policy sections share the configuration file's validation.
    if kind == "permissions":
        if not settings:
            raise AgentError("invalid_arguments", "Expected at least one permission")
        parse_permissions(settings, PROPOSABLE_PERMISSIONS)
        return settings
    if kind == "automation":
        Automation.parse(settings)
        return settings
    if kind == "destinations":
        if set(settings) != {"rules"}:
            raise AgentError("invalid_arguments", "Expected organization destination rules")
        parse_destinations(settings["rules"])
        return settings
    options = {"qbittorrent": {"mappings", "category"}, "tmm": {"visible_root"}, "plex": {"visible_root", "sections"}}
    if kind not in options or set(settings) - ({"url"} | options[kind]) or not isinstance(settings.get("url"), str):
        raise AgentError("invalid_arguments", "Expected a supported integration with public settings only")
    origin = HTTP(settings["url"]).url  # Parse locally. Connecting is an operator action.
    if kind == "qbittorrent":
        mappings = settings.get("mappings", [])
        if not isinstance(mappings, list) or len(mappings) > 32:
            raise AgentError("invalid_arguments", "Expected source mappings")
        for mapping in mappings:
            if (not isinstance(mapping, dict) or set(mapping) != {"remote", "source"}
                    or not isinstance(mapping["source"], str)):
                raise AgentError("invalid_arguments", "Expected remote root and a source identifier")
            absolute(mapping["remote"])
        if "category" in settings and not isinstance(settings["category"], str):
            raise AgentError("invalid_arguments", "Expected a category name")
    if "visible_root" in settings:
        absolute(settings["visible_root"])
    if kind == "plex":
        sections = settings.get("sections")
        if (not isinstance(sections, dict) or set(sections) != {"tv", "movie"}
                or any(type(value) is not int or value < 1 for value in sections.values())):
            raise AgentError("invalid_arguments", "Supply the Plex section IDs for TV and movies")
    scope = hashlib.sha256(origin.encode()).hexdigest()[:12]
    private = {f"{field}_file": f"{kind}_{name}_{scope}_{field}" for field in CREDENTIALS[kind]}
    return {**settings, "url": origin, **private}


def propose(store, kind, name, settings):
    if not isinstance(kind, str):
        raise AgentError("invalid_arguments", "Invalid integration kind")
    settings = normalize(kind, name, settings)
    current = store.recall("setup:active") or {}
    integration = name if kind == "qbittorrent" else "default"
    key = f"{kind}:{integration}"
    previous = current.get(key)
    if previous and kind in {"automation", "permissions"}:
        settings = {**previous["settings"], **settings}
    if kind in CREDENTIALS and previous and previous["settings"].get("url") == settings["url"]:
        settings = {**previous["settings"], **settings}
        for field in CREDENTIALS[kind]:
            reference = f"{field}_file"
            settings[reference] = previous["settings"][reference]
    change = {"kind": kind, "name": integration, "settings": settings}
    draft = {"key": key, "before": previous, "after": change}
    identifier = hashlib.sha256(encode(draft).encode()).hexdigest()[:32]
    if not store.recall(f"setup:draft:{identifier}"):
        store.remember(f"setup:draft:{identifier}", draft)
    return {"id": identifier, "status": "NEEDS_APPROVAL", **draft}


def verify(config, change, integrations):
    """Check a proposed change against the candidate configuration.

    External clients come from the injected integrations, and their replies are untrusted.
    """
    kind, settings = change["kind"], change["settings"]
    for field in CREDENTIALS.get(kind, ()):
        if not secret(settings, field):
            raise AgentError("configuration", f"Private input required for {field}")
    if kind == "qbittorrent":
        if any(mapping["source"] not in config.roots for mapping in settings.get("mappings", [])):
            raise AgentError("configuration", "A qBittorrent mapping references an unconfigured source")
        downloader = integrations.downloader(change["name"], settings, config.roots, config.path_space)
        version = downloader.api_version()  # untrusted: only a dotted number counts as access
        if not isinstance(version, str) or not re.fullmatch(r"\d+(?:\.\d+)+", version, re.ASCII):
            raise AgentError("authentication", "Unable to verify qBittorrent API access")
        return "authenticated_api"
    if kind == "tmm":
        integrations.scraper(settings, config.path_space).busy()
        return "authenticated_api_remote_path_unverified"
    if kind == "plex":
        sections = integrations.media_server(settings, config.path_space).libraries()  # untrusted
        wanted = {("movie", str(int(settings["sections"]["movie"]))), ("show", str(int(settings["sections"]["tv"])))}
        if not isinstance(sections, (set, frozenset)) or not wanted <= sections:
            raise AgentError("configuration", "Provided Plex libraries are unavailable")
        return "authenticated_sections_remote_path_unverified"
    if kind == "storage":
        files = Files(config)
        for name in [*config.roots, "library"]:
            files.root(name)
        return "local_roots_accessible"
    if kind == "permissions":
        return "policy_validated"
    if kind in {"automation", "destinations"}:
        if kind == "automation":
            if any(source not in config.roots for source in settings.get("scan_sources", [])):
                raise AgentError("configuration", "An automation rule uses an unknown source")
            for rule in settings.get("triggers", []):
                if ("source" in rule and rule["source"] not in config.roots
                        or "instance" in rule and rule["instance"] not in config.data.get("qbittorrent", {})):
                    raise AgentError("configuration", "A trigger uses an unknown source or downloader")
        else:
            for rule in settings["rules"]:
                if "source" in rule and rule["source"] not in config.roots:
                    raise AgentError("configuration", "A destination rule uses an unknown source")
        return "policy_validated"
    return "mount_evidence_recorded"


def get_proposal(store, identifier):
    if not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{32}", identifier):
        raise AgentError("invalid_arguments", "Invalid setup proposal identifier")
    draft = store.recall(f"setup:draft:{identifier}")
    if not draft:
        raise AgentError("not_found", "Unknown setup proposal")
    return {"id": identifier, **draft}


PROPOSAL_STATES = ("NEEDS_APPROVAL", "APPLIED", "SUPERSEDED")


def matching_proposals(store, status=None):
    """Setup proposals, newest first, with their state against the active setup.

    A proposal can be approved while the active value still equals its starting point. It is applied when
    the active value equals its result, and superseded when the setup has since moved elsewhere.
    """
    if status is not None and status not in PROPOSAL_STATES:
        raise AgentError("invalid_arguments", "Unknown setup proposal status")
    current = store.recall("setup:active") or {}
    for scope, draft, created in store.recall_all("setup:draft:"):
        active = current.get(draft["key"])
        state = ("APPLIED" if active == draft["after"] else "NEEDS_APPROVAL" if active == draft["before"]
                 else "SUPERSEDED")
        if status in (None, state):
            yield {"id": scope.removeprefix("setup:draft:"), "status": state, "created": created, **draft}


def list_proposals(store, status=None, limit=100, offset=0):
    return list(matching_proposals(store, status))[offset:offset + limit]


def change(service, identifier, rollback=False):
    store = service.store
    with store.lock("setup"), store.lock("worker"), store.lock("execution"):
        draft = get_proposal(store, identifier)
        current = store.recall("setup:active") or {}
        subject = draft["key"]
        expected, replacement = ((draft["after"], draft["before"]) if rollback else (draft["before"], draft["after"]))
        if current.get(subject) != expected:
            raise AgentError("configuration_changed", "Setup changed since this proposal was prepared")
        if replacement is None:
            current.pop(subject, None)
        else:
            current[subject] = replacement
        candidate = Config(service.config.filename)
        candidate.configure({key: value for key, value in current.items() if value["kind"] != "mounts"})
        verification = (verify(candidate, replacement, service.integrations) if replacement and not rollback
                        else "rolled_back")
        store.remember("setup:active", current)
        service.reload_setup()
        return {"id": identifier, "status": "ROLLED_BACK" if rollback else "APPLIED", "verification": verification}
