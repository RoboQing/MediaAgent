from functools import partial, wraps
from hmac import compare_digest

from .adapters import secret
from .config import AgentError
from .service import REGISTRY
from .service_goals import GOAL_CONTEXT, token_digest


def authenticated(app, token):
    expected = b"Bearer " + token.encode("ascii")

    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            auth = [value for name, value in scope["headers"] if name == b"authorization"]
            if len(auth) != 1 or not compare_digest(auth[0], expected):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"www-authenticate", b"Bearer")]})
                await send({"type": "http.response.body", "body": b"Unauthorized"})
                return
        await app(scope, receive, send)

    return wrapped


def goal_authenticated(app, service):
    async def wrapped(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)
        headers = [value for name, value in scope["headers"] if name == b"authorization"]
        claim = None
        if len(headers) == 1 and headers[0].isascii() and headers[0].startswith(b"Bearer "):
            token = headers[0][7:]
            if len(token) == 43:
                digest = token_digest(token.decode("ascii"))
                if goal := service.goals.active(digest):
                    claim = (goal, digest)
        if claim is None:
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"www-authenticate", b"Bearer")]})
            return await send({"type": "http.response.body", "body": b"Unauthorized"})
        context = GOAL_CONTEXT.set(claim)
        try:
            return await app(scope, receive, send)
        finally:
            GOAL_CONTEXT.reset(context)

    return wrapped


def create_server(service, transport_security=None, audience="mcp"):
    try:
        from anyio import to_thread
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise AgentError("missing_dependency", "Install mediaagent[mcp]") from exc

    def wrap(function, visibility):
        @wraps(function)
        async def run(**arguments):
            try:
                return await to_thread.run_sync(partial(service.invoke, function.__name__, arguments, visibility))
            except AgentError as exc:
                return {"error": {"code": exc.code, "message": str(exc)}}
        return run

    server = FastMCP("MediaAgent", stateless_http=True, json_response=True,
                     transport_security=transport_security, max_request_body_size=1024 * 1024)
    audiences = ("planner", "goal") if audience == "goal" else ("mcp",)
    for visibility in audiences:
        for name in REGISTRY.names(visibility):
            decision = REGISTRY.get(name, visibility)
            server.add_tool(wrap(getattr(service, name), visibility), name=name,
                            description=decision.schema()["description"])
    return server


def run(service, transport):
    if transport == "stdio":
        create_server(service).run(transport="stdio")
        return
    try:
        import uvicorn
        from mcp.server.transport_security import TransportSecuritySettings
    except ImportError as exc:
        raise AgentError("missing_dependency", "Install mediaagent[mcp]") from exc

    audience = "goal" if transport == "goal-http" else "mcp"
    settings = service.settings("goal_mcp" if audience == "goal" else "mcp")
    if audience == "mcp":
        token = secret(settings, "token")
        if len(token) < 32 or not token.isascii() or any(char.isspace() for char in token):
            raise AgentError("configuration", "Use an ASCII MCP bearer token of at least 32 characters")
    host = settings.get("bind", "127.0.0.1")
    port = settings.get("port", 8765)
    cert, key = settings.get("tls_certificate"), settings.get("tls_key")
    if host not in {"127.0.0.1", "::1"} and not (cert and key):
        raise AgentError("configuration", "A non-loopback MCP listener requires TLS")
    default_hosts = [f"127.0.0.1:{port}", f"[::1]:{port}", f"localhost:{port}"]
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                         allowed_hosts=settings.get("allowed_hosts", default_hosts),
                                         allowed_origins=settings.get("allowed_origins", []))
    app = create_server(service, security, audience=audience).streamable_http_app()
    secured = goal_authenticated(app, service) if audience == "goal" else authenticated(app, token)
    uvicorn.run(secured, host=host, port=port, proxy_headers=False,
                ssl_certfile=cert, ssl_keyfile=key, access_log=False,
                limit_concurrency=20, timeout_keep_alive=10)
