"""Starlette transport for WebUI authentication and registered application capabilities."""

import hashlib
import html
import hmac
import json
import logging
import re
import secrets
import time
from contextlib import asynccontextmanager
from email.message import Message
from functools import partial
from pathlib import Path
from threading import Event
from urllib.request import parse_http_list

import uvicorn
from anyio import create_task_group, from_thread, sleep, to_thread
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import ClientDisconnect
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from ...app.explanations import HOST_ACCESS, PAGE_MESSAGES, failure_explanation
from ...app.configuration import lan_host, parse_authority
from ...app.uploads import stage_upload
from ...app.web_auth import REMEMBER_SECONDS, WebAuth
from ...app.service import confirm_plan_impact
from ...errors import AgentError, PlanImpact, RedirectConfirmation, SettingError
from ...i18n import msg, language, use_language, web_language
from ..http_security import listener


logger = logging.getLogger(__name__)
SESSION = "mediaagent_session"
PRE_CSRF = "mediaagent_pre_csrf"
CSRF_HEADER = "X-CSRF-Token"
PUBLIC = {"/", "/healthz", "/api/auth/state", "/api/auth/login", "/api/auth/setup"}
STATIC = Path(__file__).with_name("static")
BODY_LIMIT = 1024 * 1024
CHAT_POLL_SECONDS = 0.5
KEEPALIVE_SECONDS = 15
STREAM_SECONDS = 600
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
STATUS = {"confirmation_required": 403, "authentication": 401, "invalid_password": 403, "permission_denied": 403, "not_found": 404, "busy": 409, "tmm_busy": 409, "invalid_state": 409,
          "upload_too_large": 413, "rate_limited": 429, "remote_unavailable": 502, "backend_unavailable": 503, "remote_error": 502}


def error(status, code, message, **details):
    return JSONResponse({"error": {"code": code, "message": message, **details}}, status_code=status)


def log_request_failure(request):
    logger.exception("WebUI request failed for %s %s", request.method, request.scope["path"])


def session_csrf(token):
    return hmac.new(token.encode(), b"MediaAgent WebUI CSRF", hashlib.sha256).hexdigest()


def pre_session_csrf(key, nonce):
    signature = hmac.new(key, nonce.encode(), hashlib.sha256).hexdigest()
    return f"{nonce}.{signature}"


def csrf_cookie(request):
    cookie = request.cookies.get(PRE_CSRF, "")
    nonce, _, signature = cookie.partition(".")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", nonce) or not re.fullmatch(r"[0-9a-f]{64}", signature):
        return ""
    expected = pre_session_csrf(request.app.state.csrf_key, nonce)
    return cookie if hmac.compare_digest(cookie, expected) else ""


def html_navigation(request):
    path = request.scope["path"]
    if request.method != "GET" or path == "/healthz" or path.startswith("/api/"):
        return False
    modes = request.headers.getlist("sec-fetch-mode")
    if modes and modes != ["navigate"]:
        return False

    # Without Fetch Metadata, require an explicit preference for HTML.
    accept = request.headers.getlist("accept")
    if not accept:
        return bool(modes)
    weights = {}
    for item in parse_http_list(",".join(accept)):
        media_type = item.partition(";")[0].strip().lower()
        params = Message()
        params["Content-Type"] = item
        q = params.get_param("q", "1")
        weight = float(q) if isinstance(q, str) and re.fullmatch(r"0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?", q) else 0
        weights[media_type] = max(weight, weights.get(media_type, 0))

    wildcard = weights.get("*/*", 0)
    html_weight = weights.get("text/html", weights.get("text/*", wildcard) if modes else 0)
    json_weight = weights.get("application/json", weights.get("application/*", wildcard))
    return html_weight > 0 and html_weight >= json_weight


def refused_host(request, authority):
    if not html_navigation(request):
        return error(403, "host", msg("web_bad_host"))
    title = HOST_ACCESS["invalidTitle"]
    command = ""
    if parse_authority(authority) is not None:
        title = HOST_ACCESS["refusedTitle"].format(host=authority)
        command = (f'<p>{HOST_ACCESS["command"]}</p>'
                   f'<pre><code>docker compose exec web mediaagent web allow-host {html.escape(authority)}</code></pre>')
    return HTMLResponse(
        f'<!doctype html><html lang="{html_language()}"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{html.escape(title)}</title><main><h1>{html.escape(title)}</h1>'
        f'<p>{HOST_ACCESS["reason"]}</p><p>{html.escape(HOST_ACCESS["fix"])}</p>{command}</main></html>',
        status_code=403,
    )


