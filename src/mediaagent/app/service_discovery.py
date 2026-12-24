"""Read-only setup checks. Only the fixed local candidates receive discovery requests."""

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from contextvars import copy_context
from xml.etree import ElementTree

from ..i18n import msg
from ..capabilities import capability
from ..config.catalog import SETTINGS_CATALOG
from ..config.proposals import CREDENTIALS, downloader_uses_login, verify
from ..errors import AgentError
from ..integrations.http import REQUEST_DEADLINE
from ..integrations.probe_http import ProbeHTTP
from ..integrations.scrapers.tmm import local_tmm_ready
from .configuration import integration_instances, service_details
from .settings import verification_reason


def _qbittorrent_address():
    # The optional Web UI uses the same port on both sides of the Docker mapping.
    profiles = os.getenv("COMPOSE_PROFILES", "").split(",")
    port = os.getenv("QBITTORRENT_PORT", "18080")
    if "qbittorrent" in profiles and re.fullmatch(r"[1-9][0-9]{3,4}", port) and 1024 <= int(port) <= 65535:
        return f"http://qbittorrent:{port}"
    return "http://qbittorrent:8080"


CANDIDATES = {
    "qbittorrent": {_qbittorrent_address(): "qbittorrent", "http://host.docker.internal:8080": "qbittorrent",
                    "http://transmission:9091": "transmission", "http://host.docker.internal:9091": "transmission",
                    "http://deluge:8112": "deluge", "http://host.docker.internal:8112": "deluge"},
    "plex": {"http://plex:32400": "plex", "http://host.docker.internal:32400": "plex",
             "http://jellyfin:8096": "jellyfin", "http://emby:8096": "emby", "http://host.docker.internal:8096": "jellyfin"},
    "tmm": {"http://tmm:7878": "tmm", "http://host.docker.internal:7878": "tmm"},
}
PUBLIC_PATH = {"qbittorrent": "/", "plex": "/identity", "tmm": "/api/docs",
               "transmission": "/transmission/web/", "deluge": "/", "jellyfin": "/System/Info/Public",
               "emby": "/emby/System/Info/Public"}
TIMEOUT = 2
# Shared capacity also bounds overlapping rechecks when a resolver stalls.
POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="service-check")


def probe_candidate(kind, address):
    kind = CANDIDATES.get(kind, {}).get(address, kind)
    client = ProbeHTTP(address, timeout=TIMEOUT, direct=True)
    client.response_limit = 524288 if kind == "tmm" else 65536
    try:
        body = client.request(PUBLIC_PATH[kind])
        if kind == "qbittorrent":
            return bool(re.search(rb"<title>\s*qBittorrent(?:\s+Web\s*UI)?\s*</title>", body, re.I))
        if kind in {"transmission", "deluge"}:
            title = re.search(rb"<title>\s*([^<]{1,100})</title>", body, re.I)
            return bool(title and re.search(rb"\b" + kind.encode() + rb"\b", title[1], re.I))
        if kind == "plex":
            root = ElementTree.fromstring(body)
            return root.tag == "MediaContainer" and bool(root.get("machineIdentifier") and root.get("version"))
        reply = json.loads(body)
        if kind in {"jellyfin", "emby"}:
            if not isinstance(reply, dict) or not all(isinstance(reply.get(k), str) and reply[k] for k in ("Version", "Id")):
                return False
            # Both products use port 8096. Only accept a known product, never a remote-supplied name.
            return {"Jellyfin Server": "jellyfin", "Emby Server": "emby"}.get(str(reply.get("ProductName")), False)
        info = reply.get("info") if isinstance(reply, dict) else None
        return (isinstance(info, dict) and isinstance(info.get("title"), str)
                and "tinymediamanager" in info["title"].lower() and "openapi" in reply)
    except (AgentError, OSError, ValueError, ElementTree.ParseError, RecursionError) as exc:
        return None if isinstance(exc, TimeoutError) or time.monotonic() >= client.deadline else False


