"""HTTP listener security shared by the MCP server and the WebUI.

Bearer authentication for ASGI apps, the TLS requirement for listeners that are not bound to a loopback
address, and the allowed Host and Origin settings used for DNS rebinding protection.
"""

from hmac import compare_digest

from ..app.configuration import default_hosts, listener, require_bearer_token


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