class BrowserSecurity(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        service = request.app.state.service
        path = request.scope["path"]
        hosts = request.headers.getlist("host")
        authority = hosts[0] if len(hosts) == 1 else ""
        request_host = parse_authority(authority)
        local = request_host and lan_host(request_host.host)
        accept = ",".join(request.headers.getlist("accept-language"))
        # If settings fail to reload, report the error in the last working language.
        request.state.preference = service.config.ui_language
        with use_language(web_language(request.state.preference, accept)):
            try:
                if request_host and (not local or request.method != "GET" or path in {"/", "/api/auth/state"}):
                    await to_thread.run_sync(service.reload_setup)
                request.state.preference = service.config.ui_language
                with use_language(web_language(request.state.preference, accept)):
                    response = await self.respond(request, call_next, authority, request_host, local)
                    response.headers["Content-Language"] = html_language()
            except ClientDisconnect:
                return Response(status_code=499)
            except AgentError as exc:
                response = error(STATUS.get(exc.code, 400), exc.code, str(exc), **failure_explanation(exc))
            except Exception:
                log_request_failure(request)
                response = error(500, "internal_error", msg("web_internal_error"))
            response.headers.setdefault("Content-Language", html_language())
        response.headers.update(SECURITY_HEADERS)
        if path == "/" or path.startswith("/api/"):
            response.headers["X-UI-Language"] = request.state.preference
            response.headers["Cache-Control"] = "no-store"
            response.headers["Vary"] = "Accept-Language"
        return response

    async def respond(self, request, call_next, authority, request_host, local_host):
        try:
            if request_host is None:
                return refused_host(request, authority)
            return await self.checked_response(request, call_next, authority, request_host, local_host)
        except PlanImpact as exc:
            return error(409, exc.code, str(exc), **exc.details)
        except RedirectConfirmation as exc:
            return error(403, exc.code, str(exc), redirect=exc.acknowledgement)
        except SettingError as exc:
            return error(STATUS.get(exc.code, 400), exc.code, str(exc), field=exc.location,
                         reason=exc.reason, **failure_explanation(exc))
        except AgentError as exc:
            return error(STATUS.get(exc.code, 400), exc.code, str(exc), **failure_explanation(exc))

    async def checked_response(self, request, call_next, authority, request_host, local_host):
        path = request.scope["path"]
        service = request.app.state.service
        web = service.config.web
        listed = {entry.lower() for entry in web.get("allowed_hosts", [])}
        listed_host = authority.lower() in listed
        if not local_host and not listed_host:
            return refused_host(request, authority)
        tls = request.scope["scheme"] == "https"
        request.state.secure_cookies = tls or web["https_reverse_proxy"]
        token = request.cookies.get(SESSION, "")
        auth = request.app.state.auth
        username = await to_thread.run_sync(auth.identity, token) if token else None
        if path not in PUBLIC and not path.startswith("/static/") and username is None:
            return error(401, "authentication", msg("web_session"))
        request.state.username = username
        if request.method != "GET":
            origins = request.headers.getlist("origin")
            scheme, _, origin_authority = origins[0].partition("://") if len(origins) == 1 else ("", "", "")
            origin = parse_authority(origin_authority)
            origin_scheme = "https" if tls or (web["https_reverse_proxy"] and listed_host) else "http"
            default_port = 443 if origin_scheme == "https" else 80
            if (scheme.lower() != origin_scheme or origin is None or origin.host != request_host.host
                    or (origin.port or default_port) != (request_host.port or default_port)):
                return error(403, "origin", msg("web_bad_origin"))
            supplied = request.headers.getlist(CSRF_HEADER)
            expected = session_csrf(token) if username else csrf_cookie(request)
            if (not expected or len(supplied) != 1 or not supplied[0].isascii() or not expected.isascii()
                    or not hmac.compare_digest(supplied[0], expected)):
                return error(403, "csrf", msg("web_bad_csrf"))

        if path == "/api/uploads" and request.method == "POST":
            return await call_next(request)

        length = request.headers.get("content-length")
        if length is not None:
            try:
                if int(length) > BODY_LIMIT:
                    return error(413, "body_too_large", msg("web_body_limit"))
            except ValueError:
                return error(400, "invalid_arguments", msg("web_bad_length"))
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > BODY_LIMIT:
                return error(413, "body_too_large", msg("web_body_limit"))
            body.extend(chunk)
        request.state.body = body
        acknowledgements = request.headers.getlist("X-Plan-Impact")
        ack = acknowledgements[0] if username and len(acknowledgements) == 1 else None
        with auth.request_session(token), confirm_plan_impact(ack):
            return await call_next(request)


def arguments(request):
    try:
        value = json.loads(request.state.body.decode("utf-8"))
        # Reject unpaired surrogates and non-finite numbers before they reach the application.
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
    except (ValueError, RecursionError) as exc:
        raise AgentError("invalid_arguments", msg("web_json_encoding")) from exc
    if not isinstance(value, dict):
        raise AgentError("invalid_arguments", msg("web_json_object"))
    return value


def auth_fields(request, required, **optional):
    values = {**optional, **arguments(request)}
    if values.keys() != set(required).union(optional):
        raise AgentError("invalid_arguments", msg("web_auth_fields"))
    if any(type(value) is not type(optional.get(key, "")) for key, value in values.items()):
        raise AgentError("invalid_arguments", msg("web_auth_type"))
    return values


def peer(request):
    return request.client.host if request.client else ""


def cookie_options(request):
    return {"secure": request.state.secure_cookies, "httponly": True, "samesite": "strict", "path": "/"}


def signed_in(request, token, remember=False):
    response = JSONResponse({"authenticated": True}, headers={CSRF_HEADER: session_csrf(token)})
    response.set_cookie(SESSION, token, max_age=REMEMBER_SECONDS if remember else None, **cookie_options(request))
    response.delete_cookie(PRE_CSRF, **cookie_options(request))
    return response


def signed_out(request):
    response = JSONResponse({"authenticated": False})
    response.delete_cookie(SESSION, **cookie_options(request))
    return response


def html_language():
    return "en" if language() == "en" else "zh-CN"


async def home(request):
    template = (STATIC / "index.html").read_text(encoding="utf-8")
    preference = request.state.preference
    return HTMLResponse(template.replace('lang="zh-CN"', f'lang="{html_language()}" data-language="{preference}"'))


async def health(request):
    return JSONResponse({"ok": True})


def state(request):
    admin_exists = request.app.state.auth.store.admin_exists()
    username = request.state.username
    result = {"admin_exists": admin_exists, "authenticated": username is not None,
              "setup_code_required": not admin_exists}
    if username is not None:
        result["username"] = username
    until = request.app.state.auth.confirmed_until(request.cookies.get(SESSION))
    result.update(confirmed=until is not None, confirmed_until=until)
    response = JSONResponse(result)
    if username:
        csrf = session_csrf(request.cookies[SESSION])
    else:
        csrf = csrf_cookie(request)
        if not csrf:
            csrf = pre_session_csrf(request.app.state.csrf_key, secrets.token_urlsafe(32))
            response.set_cookie(PRE_CSRF, csrf, **cookie_options(request))
    response.headers[CSRF_HEADER] = csrf
    return response


def setup(request):
    values = auth_fields(request, ("username", "password"), setup_code="")
    token = request.app.state.auth.setup(peer(request), **values)
    return signed_in(request, token)


def login(request):
    values = auth_fields(request, ("username", "password"), remember=False)
    token = request.app.state.auth.login(peer(request), **values)
    return signed_in(request, token, values["remember"])


def confirm(request):
    values = auth_fields(request, ("password",))
    until = request.app.state.auth.confirm(peer(request), request.cookies[SESSION], values["password"])
    return JSONResponse({"confirmed": True, "confirmed_until": until})


def logout(request):
    request.app.state.auth.logout(request.cookies[SESSION])
    return signed_out(request)


def password(request):
    values = auth_fields(request, ("current_password", "new_password"))
    request.app.state.auth.change_password(peer(request), values["current_password"], values["new_password"])
    return signed_out(request)


def upload(request):
    # A sync Starlette endpoint runs in an AnyIO worker. Pull one ASGI chunk at a time
    # on the event loop, only when the staging writer is ready for more data.
    stream = request.stream()
    chunks = iter(lambda: from_thread.run(anext, stream, None), None)
    result = stage_upload(request.app.state.service, request.query_params.get("name"), chunks)
    return JSONResponse(result)


def private_input(request):
    values = auth_fields(request, ("value",))
    result = request.app.state.service.provide_credential(request.path_params["reference"], values["value"])
    return JSONResponse(result)


def credentials(request):
    service = request.app.state.service
    kind, name = request.path_params["kind"], request.path_params["name"]
    values = arguments(request)
    if kind == "model" and "settings" in values:
        if "expected_revision" not in values or values.keys() - {"settings", "key", "expected_revision", "confirm_redirect"}:
            raise AgentError("invalid_arguments", msg("model_fields"))
        result = service.use_chat_backend(name, **values)
    elif kind == "model":
        if set(values) != {"key", "expected_revision"} or not isinstance(values["expected_revision"], str):
            raise AgentError("invalid_arguments", msg("reload_key"))
        result = service.change_credentials(kind, name, {"key": values["key"]}, expected_revision=values["expected_revision"])
    else:
        revision = values.pop("expected_revision", None)
        result = service.change_credentials(kind, name, values, expected_revision=revision)
    return JSONResponse(result)


def services_add(request):
    body = arguments(request)
    if set(body) != {"kind", "name", "settings", "values"} or not isinstance(body["kind"], str):
        raise AgentError("invalid_arguments", msg("service_fields"))
    return JSONResponse(request.app.state.service.add_service(**body))


def settings_page(request):
    body = arguments(request)
    required = {"page", "changes", "expected_revision"}
    if not required <= body.keys() <= required | {"credentials", "confirm_redirect", "plex_review", "mapping_reviews", "tmm_source"}:
        raise AgentError("invalid_arguments", PAGE_MESSAGES["fields"])
    return JSONResponse(request.app.state.service.save_settings_page(**body))


def services_save(request):
    body = arguments(request)
    required = {"kind", "name", "settings", "values", "expected_revision"}
    if not required <= body.keys() <= required | {"confirm_redirect"}:
        raise AgentError("invalid_arguments", msg("service_fields"))
    return JSONResponse(request.app.state.service.save_service_card(**body))


def plex_sections_preview(request):
    fields = auth_fields(request, ("url", "token"))
    return JSONResponse(request.app.state.service.preview_plex_sections(**fields))


def models_preview(request):
    values = arguments(request)
    if values.keys() - {"preset", "provider", "url", "key", "name", "expected_revision", "confirm_redirect"}:
        raise AgentError("invalid_arguments", msg("model_field"))
    return JSONResponse(request.app.state.service.preview_backend_models(**values))


def models_test(request):
    body = arguments(request)
    if "model" not in body or body.keys() - {"model", "preset", "url", "key"}:
        raise AgentError("invalid_arguments", msg("model_fields"))
    return JSONResponse(request.app.state.service.preview_backend_test(**body))


def models_add(request):
    values = arguments(request)
    if "model" not in values or values.keys() - {"model", "preset", "provider", "url", "key", "limits", "expected_revision", "use_for_chat"}:
        raise AgentError("invalid_arguments", msg("model_fields"))
    return JSONResponse(request.app.state.service.add_backend(request.path_params["name"], **values))


async def capabilities(request):
    return JSONResponse(request.app.state.service.registry.schemas("web"))


async def chat_events(request):
    # A reconnect can carry the original query string and a more recent event ID.
    cursor = request.headers.get("last-event-id", request.query_params.get("after", "0"))
    if not re.fullmatch(r"[0-9]+", cursor):
        raise AgentError("invalid_arguments", msg("web_event_number"))
    try:
        after = int(cursor)
    except ValueError as exc:
        raise AgentError("invalid_arguments", msg("web_bad_event")) from exc

    async def poll(after):
        args = {**request.path_params, "after": after}
        return await to_thread.run_sync(request.app.state.service.invoke, "get_chat_turn", args, "web", "web")

    async def stream(snapshot, after):
        started = last_keepalive = time.monotonic()
        while True:
            for event in snapshot["events"]:
                after = event["seq"]
                yield f"id: {after}\nevent: progress\ndata: {json.dumps(event, allow_nan=False)}\n\n"
            if snapshot["status"] in ("done", "failed", "interrupted"):
                end = {key: snapshot[key] for key in ("status", "reply", "error") if key in snapshot}
                yield f"event: end\ndata: {json.dumps(end, allow_nan=False)}\n\n"
                return
            now = time.monotonic()
            if now - started >= STREAM_SECONDS:
                return
            if now - last_keepalive >= KEEPALIVE_SECONDS:
                yield ": keepalive\n\n"
                last_keepalive = now
            await sleep(CHAT_POLL_SECONDS)
            snapshot = await poll(after)

    # Validate and read before committing the response headers. StreamingResponse
    # listens for the ASGI disconnect and cancels the producer through BrowserSecurity.
    first = await poll(after)
    return StreamingResponse(stream(first, after), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


async def invoke(request):
    name = request.path_params["name"]
    payload = arguments(request)
    try:
        result = await to_thread.run_sync(request.app.state.service.invoke, name, payload, "web", "web")
        return JSONResponse(result)
    except (TypeError, ValueError, KeyError):
        return error(400, "invalid_data", msg("web_invalid_data"))
    except OSError:
        log_request_failure(request)
        return error(500, "io_error", msg("web_io_error"))


async def http_error(request, exc):
    return error(exc.status_code, "not_found" if exc.status_code == 404 else "method_not_allowed", exc.detail)


def web_listener(settings):
    return listener(settings, 8080, "WebUI", allow_insecure_http=settings["allow_insecure_http"])


def create_app(service, *, setup_code_callback=None):
    web_listener(service.config.web)
    auth = WebAuth(service, setup_code_callback=setup_code_callback)

    async def monitor(stop):
        startup = True
        while not stop.is_set():
            await to_thread.run_sync(partial(service.check_health_due, stop=stop, startup=startup))
            startup = False
            await sleep(5)

    @asynccontextmanager
    async def lifespan(app):
        await to_thread.run_sync(auth.startup)
        try:
            async with create_task_group() as group:
                stop = Event()
                group.start_soon(monitor, stop)
                try:
                    yield
                finally:
                    stop.set()
                    group.cancel_scope.cancel()
        finally:
            await to_thread.run_sync(service.chat_workers.shutdown)

    routes = [Route("/", home), Mount("/static", app=StaticFiles(directory=STATIC)),
              Route("/healthz", health), Route("/api/auth/state", state),
              Route("/api/auth/setup", setup, methods=["POST"]), Route("/api/auth/login", login, methods=["POST"]),
              Route("/api/auth/confirm", confirm, methods=["POST"]),
              Route("/api/auth/logout", logout, methods=["POST"]), Route("/api/auth/password", password, methods=["POST"]),
              Route("/api/uploads", upload, methods=["POST"]),
              Route("/api/chat/{session}/{turn}/events", chat_events),
              Route("/api/services/plex/sections", plex_sections_preview, methods=["POST"]),
              Route("/api/settings/page", settings_page, methods=["POST"]),
              Route("/api/services/save", services_save, methods=["POST"]),
              Route("/api/services/add", services_add, methods=["POST"]),
              Route("/api/models/test", models_test, methods=["POST"]),
              Route("/api/models/list", models_preview, methods=["POST"]),
              Route("/api/models/add/{name}", models_add, methods=["POST"]),
              Route("/api/credentials/{kind}/{name}", credentials, methods=["POST"]),
              Route("/api/private/{reference}", private_input, methods=["POST"]),
              Route("/api/capabilities", capabilities), Route("/api/capabilities/{name}", invoke, methods=["POST"])]
    app = Starlette(routes=routes, lifespan=lifespan, exception_handlers={HTTPException: http_error},
                    middleware=[Middleware(BrowserSecurity)])
    app.state.csrf_key = secrets.token_bytes(32)
    app.state.service = service
    app.state.auth = auth
    return app


def run(service):
    bound = web_listener(service.config.web)
    uvicorn.run(create_app(service), host=bound.host, port=bound.port, ssl_certfile=bound.certificate,
                ssl_keyfile=bound.key, proxy_headers=False, access_log=False)
