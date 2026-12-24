"""MCP server: registry capabilities as tools over stdio, bearer-authenticated HTTP and the goal transport."""

from functools import partial, wraps

from ..i18n import msg
from ..errors import AgentError
from ..app.secrets import secret
from ..app.service import REGISTRY
from ..app.goals import GOAL_CONTEXT, token_digest
from .http_security import authenticated, listener, require_bearer_token, unauthorized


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
            return await unauthorized(send)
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
        raise AgentError("missing_dependency", msg("app_mcp")) from exc

    interface = "goal" if audience == "goal" else "mcp"

    def wrap(function, visibility):
        @wraps(function)
        async def run(**arguments):
            try:
                return await to_thread.run_sync(partial(service.invoke, function.__name__, arguments, visibility,
                                                        interface))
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
        raise AgentError("missing_dependency", msg("app_mcp")) from exc

    audience = "goal" if transport == "goal-http" else "mcp"
    settings = service.settings("goal_mcp" if audience == "goal" else "mcp")
    if audience == "mcp":
        token = require_bearer_token(secret(settings, "token"), "MCP")
    bound = listener(settings, 8765, "MCP")
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                         allowed_hosts=bound.allowed_hosts,
                                         allowed_origins=bound.allowed_origins)
    app = create_server(service, security, audience=audience).streamable_http_app()
    secured = goal_authenticated(app, service) if audience == "goal" else authenticated(app, token)
    uvicorn.run(secured, host=bound.host, port=bound.port, proxy_headers=False,
                ssl_certfile=bound.certificate, ssl_keyfile=bound.key, access_log=False,
                limit_concurrency=20, timeout_keep_alive=10)