def configured_check(service, row, settings):
    kind, name = row["kind"], row["name"]
    token = REQUEST_DEADLINE.set(time.monotonic() + TIMEOUT)
    try:
        if kind == "tmm" and settings.get("executable") and not (settings.get("url") or settings.get("url_env")):
            if not local_tmm_ready(settings):
                return {**row, "status": "failed", "message": msg("missing_tmm")}
        else:
            candidate = settings
            if kind == "tmm":
                candidate = {**settings, "request_timeout": min(settings.get("request_timeout", TIMEOUT), TIMEOUT)}
            verify(service.config, {"kind": kind, "name": name, "settings": candidate}, service.integrations,
                   details=row)
        return {**row, "status": "connected"}
    except Exception as exc:
        if kind == "qbittorrent" and not downloader_uses_login(settings):
            row["needs_login"] = (getattr(exc, "http_status", None) in {401, 403}
                                  or getattr(exc, "code", None) == "authentication")
        if kind == "plex" and isinstance(exc, AgentError) and (exc.details or {}).get("reason") == "plex_not_found":
            row["choose_libraries"] = True
        return {**row, "status": "failed", "message": verification_reason(exc, kind)}
    finally:
        REQUEST_DEADLINE.reset(token)


class ServiceDiscovery:
    @capability("read", hidden=("kinds", "instance"))
    def detect_services(self, *, kinds=("qbittorrent", "plex", "tmm", "tmdb", "resource_source"), instance=None):
        """Test configured integrations and identify known local services without saving anything."""
        checks = []
        probes = {}
        for kind in kinds:
            configured = integration_instances(self.config, kind)
            for name, settings in configured.items():
                if instance and name != instance:
                    continue
                environment = {field: settings[field + "_env"] for field in ("url", *CREDENTIALS[kind])
                               if settings.get(field + "_env") and not settings.get(field + "_file")}
                row = {"kind": kind, "name": name, "configured": True, "environment": environment}
                row.update(service_details(kind, settings))
                if kind == "qbittorrent":
                    mode = self.config.download_path_mode(name)
                    row["download_path"] = SETTINGS_CATALOG["downloadPaths"][mode or "missing"]
                future = POOL.submit(copy_context().run, configured_check, self, row.copy(), settings)
                checks.append((row, future))
            if not configured and kind != "resource_source":
                row = {"kind": kind, "name": kind if kind == "qbittorrent" else "default", "configured": False}
                if kind == "tmdb" and (url_env := self.config.data.get(kind, {}).get("url_env")):
                    row["environment"] = {"url": url_env}
                probes[kind] = [(url, POOL.submit(probe_candidate, kind, url)) for url in CANDIDATES.get(kind, ())]
                checks.append((row, None))

        futures = [future for _, future in checks if future]
        futures.extend(future for candidates in probes.values() for _, future in candidates)
        done, pending = wait(futures, timeout=TIMEOUT + 0.5)
        for future in pending:
            future.cancel()
        rows = []
        for row, future in checks:
            if future in done:
                rows.append(future.result())
            elif future:
                rows.append({**row, "status": "failed", "message": verification_reason(TimeoutError(), row["kind"])})
            else:
                candidates = probes[row["kind"]]
                results = {url: probe.result() if probe in done else None for url, probe in candidates}
                addresses = [url for url, found in results.items() if found]
                complete = None not in results.values()
                if not complete:
                    row.update(complete=False, message=verification_reason(TimeoutError(), row["kind"]))
                address = addresses[0] if complete and len(addresses) == 1 else None
                kind = row["kind"]
                if kind in {"qbittorrent", "plex"} and addresses:
                    row["candidate_types"] = {url: (results[url] if results[url] in ("jellyfin", "emby")
                                                    else CANDIDATES[kind][url]) for url in addresses}
                    if address:
                        row["type"] = row["candidate_types"][address]
                rows.append({**row, "status": "found" if addresses else "missing", "candidates": addresses,
                             "address": address})
        offline = []
        for name in self.config.roots:
            try:
                self.files.verify_source(name)
            except (AgentError, OSError):
                offline.append(name)
        return {"revision": self.config.fingerprint[2], "services": rows, "offline_folders": offline}
