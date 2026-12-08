"""HTTP listener security shared by the MCP server and the WebUI.

Bearer authentication for ASGI apps, the TLS requirement for listeners that are not bound to a loopback
address, and the allowed Host and Origin settings used for DNS rebinding protection.
"""

from dataclasses import dataclass
from hmac import compare_digest

from ..errors import AgentError


LOOPBACK = frozenset({"127.0.0.1", "::1"})


async def unauthorized(send):
    await send({"type": "http.response.start", "status": 401,
                "headers": [(b"www-authenticate", b"Bearer")]})
    await send({"type": "http.response.body", "body": b"Unauthorized"})


def authenticated(app, token):
    """Wrap an ASGI app so every HTTP request must carry exactly one matching bearer token."""
    expected = b"Bearer " + token.encode("ascii")

    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            auth = [value for name, value in scope["headers"] if name == b"authorization"]
            if len(auth) != 1 or not compare_digest(auth[0], expected):
                await unauthorized(send)
                return
        await app(scope, receive, send)

    return wrapped


def require_bearer_token(token, name):
    """Reject a configured bearer token that is short, non-ASCII or contains whitespace."""
    if len(token) < 32 or not token.isascii() or any(char.isspace() for char in token):
        raise AgentError("configuration", f"Use an ASCII {name} bearer token of at least 32 characters")
    return token


def default_hosts(port):
    return [f"127.0.0.1:{port}", f"[::1]:{port}", f"localhost:{port}"]


@dataclass(frozen=True)
class Listener:
    host: str
    port: int
    certificate: str | None
    key: str | None
    allowed_hosts: list
    allowed_origins: list


def listener(settings, default_port, name, *, allow_insecure_http=False):
    """Read listener settings and require TLS on non-loopback binds unless explicitly allowed."""
    host = settings.get("bind", "127.0.0.1")
    port = settings.get("port", default_port)
    cert, key = settings.get("tls_certificate"), settings.get("tls_key")
    if host not in LOOPBACK and not (cert and key) and not allow_insecure_http:
        raise AgentError("configuration", f"A non-loopback {name} listener requires TLS")
    return Listener(host, port, cert, key, settings.get("allowed_hosts", default_hosts(port)),
                    settings.get("allowed_origins", []))
