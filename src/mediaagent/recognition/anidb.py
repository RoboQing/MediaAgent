"""On-demand AniDB evidence for a single authorized source video."""

import hashlib
import os
import re
import socket
import threading
import time

from ..errors import AgentError
from ..i18n import msg
from ..integrations.http import secret
from ..library.files import fingerprint


BLOCK = 9_728_000
PEER = ("api.anidb.net", 9000)


def ed2k(path, expected):
    from Crypto.Hash import MD4

    aggregate = MD4.new()
    with path.open("rb") as handle:
        if fingerprint(os.fstat(handle.fileno())) != expected:
            raise AgentError("source_changed", msg("provider_before_hash"))
        count = 0
        while block := handle.read(BLOCK):
            digest = MD4.new(block).digest()
            aggregate.update(digest)
            count += 1
        if fingerprint(os.fstat(handle.fileno())) != expected or fingerprint(path.lstat()) != expected:
            raise AgentError("source_changed", msg("provider_during_hash"))
    if count == 0:
        return [MD4.new().hexdigest()]
    primary = digest.hex() if count == 1 else aggregate.hexdigest()
    if expected[2] % BLOCK:
        return [primary]
    # eDonkey and eMule differ only at exact part boundaries. Try both on a miss.
    aggregate.update(MD4.new().digest())
    return [aggregate.hexdigest(), primary]


def file_result(code, lines):
    if code in (320, 322):
        return {"status": "unknown" if code == 320 else "ambiguous"}
    if code != 220 or len(lines) != 1:
        raise ValueError
    fields = lines[0].split("|")
    if len(fields) < 8 or not all(re.fullmatch(r"[1-9][0-9]{0,9}", f) for f in fields[:3]):
        raise ValueError
    fid, aid, eid, other, title, number, english, japanese = fields[:8]
    return {"status": "matched", "file_id": int(fid), "anime_id": int(aid), "episode_id": int(eid),
            "other_episodes": other, "anime_title": title, "episode_number": number,
            "episode_title_en": english, "episode_title_ja": japanese}


class Client:
    def __init__(self):
        self.lock = threading.Lock()
        self.sock = self.cipher = self.session = self.identity = self.timer = None
        self.next_packet = 0

    def reset(self):
        if self.timer:
            self.timer.cancel()
        if self.sock:
            self.sock.close()
        self.sock = self.cipher = self.session = self.identity = self.timer = None

    def expire(self):
        with self.lock:
            if self.timer is threading.current_thread():
                try:
                    self.command("LOGOUT", s=self.session)
                except (ValueError, OSError, AgentError):
                    pass
                finally:
                    self.reset()

    def command(self, name, **params):
        from Crypto.Util.Padding import pad, unpad

        parts = []
        for key, value in params.items():
            if any(ord(char) < 32 for char in value):
                raise ValueError
            parts.append(key + "=" + value.replace("&", "&amp;"))
        packet = (name + " " + "&".join(parts)).encode()
        if len(packet) > 1350:
            raise ValueError
        if self.cipher:
            packet = self.cipher.encrypt(pad(packet, 16))
        wait = self.next_packet - time.monotonic()
        if wait > 5:
            raise AgentError("remote_unavailable", msg("provider_anidb_wait"))
        if wait > 0:
            time.sleep(wait)
        self.next_packet = time.monotonic() + 4.1
        self.sock.send(packet)
        reply = self.sock.recv(8192)
        if self.cipher:
            reply = unpad(self.cipher.decrypt(reply), 16)
        header, *lines = reply.decode("utf-8").rstrip("\n").split("\n")
        if not re.fullmatch(r"[0-9]{3} [^\r\n]+", header):
            raise ValueError
        code = int(header[:3])
        if code >= 500 or code in (394, 309):
            self.next_packet = time.monotonic() + (86400 if code in (504, 555) else 1800)
            raise AgentError("remote_unavailable", msg("provider_anidb_status", code=code))
        return code, header[4:].split()[0], lines

    def lookup(self, credentials, port, size, digest):
        from Crypto.Cipher import AES

        user, password, key = credentials
        identity = (port, hashlib.sha256(repr(credentials).encode()).digest())
        with self.lock:
            try:
                if identity != self.identity:
                    self.reset()
                    self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    self.sock.settimeout(6)
                    self.sock.bind(("", port))
                    self.sock.connect(PEER)
                    code, salt, _ = self.command("ENCRYPT", user=user, type="1")
                    if code != 209:
                        raise ValueError
                    self.cipher = AES.new(hashlib.md5((key + salt).encode(), usedforsecurity=False).digest(), AES.MODE_ECB)
                    code, session, _ = self.command("AUTH", user=user, **{"pass": password}, protover="3",
                                                    client="mediaagent", clientver="1", enc="UTF-8")
                    if code not in (200, 201) or not re.fullmatch(r"[a-zA-Z0-9]{4,8}", session):
                        raise ValueError
                    self.session, self.identity = session, identity
                code, _, lines = self.command("FILE", size=str(size), ed2k=digest, fmask="6400000000",
                                              amask="0080D000", s=self.session)
                answer = file_result(code, lines)
                if self.timer:
                    self.timer.cancel()
                self.timer = threading.Timer(120, self.expire)
                self.timer.daemon = True
                self.timer.start()
                return answer
            except AgentError:
                self.reset()
                raise
            except (ValueError, OSError, IndexError):
                self.reset()
                self.next_packet = max(self.next_packet, time.monotonic() + 60)
                raise AgentError("remote_unavailable", msg("provider_anidb_unavailable")) from None


_client = Client()


def evidence(path, settings, store):
    """Called only after source path authorization. Cache by file identity, including mtime."""
    if not settings.get("enabled"):
        return {"status": "disabled"}
    port = settings.get("local_port", 19001)
    if type(port) != int or not 1024 < port <= 65535:
        return {"status": "configuration"}
    try:
        stamp = fingerprint(path.lstat())
        scope = "anidb:v1:" + hashlib.sha256(repr((str(path), stamp)).encode()).hexdigest()
        cached = store.recall(scope) or {}
        if cached.get("expires", 0) > time.time():
            return cached["result"]
        creds = tuple(secret(settings, field) for field in ("username", "password", "api_key"))
        hashes = cached.get("hashes")
        if not hashes:
            hashes = ed2k(path, stamp)
            store.remember(scope, {"hashes": hashes})
        for digest in hashes:
            result = _client.lookup(creds, port, stamp[2], digest)
            if result["status"] != "unknown":
                break
        if fingerprint(path.lstat()) != stamp:
            return {"status": "source_changed"}
        ttl = 30 if result["status"] == "matched" else 1
        store.remember(scope, {"hashes": hashes, "result": result, "expires": time.time() + ttl * 86400})
        return result
    except ImportError:
        return {"status": "missing_dependency"}
    except AgentError as exc:
        return {"status": exc.code}
    except OSError:
        return {"status": "file_unavailable"}
