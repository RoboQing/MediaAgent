import argparse
import hmac
import json
import os
import sched
import shlex
import sys
import tomllib
import warnings
from datetime import datetime, timezone
from functools import partial
from getpass import GetPassWarning, getpass
from pathlib import Path
from xml.etree.ElementTree import ParseError

from ..domain import VIDEO, JobStatus, TaskPolicy
from ..errors import AgentError, PlanImpact, settings_catalog
from ..app.explanations import HEALTH_MESSAGES, HOST_ACCESS, PROBLEMS, TASK_MESSAGES, explain, field_location, file_title, status_text
from ..app.configuration import REVIEW, parse_authority
from ..app.secrets import private_reference
from ..app.service import REGISTRY, Service, confirm_plan_impact
from ..app.worker import schedule_rounds


def is_terminal(stream):
    return stream is not None and stream.isatty()


def reviewed_write(args, write, *values, **kwargs):
    """Retry only the pending mutation, retaining its private inputs in memory."""
    token = args.confirm_plan_impact
    messages = settings_catalog()["planImpact"]
    while True:
        try:
            with confirm_plan_impact(token):
                return write(*values, **kwargs)
        except PlanImpact as exc:
            if args.json or not is_terminal(sys.stdin) or not is_terminal(sys.stderr):
                raise
            print(exc, messages["jobs"], messages["prompt"], sep="\n", file=sys.stderr, flush=True)
            if sys.stdin.readline().strip().lower() not in {"y", "yes", "是"}:
                raise AgentError(exc.code, messages["cancelled"]) from None
            token = exc.details["token"]


def private_input(service, reference, proposal=None):
    """Resolve eligibility before prompting. Only standalone replacement may target live credentials."""
    prompt = "Private value: "
    if proposal is not None:
        draft = service.invoke("get_setup_proposal", {"proposal_id": proposal}, interface="cli")
        field = reference
        if field not in draft["private_fields"]:
            raise AgentError("invalid_state", "请核对提案状态和待填写的凭据。")
        reference = next(item["reference"] for item in draft["credentials"] if item["field"] == field)
        caption = settings_catalog()["fieldLabels"][field + "_file"]
        prompt = terminal_text(f"{draft['key']} · {draft['address']} · {caption}：").replace("\n", r"\n")
    private_reference(reference)
    if not is_terminal(sys.stdin):
        raise AgentError("invalid_arguments", "请使用支持隐藏输入的交互终端。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            value = getpass(prompt)
    except (GetPassWarning, EOFError, OSError):
        raise AgentError("invalid_arguments", "无法安全地隐藏输入，已取消录入。") from None
    write = service.provide_credential if proposal is not None else service.replace_private_credential
    write(reference, value)


def set_credentials(service, args):
    if sys.stdin is None:
        raise AgentError("invalid_arguments", "请通过终端或标准输入提供凭据。")
    fields = service.credential_fields(args.kind, args.field)
    values = {}
    for field in fields:
        if is_terminal(sys.stdin):
            values[field] = getpass(f"{field}: ")
        else:
            values[field] = sys.stdin.readline(8194).rstrip("\r\n")
    return reviewed_write(args, service.change_credentials, args.kind, args.name, values)


def private_model_command(service, args):
    options = {"preset": args.preset, "url": args.url}
    if args.models_command == "list" and not service.preview_requires_key(**options):
        return service.preview_backend_models(**options)
    if not is_terminal(sys.stdin):
        raise AgentError("invalid_arguments", "请在交互终端中输入模型密钥。")
    key = getpass("模型密钥（本地无密钥服务可留空）: ")
    options["key"] = key
    if args.models_command == "list":
        return service.preview_backend_models(**options)
    if args.models_command == "test":
        return service.preview_backend_test(args.model, **options)
    limits = {k: v for k, v in vars(args).items() if k in MODEL_LIMITS and v is not None}
    return reviewed_write(args, service.add_backend, args.name, model=args.model, limits=limits, **options)


MODEL_LIMITS = {"request_timeout": float, "deadline": float, "context_chars": int, "max_tokens": int,
                "max_tool_calls": int, "max_turns": int}


def web_hosts(service, args):
    key = "web.allowed_hosts"
    snapshot = invoke(service, args, "settings_show", {"key": key})
    hosts = snapshot["settings"][key]["value"]
    if args.action == "hosts":
        return {"allowed_hosts": hosts}
    if parse_authority(args.host) is None:
        raise AgentError("invalid_arguments", HOST_ACCESS["invalid"])
    host = args.host.lower()
    if args.action == "disallow-host":
        updated = [entry for entry in hosts if entry.lower() != host]
    else:
        updated = hosts if any(entry.lower() == host for entry in hosts) else [*hosts, host]
    notices = []
    if updated != hosts:
        result = invoke(service, args, "settings_update",
                        {"key": key, "value": updated, "expected_revision": snapshot["revision"]})
        notices = result["notices"]
    return {"allowed_hosts": updated, "notices": notices}


def web_reset_password(service):
    from ..app.web_auth import reset_password

    if not is_terminal(sys.stdin):
        raise AgentError("invalid_arguments", "Password reset requires an interactive terminal")
    first = getpass("New admin password: ")
    second = getpass("Confirm new admin password: ")
    if not hmac.compare_digest(first.encode(), second.encode()):
        raise AgentError("invalid_arguments", "Passwords do not match")
    reset_password(service, first)


def load_json(filename, default=None):
    if filename is None:
        return default
    if filename == "-":
        return json.load(sys.stdin)
    return json.loads(Path(filename).read_text(encoding="utf-8-sig"))


# Subcommands that are not capabilities. Everything else goes through Service.invoke, so the CLI gets the
# same registry validation, setup reload and audit trail as MCP and the WebUI. serve and goals serve only
# own their loop; each round is a capability call.
LOCAL_COMMANDS = frozenset({"private-input", "upload", "attach-subtitle", "collect-mounts", "path-sample", "mcp", "web reset-password",
                            "web hosts", "web allow-host", "web disallow-host", "serve",
                            "goals serve", "credentials set", "services add", "models list", "models add"})
SIMPLE = {"sync": "sync", "storage": "storage_status", "tick": "tick"}
PLAN_COMMANDS = {"apply": "apply_plan", "validate": "validate_plan", "show": "get_plan", "rollback": "rollback",
                 "preview-subtitles": "preview_subtitle_plan", "scrape": "scrape_media", "refresh": "refresh_library", "verify": "verify_library"}


def command_path(args):
    if args.command == "storage" and args.storage_command:
        return "storage " + args.storage_command
    nested = {"library": "library_command", "goals": "goal_command", "jobs": "job_command", "config": "config_command",
              "services": "services_command", "credentials": "credentials_command", "sessions": "session_command", "models": "models_command"}.get(args.command)
    return f"{args.command} {getattr(args, nested)}" if nested else args.command


def capability_call(args):
    """Translate a parsed subcommand into a capability name and its arguments."""
    command = command_path(args)
    if command == "overview":
        return "work_summary", {}
    if command == "health":
        return "health_report", {"refresh": True}
    if command == "library list":
        return "list_libraries", {}
    if args.command == "library":
        return "change_library", {"action": args.library_command, "name": args.name,
                                  **{k: getattr(args, k) for k in ("kind", "value", "folder") if hasattr(args, k)}}
    if command == "storage browse":
        return "browse_storage", {"path": args.path} if args.path is not None else {}
    if command == "services detect":
        return "detect_services", {}
    if command == "services adopt-download-folder":
        return "adopt_download_folder", {"path": args.path, "instance": args.instance, "remote": args.remote}
    if command == "services detect-paths":
        if args.sections or args.select or args.revision is not None:
            listing = args.sections and not args.select and args.revision is None
            selecting = not args.sections and args.select and args.revision
            if (args.target != "plex" or args.apply or args.folders or args.replace_suspect or args.accept_suggestion
                    or not (listing or selecting)):
                raise AgentError("invalid_arguments", TASK_MESSAGES["plexSectionUsage"])
            if listing:
                return "list_plex_sections", {}
            name, section = args.select
            revision, _, endpoint = args.revision.partition(".")
            return "save_plex_libraries", {"sections": {name: section}, "expected_revision": revision, "endpoint": endpoint}
        if args.accept_suggestion and (not args.apply or args.target != "plex"):
            raise AgentError("invalid_arguments", "--accept-suggestion 需要与 plex --apply 一起使用。")
        if args.folders and (args.apply or args.target == "plex"):
            raise AgentError("invalid_arguments", "--folders 仅用于查看下载文件夹。")
        if args.target == "plex":
            if args.replace_suspect:
                raise AgentError("invalid_arguments", "--replace-suspect 仅适用于下载器映射。")
            return "detect_plex_paths", {}
        kind, _, name = args.target.partition(".")
        if kind != "qbittorrent" or not name:
            raise AgentError("invalid_arguments", "请指定 plex 或 qbittorrent.<实例名>。")
        if args.replace_suspect and not args.apply:
            raise AgentError("invalid_arguments", "--replace-suspect 需要与 --apply 一起使用。")
        return "detect_qbit_mappings", {"instance": name, **({"setup": True} if args.folders else {})}
    if command == "models presets":
        return "model_presets", {}
    if command in {"models test", "models list"}:
        return ("test_backend" if command == "models test" else "list_backend_models"), {"name": args.name}
    if command == "services confirm-tmm-path":
        return "confirm_tmm_path", {"movie": args.movie, "tv": args.tv, "clear": args.clear}
    if command == "services test-scrape":
        return "test_tmm_scrape", {"item": args.item} if args.item is not None else {}
    if command == "usage":
        return "usage_summary", {"group_by": args.by, **{k: v for k, v in (("since", args.since), ("until", args.until))
                                                         if v is not None}}
    if command == "sessions list":
        return "list_chat_sessions", {"limit": args.limit, "offset": args.offset, "query": args.query}
    if command == "sessions show":
        return "get_chat_session", {"session": args.session, "limit": args.limit,
                                    **({"before": args.before} if args.before else {})}
    if command == "sessions rename":
        return "rename_chat_session", {"session": args.session, "title": args.title}
    if command == "sessions delete":
        return "delete_chat_session", {"session": args.session}
    if command == "config show":
        return "settings_show", {"key": args.key} if args.key is not None else {}
    redirect = {}
    if getattr(args, "confirm_redirect", None):
        target = {"entry_id": args.entry_id} if args.config_command == "revert" else {"key": args.key}
        redirect = {"confirm_redirect": {**target, "action": args.config_command, "endpoints": sorted(set(args.confirm_redirect))}}
    if command == "config set":
        try:
            parsed = tomllib.loads("value = " + args.value)
        except tomllib.TOMLDecodeError:
            if not args.value or any(c.isspace() or c in "[]{}=\"'" for c in args.value):
                raise AgentError("invalid_arguments", "Expected a TOML literal or a bare word") from None
            parsed = {"value": args.value}
        if set(parsed) != {"value"}:
            raise AgentError("invalid_arguments", "Expected one TOML literal")
        return "settings_update", {"key": args.key, "value": parsed["value"],
                                   **redirect}
    if command == "config unset":
        return "settings_update", {"key": args.key, "unset": True, **redirect}
    if command == "config check":
        return "settings_check", {}
    if command == "audit":
        return "list_audit", {"limit": args.limit}
    if command == "config history":
        return "settings_history", {"limit": args.limit, "offset": args.offset}
    if command == "config revert":
        return "settings_revert", {"entry_id": args.entry_id, **redirect}
    if command in SIMPLE:
        return SIMPLE[command], {}
    if command in PLAN_COMMANDS:
        payload = {"plan_id": args.plan_id}
        if command == "validate":
            payload["full_scan"] = args.full_scan
        return PLAN_COMMANDS[command], payload
    if command == "download-files":
        download = {"instance": args.instance, "torrent_hash": args.torrent_hash}
        if (args.organize is None) != (args.review_version is None):
            raise AgentError("invalid_arguments", settings_catalog()["downloadFiles"]["paired"])
        if args.organize is not None:
            return "organize_download_file", {**download, "index": args.organize, "review_version": args.review_version}
        return "inspect_download_files", {**download, "limit": args.limit, "offset": args.offset}
    if command == "list-uploads":
        return "list_uploads", {"limit": args.limit, "offset": args.offset}
    if command == "discard-upload":
        return "discard_upload", {"path": args.path, "identity": args.identity}
    if command == "notify":
        return "notify_download", {"instance": args.instance, "torrent_hash": args.torrent_hash}
    if command == "scan":
        return "scan", {"source": args.source, "enqueue": args.enqueue}
    if command == "goal":
        if args.harness is not None:
            return "create_harness_goal", {"objective": args.goal, "backend": args.harness or None,
                                           "files": load_json(args.files), "approval": args.approval,
                                           "execution": args.execution or "dry_run"}
        # The service treats any empty file list as none; keep accepting an empty JSON value here.
        return "submit_goal", {"goal": args.goal, "files": load_json(args.files, []) or [],
                               "approval": args.approval, "execution": args.execution}
    if command == "goals status":
        return "get_harness_goal", {"goal_id": args.goal_id}
    if command == "goals dispatch":
        return "dispatch_harness_goal", {"goal_id": args.goal_id}
    if command == "goals approve":
        return "approve_goal_proposal", {"goal_id": args.goal_id, "proposal_id": args.proposal_id}
    if command == "chat":
        request = {"message": args.message, "session": args.session, "turn": args.turn,
                   "files": load_json(args.files, []) or [], "execution": args.execution}
        if args.topic or args.field is not None or args.propose:
            request.update(topic=args.topic, field=args.field, propose=args.propose)
        return "chat", request
    if command in {"plan", "recognize"}:
        return "create_plan", {"files": load_json(args.files), "mappings": load_json(args.mappings)}
    if command == "migrate":
        return "migrate_links", {"limit": args.limit, "to": args.to, "targets": args.target}
    if command == "check":
        return "check_links", {"limit": args.limit, "offset": args.offset}
    if command == "jobs replan":
        return "replan_job", {"job_id": args.job_id, "expected_plan_id": args.plan, "current_settings": True,
                              **({"formal": True} if args.formal else {}),
                              **({"restore_index": args.restore_index} if args.restore_index is not None else {})}
    if command == "jobs skip-scrape":
        return "skip_scrape", {"job_id": args.job_id}
    if command == "jobs resume":
        mappings = load_json(args.mappings)
        if args.preview:
            if args.approve or not args.plan or not isinstance(mappings, list) or len(mappings) != 1:
                raise AgentError("invalid_arguments", TASK_MESSAGES["previewUsage"])
            return "preview_recognition", {"job_id": args.job_id, "expected_plan_id": args.plan, "mapping": mappings[0]}
        return "resume_task", {"job_id": args.job_id, "mappings": mappings, "approve": args.approve,
                               **({"expected_plan_id": args.plan} if args.plan is not None else {})}
    if command == "jobs approve":
        if args.plan and len(args.plan) != len(args.job_ids):
            raise AgentError("invalid_arguments", "Repeat --plan once per job, in job order")
        plans = dict(zip(args.job_ids, args.plan or ()))
        if args.plan and any(plans[job] != plan for job, plan in zip(args.job_ids, args.plan)):
            raise AgentError("invalid_arguments", "A job cannot have two different reviewed plan IDs")
        return "approve_jobs", {"job_ids": args.job_ids, **({"expected_plan_ids": plans} if args.plan else {})}
    if command == "jobs confirm":
        return "confirm_recognition", {"job_id": args.job_id, **({"expected_plan_id": args.plan} if args.plan else {}),
                                       **({"indices": args.index} if args.index else {})}
    if command == "jobs cancel":
        return "cancel_task", {"job_id": args.job_id}
    if command == "jobs show":
        return "get_job_status", {"job_id": args.job_id, "review": True}
    if command == "jobs status":
        return "get_job_status", {"job_id": args.job_id}
    if command == "jobs list":
        return "list_jobs", {"limit": args.limit, "offset": args.offset, **({"status": args.status} if args.status else {})}
    if command == "jobs pending":
        return "list_pending_approvals", {"limit": args.limit, "offset": args.offset}
    if command == "call":
        payload = json.loads(args.args)
        if not isinstance(payload, dict):
            raise AgentError("invalid_arguments", "Capability arguments must be a JSON object")
        return args.capability, payload
    raise AgentError("invalid_arguments", f"Unknown command: {command}")


# Named subcommands retain the service's v0.1.0 validation errors for these arguments.
DEFERRED_ARGUMENTS = frozenset({"files", "mappings", "targets"})


def invoke(service, args, name, payload):
    deferred = DEFERRED_ARGUMENTS & payload.keys() if args.command != "call" else frozenset()
    call = partial(service.invoke, name, payload, interface="cli", deferred=deferred)
    return reviewed_write(args, call) if REGISTRY.get(name).confirmation == "by_setting_tier" else call()


def serve(service, interval, once):
    if once:
        return service.invoke("run_worker_once", {}, interface="cli")

    def report(result):
        errors = result["errors"] + result.get("sync", {}).get("errors", [])
        if errors:
            print(json.dumps({"errors": errors}), file=sys.stderr, flush=True)

    timer = sched.scheduler()
    schedule_rounds(timer, service, interval, report=report)
    timer.run()


def serve_goals(service, interval):
    if not 0 < interval <= 86400:
        raise AgentError("invalid_arguments", "Goal worker interval must be in (0, 86400] seconds")
    timer = sched.scheduler()
    schedule_rounds(timer, service, interval, goals=True)
    timer.run()


def reviewed_plan(value):
    if not value.strip():
        raise argparse.ArgumentTypeError("--plan requires a non-empty reviewed plan ID")
    return value


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        error = {"code": "invalid_arguments", "message": message, "usage": self.format_usage().strip()}
        self.exit(2, json.dumps({"error": error}, ensure_ascii=False, separators=(",", ":")) + "\n")


def build_parser(parser_type=argparse.ArgumentParser):
    parser = parser_type(prog="mediaagent")
    parser.add_argument("--confirm-plan-impact", metavar="TOKEN", help="确认本次保存将使已核对的待批准计划失效")
    parser.add_argument("--config", default=os.environ.get("MEDIAAGENT_CONFIG", "config.toml"))
    commands = parser.add_subparsers(dest="command", required=True)
    for key in ("sync", "tick", "health", "overview"):
        commands.add_parser(key)
    libraries = commands.add_parser("library").add_subparsers(dest="library_command", required=True)
    libraries.add_parser("list")
    for action in ("add", "rename", "set-folder", "remove", "set-default"):
        command = libraries.add_parser(action)
        command.add_argument("name")
        if action == "add":
            command.add_argument("kind", choices=["movie", "tv"])
            command.add_argument("folder", nargs="?", default="")
        if action in {"rename", "set-folder"}:
            command.add_argument("value")
    storage = commands.add_parser("storage").add_subparsers(dest="storage_command")
    storage.add_parser("browse").add_argument("path", nargs="?")
    commands.add_parser("mcp").add_argument("--transport", choices=["stdio", "http", "goal-http"], default="stdio")
    web = commands.add_parser("web").add_subparsers(dest="action")
    web.add_parser("reset-password")
    web.add_parser("hosts")
    for action in ("allow-host", "disallow-host"):
        web.add_parser(action).add_argument("host", metavar="HOST[:PORT]")
    sessions = commands.add_parser("sessions").add_subparsers(dest="session_command", required=True)
    listing = sessions.add_parser("list")
    listing.add_argument("--query", default="")
    listing.add_argument("--limit", type=int, default=50)
    listing.add_argument("--offset", type=int, default=0)
    show = sessions.add_parser("show")
    show.add_argument("session")
    show.add_argument("--limit", type=int, default=20)
    show.add_argument("--before")
    rename = sessions.add_parser("rename")
    rename.add_argument("session")
    rename.add_argument("title")
    sessions.add_parser("delete").add_argument("session")
    chat = commands.add_parser("chat")
    chat.add_argument("message")
    chat.add_argument("--session")
    chat.add_argument("--turn")
    chat.add_argument("--topic", choices=["guide", *settings_catalog()["settingsPages"]])
    chat.add_argument("--field")
    chat.add_argument("--propose", action="store_true")
    chat.add_argument("--files")
    chat.add_argument("--execution", choices=["dry_run", "apply"], default="dry_run")
    models = commands.add_parser("models").add_subparsers(dest="models_command", required=True)
    models.add_parser("presets")
    for action in ("list", "test"):
        preview = models.add_parser(action)
        target = preview.add_mutually_exclusive_group(required=True)
        target.add_argument("name", nargs="?")
        target.add_argument("--preset")
        preview.add_argument("--url")
        if action == "test":
            preview.add_argument("--model")
    add = models.add_parser("add")
    add.add_argument("name")
    add.add_argument("--preset", required=True)
    add.add_argument("--url")
    add.add_argument("--model", required=True)
    for limit, kind in MODEL_LIMITS.items():
        add.add_argument("--" + limit.replace("_", "-"), type=kind)
    usage = commands.add_parser("usage")
    usage.add_argument("--since")
    usage.add_argument("--until")
    usage.add_argument("--by", choices=["day", "model", "purpose"], default="day")
    services = commands.add_parser("services").add_subparsers(dest="services_command", required=True)
    services.add_parser("test-scrape").add_argument("--item", help="已整理视频在媒体库中的相对路径")
    tmm_path = services.add_parser("confirm-tmm-path")
    tmm_path.add_argument("--movie")
    tmm_path.add_argument("--tv")
    tmm_path.add_argument("--clear", action="store_true")
    services.add_parser("detect")
    adopt = services.add_parser("adopt-download-folder")
    adopt.add_argument("path", help="MediaAgent 中的待整理文件夹")
    adopt.add_argument("--instance", help="已连接的 qBittorrent 名称")
    adopt.add_argument("--remote", help="qBittorrent 中的保存位置，与 --instance 一起使用")
    detect = services.add_parser("detect-paths")
    detect.add_argument("--sections", action="store_true", help=TASK_MESSAGES["plexListHelp"])
    detect.add_argument("--select", nargs=2, metavar=("LIBRARY", "ID"), help=TASK_MESSAGES["plexSelectHelp"])
    detect.add_argument("--revision", help=TASK_MESSAGES["plexRevisionHelp"])
    detect.add_argument("--folders", action="store_true", help="同时在可选挂载目录中查找下载文件夹")
    detect.add_argument("target")
    detect.add_argument("--apply", action="store_true", help="保存已核对的 Plex 路径或可信且无冲突的下载器映射")
    detect.add_argument("--accept-suggestion", action="store_true", help="接受按文件夹名称推测的 Plex 建议路径")
    detect.add_argument("--replace-suspect", action="store_true", help="允许替换可疑映射，或用更长的前缀改变已有文件的解析路径")
    create = services.add_parser("add")
    create.add_argument("kind", choices=["qbittorrent", "tmm", "plex", "tmdb", "resource_source"])
    create.add_argument("name")
    create.add_argument("--url", required=True)
    create.add_argument("--settings", type=json.loads, default={}, metavar="JSON", help="Additional public settings")
    credentials = commands.add_parser("credentials").add_subparsers(dest="credentials_command", required=True)
    change = credentials.add_parser("set")
    change.add_argument("kind")
    change.add_argument("name")
    change.add_argument("--field", action="append")
    private = commands.add_parser("private-input")
    private.add_argument("--proposal", metavar="PROPOSAL_ID")
    private.add_argument("reference", metavar="FIELD_OR_REFERENCE")
    for name, help_text in (("upload", "Stage a file for inspection"),
                            ("attach-subtitle", "Deprecated: use mediaagent upload")):
        upload = commands.add_parser(name, help=help_text, description=help_text)
        upload.add_argument("filename")
        upload.add_argument("--stdin", action="store_true")
    mounts = commands.add_parser("collect-mounts")
    mounts.add_argument("storage")
    mounts.add_argument("containers", nargs="+")
    mounts.add_argument("--docker", default="docker")
    commands.add_parser("path-sample").add_argument("path")
    notification = commands.add_parser("notify")
    notification.add_argument("instance")
    notification.add_argument("torrent_hash")
    server = commands.add_parser("serve")
    server.add_argument("--interval", type=float, default=30)
    server.add_argument("--once", action="store_true")
    scan = commands.add_parser("scan")
    scan.add_argument("--source")
    scan.add_argument("--enqueue", action="store_true")
    goal = commands.add_parser("goal")
    goal.add_argument("goal")
    goal.add_argument("--files")
    goal.add_argument("--harness", nargs="?", const="", metavar="BACKEND")
    goal.add_argument("--approval", choices=["manual", "auto"])
    goal.add_argument("--execution", choices=["apply", "dry_run"])
    goals = commands.add_parser("goals").add_subparsers(dest="goal_command", required=True)
    goals.add_parser("status").add_argument("goal_id")
    goals.add_parser("dispatch").add_argument("goal_id", nargs="?")
    approval = goals.add_parser("approve")
    approval.add_argument("goal_id")
    approval.add_argument("proposal_id")
    goals.add_parser("serve").add_argument("--interval", type=float, default=10)
    for key in ("plan", "recognize"):
        command = commands.add_parser(key)
        command.add_argument("files")
        command.add_argument("--mappings")
    for key in ("apply", "validate", "show", "preview-subtitles", "rollback", "scrape", "refresh", "verify"):
        command = commands.add_parser(key)
        command.add_argument("plan_id")
        if key == "rollback":
            confirm = command.add_mutually_exclusive_group()
            confirm.add_argument("--digest", help="Confirm a previously previewed rollback digest")
            confirm.add_argument("--yes", action="store_true", help="Confirm the current rollback preview")
        if key == "validate":
            command.add_argument("--full-scan", action="store_true")
    download_files = commands.add_parser("download-files")
    download_files.add_argument("instance")
    download_files.add_argument("torrent_hash")
    download_files.add_argument("--limit", type=int, default=50)
    download_files.add_argument("--offset", type=int, default=0)
    download_files.add_argument("--organize", type=int, metavar="INDEX")
    download_files.add_argument("--review-version", metavar="VERSION")
    uploads = commands.add_parser("list-uploads")
    uploads.add_argument("--limit", type=int, default=50)
    uploads.add_argument("--offset", type=int, default=0)
    discard = commands.add_parser("discard-upload")
    discard.add_argument("path")
    discard.add_argument("identity")
    migration = commands.add_parser("migrate")
    migration.add_argument("--to", choices=["symlink", "hardlink"], default="symlink")
    migration.add_argument("--target", action="append")
    migration.add_argument("--limit", type=int, default=100)
    check = commands.add_parser("check")
    check.add_argument("--limit", type=int, default=100)
    check.add_argument("--offset", type=int, default=0)
    jobs = commands.add_parser("jobs").add_subparsers(dest="job_command", required=True)
    for key in ("list", "pending"):
        listing = jobs.add_parser(key)
        listing.add_argument("--limit", type=int, default=100)
        listing.add_argument("--offset", type=int, default=0)
        if key == "list":
            listing.add_argument("--status", choices=list(JobStatus))
    batch = jobs.add_parser("approve")
    batch.add_argument("--plan", type=reviewed_plan, action="append", help="Reviewed plan ID, once per job in order")
    batch.add_argument("job_ids", nargs="+")
    for key in ("status", "show", "cancel", "resume", "replan", "confirm", "skip-scrape"):
        job = jobs.add_parser(key)
        job.add_argument("job_id")
        if key == "confirm":
            job.add_argument("--plan", type=reviewed_plan, help="Reviewed version (review_version from jobs show)")
            job.add_argument("--index", type=int, action="append", help="Confirm only this file index; repeat for more")
        if key == "replan":
            action = job.add_mutually_exclusive_group()
            action.add_argument("--restore-index", type=int)
            action.add_argument("--formal", action="store_true", help="Prepare this preview for explicit approval")
            job.add_argument("--plan", type=reviewed_plan)
        if key == "resume":
            job.add_argument("--mappings")
            job.add_argument("--plan", type=reviewed_plan, help="Reviewed plan ID")
            job.add_argument("--approve", action="store_true")
            job.add_argument("--preview", action="store_true", help=TASK_MESSAGES["previewUsage"])
    settings = commands.add_parser("config").add_subparsers(dest="config_command", required=True)
    settings.add_parser("show").add_argument("key", nargs="?")
    update = settings.add_parser("set")
    update.add_argument("key")
    update.add_argument("value")
    unset = settings.add_parser("unset")
    unset.add_argument("key")
    settings.add_parser("check")
    history = settings.add_parser("history")
    history.add_argument("--limit", type=int, default=100)
    history.add_argument("--offset", type=int, default=0)
    revert = settings.add_parser("revert")
    revert.add_argument("entry_id")
    for edit in (update, unset, revert):
        edit.add_argument("--confirm-redirect", metavar="ENDPOINT", action="append", help="允许将现有凭据发送到此生效端点；多个端点请分别指定")
    commands.add_parser("audit").add_argument("--limit", type=int, default=100)
    generic = commands.add_parser("call")
    generic.add_argument("capability", choices=REGISTRY.names())
    generic.add_argument("--args", default="{}")
    parser.add_argument("--json", action="store_true", help="Print the capability result as JSON")
    return parser


def terminal_text(text):
    """Preserve message lines while displaying terminal control characters as text."""
    return "".join(c if c == "\n" or c.isprintable() else ascii(c)[1:-1] for c in text)


def format_health(report):
    def stamp(key, value):
        at = (datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds")
              if value is not None else HEALTH_MESSAGES["never"])
        return f"{HEALTH_MESSAGES[key]} {at}"

    lines = [report["summary"], stamp("checked", report["last_checked"])]
    if not report["complete"]:
        lines.append(stamp("lastSuccess", report["last_success"]))
    for row in report["findings"]:
        location = row["settings"]
        lines.extend(["", f'{row["title"]} · {row["subject_text"]}  [{row["code"]}]',
                      row["what"], row["impact"], row["fix"],
                      f'{location["breadcrumb"]}  ({location["field"]})',
                      stamp("checked", row["last_checked"])])
        if not row["complete"]:
            lines.extend([HEALTH_MESSAGES["incomplete"], stamp("confirmed", row["last_seen"]),
                          stamp("lastSuccess", row["last_success"])])
        if row["cli_note"]:
            lines.append(row["cli_note"])
        lines.extend("  " + command for command in row["commands"])
    if report["status"] != "clean":
        lines.extend(["", HEALTH_MESSAGES["recheck"] + "  " + report["recheck"]])
    return "\n".join(terminal_text(line.replace("\n", r"\n")) for line in lines)


def format_sessions(action, result):
    if action == "list":
        return "\n".join(f"{r['id']}  {r['turn_count']:>3}  {r['title']}" for r in result) or "No sessions"
    if action == "show":
        lines = [result["id"]]
        for turn in result["turns"]:
            lines.extend([f"> {turn['request']['message']}", turn["reply"] or turn["error"] or turn["status"]])
        if active := result["active"]:
            lines.append(f"> {active['request']['message']} (running)")
        if result["next_before"]:
            lines.append("Older turns: --before " + result["next_before"])
        return "\n".join(terminal_text(line) for line in lines)
    if action == "rename":
        return f"{result['id']}  {result['title']}"
    return "Deleted " + result["id"]


def format_explanation(explanation, job_id, args=None):
    lines = ["发生了什么：" + explanation["what"]]
    if explanation.get("detail"):
        lines.append("  " + explanation["detail"])
    if explanation["causes"]:
        lines.append("可能的原因：")
        lines.extend("  - " + cause for cause in explanation["causes"])
    fix = explanation["fix"]
    if explanation["code"] == "no_recognition_model":
        fix = f"在 设置 → AI 助手 添加识别用的模型，然后运行 {review_command(args, 'jobs', 'resume', job_id)} 重新识别。"
    lines.append(TASK_MESSAGES["howToFix"] + "：" + fix)
    if settings := explanation.get("settings"):
        field = settings.get("field")
        if breadcrumb := settings.get("breadcrumb"):
            lines.append("去设置：" + breadcrumb)
        else:
            lines.append("去设置：" + (field_location(field)[1] if field else "设置 → " + settings["label"]))
    for key in ("docs", "layout"):
        if docs := explanation.get(key):
            lines.append(f"参考：{docs['label']} {docs['url']}")
    return lines


def work_lines(job, args, *, reported=None):
    for row in job.get("work_rows", []):
        yield f"  {row['status_text']}  {row['title']}  {row['action_text']}"
        source = f"{row['root']}/{row['path']}" if row["root"] else row["path"]
        yield f"    {source} → {row['target_text']}"
        if problem := row["explanation"]:
            if problem != reported:
                yield from format_explanation(problem, job["id"], args)
        elif row["reason_text"]:
            yield "    " + row["reason_text"]


def review_command(args, *parts):
    config = ["--config", args.config] if args else []
    return shlex.join(["mediaagent", *config, *parts])


def format_overview(args, summary):
    command = partial(review_command, args)
    lines = ["待处理"]
    for job in summary["pending"]:
        lines.append(format_jobs([job], args))
        if job.get("next_step"):
            lines.append(job["next_step"])
        lines.append(command("jobs", "show", job["id"]))
    for row in summary["proposals"]:
        show = command("call", "get_setup_proposal", "--args", json.dumps({"proposal_id": row["id"]}))
        lines.append(f"配置提案  {row['key']}  {show}")
    for row in summary["decisions"]:
        lines.append(f"目标提案  {row['objective']}  " + command("goals", "status", row["goal_id"]))
    if summary["remaining"]:
        lines.append(f"还有 {summary['remaining']} 条待处理事项，请在网页「待确认」中查看。")
    for row in summary["findings"]:
        location = row["settings"]
        lines.append(f"{row['subject_text']} · {row['title']}  {row['what']}  {location['breadcrumb']} ({location['field']})")
    if len(lines) == 1:
        lines.append("暂无条目")
    lines.append("最近完成")
    for row in summary["recent"]:
        at = datetime.fromtimestamp(row["updated"], timezone.utc).isoformat(timespec="seconds")
        lines.append(f"整理时间：{at}")
        lines.extend(work_lines({"work_rows": [row], "id": row["job_id"]}, args))
        lines.append(command("jobs", "show", row["job_id"]))
    if not summary["recent"]:
        lines.append("暂无条目")
    lines.extend(["健康检查", summary["health_summary"]])
    return terminal_text("\n".join(lines))


def format_jobs(rows, args=None):
    lines = []
    for row in rows:
        lines.append(f"{row['status_text']}  {row['title']}  {row['id']}")
        if problem := row.get("explanation"):
            lines.extend(format_explanation(problem, row["id"], args))
        if note := (row.get("body", {}).get("step_notes") or {}).get("scrape"):
            lines.append(note)
        lines.extend(work_lines(row, args))
    return "\n".join(map(terminal_text, lines)) or "没有任务"


def format_download_files(args, result):
    command = partial(review_command, args)

    if args.organize is not None:
        return terminal_text(command("jobs", "show", result["id"]).replace("\n", r"\n"))
    labels = settings_catalog()["downloadFiles"]

    def mode(policy):
        return labels["modes"][TaskPolicy.from_record(policy).mode]

    summary = labels["summary"].format(**result["summary"])
    lines = [labels["total"].format(total=result["total"])]
    if problem := result.get("blocked_explanation"):
        lines.extend([problem["what"], problem["fix"]])
    for row in result["items"]:
        name = row["name"] or "-"
        header = f"{row['index']}  {name}  {row.get('size', '-')} B"
        if work := row.get("work_row"):
            lines.append(header)
            lines.extend(work_lines({"id": work["job_id"], "work_rows": [work]}, args,
                                    reported=result.get("blocked_explanation")))
        else:
            status = labels["placement"][row["placement"]]
            source = f"{row['root']}/{row['path']}" if row.get("path") else "-"
            lines.append(f"{header}  {status}  {source}")
            if problem := PROBLEMS.get(row["reason"]):
                lines.append("  " + problem[0])
        reason = row["unavailable_reason"]
        if Path(name).suffix.lower() in VIDEO and reason not in (
                row["reason"], (work or {}).get("reason"), result["blocked_reason"], "source_owned"):
            if detail := labels["reasons"].get(reason) or PROBLEMS.get(reason, ("",))[0]:
                lines.append("  " + detail)
        if not work and (skipped := row.get("skip_reason")):
            lines.append("  " + (labels["skipReasons"].get(skipped) or PROBLEMS.get(skipped, ("",))[0]))
        if selection := row.get("selection"):
            subtitles = "、".join(selection["subtitles"]) or labels["none"]
            lines.append(f"  {mode(selection['policy'])}  {labels['subtitles']}  {subtitles}")
            lines.append(command("download-files", args.instance, args.torrent_hash,
                                 "--organize", str(row["index"]), "--review-version", selection["review_version"]))
        elif job_id := (work or row)["job_id"]:
            lines.append(command("jobs", "show", job_id))
    if result["jobs"]:
        lines.append(labels["history"])
        lines.extend(f"{job['id']}  {job['status_text']}  {mode(job['policy'])}" for job in result["jobs"])
    return summary + "\n" + "\n".join(terminal_text(line.replace("\n", r"\n")) for line in lines)


def format_job(job, output, args=None):
    """Plain summary of one job, followed by its JSON record as technical details."""
    lines = [job["title"], "状态：" + job["status_text"]]
    if job.get("mode_override") and job["resolved_policy"]["execution"] == "apply" and job["resolved_policy"]["approval"] == "manual":
        lines.append("本任务单独指定：整理前先审批")
    if note := (job["body"].get("step_notes") or {}).get("scrape"):
        lines.append(note)
    if job.get("can_skip_scrape"):
        lines.append(TASK_MESSAGES["cliSkipScrape"].format(job_id=job["id"]))
    if explanation := job.get("explanation"):
        lines.extend(format_explanation(explanation, job["id"], args))
        summary = PROBLEMS[explanation["code"]][0]
        if TASK_MESSAGES["metadataFile"] in summary:
            short = summary.replace(TASK_MESSAGES["metadataFile"], TASK_MESSAGES["metadataShort"])
            job = {**job, "explanation": {**explanation, "what": explanation["what"].replace(summary, short, 1)}}
            if (job.get("error") or "").startswith(summary):
                job["error"] = job["error"].replace(summary, short, 1)
    lines.extend(work_lines(job, args))
    if job["status"] == "NEEDS_INPUT" and job["step"] == "verify":
        lines.append("重新核验：" + review_command(args, "jobs", "resume", job["id"]))
    details = job.get("error_details") or {}
    if details.get("folders"):
        lines.append("发给 TMM 的文件夹：")
        lines.extend(details["folders"])
        job = {**job, "error_details": {k: v for k, v in details.items() if k != "folders"}}
    return "\n".join([*(terminal_text(line) for line in lines), "", "技术详情：", output(job)])


def comparison_lines(row):
    messages = settings_catalog()["settingsHistory"]
    for change in row["comparison"]:
        yield terminal_text(f"  {change['label']}  {messages['before']}：{change['before']}"
                            f"  {messages['after']}：{change['after']}").replace("\n", r"\n")


def settings_chat(service, args):
    """Only offer confirmation commands for the settings reviewed by this turn."""
    result = invoke(service, args, *capability_call(args))
    if identifier := result.get("proposal_id"):
        draft = invoke(service, args, "get_setup_proposal", {"proposal_id": identifier})
        result["proposal"] = {k: draft[k] for k in ("id", "key", "status", "effect", "test", "review", "address",
                                                    "private_fields", "can_discard", "can_rollback")}
        result["proposal"]["credentials"] = [{"field": c["field"], "provided": c["provided"]} for c in draft["credentials"]]
    commands = result["commands"] = {}
    if args.topic == "guide":
        report = invoke(service, args, "setup_status", {"guide": True})
        review = result.pop("guide_review", None)
        step = result["guide_step"] = report["guide_step"]
        if not review or any(report.get(k) != v for k, v in review.items()):
            result["review_changed"] = True
            step = None
        if result.get("proposal", {}).get("status") == "NEEDS_APPROVAL":
            step = None

        def update(**payload):
            return review_command(args, "call", "update_guide_state", "--args", json.dumps(payload))

        if not invoke(service, args, "get_guide_state", {}):
            commands["开始引导（新安装会暂缓首次同步）"] = update(values={"inProgress": True}, initialize=True)
        if step == 3 and not report.get("storage_error"):
            for skip, label in ((False, "已核对服务"), (True, "跳过其余服务")):
                commands[label] = update(values={"skippedServices": skip},
                                         expected_versions={"serviceVersion": review["guide_versions"]["serviceVersion"]})
        if step == 4:
            commands["使用当前设置完成引导"] = update(values={"completed": True, "dismissed": True, "inProgress": False},
                                                    automation={}, expected_versions=review["guide_versions"], settings_revision=review["revision"])
    focus = ["--field", args.field] if args.field else []
    commands["继续"] = review_command(args, "chat", "--session", result["session"], "--topic", args.topic,
                                     *focus, *(["--propose"] if args.propose else []), "继续。")
    return result


def format_settings_chat(args, result):
    lines = [result["reply"], "会话 " + result["session"]]
    if "guide_step" in result:
        step = result["guide_step"]
        lines.append(f"首次设置第 {step} 步" if step else "首次设置已完成")
        if result.get("review_changed"):
            lines.append("当前设置与这轮回复不一致，请继续会话，重新核对。")
    if "proposal" in result:
        lines.append(format_proposal(args, result["proposal"]))
    lines.extend(f"{label}  {command}" for label, command in result["commands"].items())
    return terminal_text("\n".join(lines))


def format_proposal(args, result):
    identifier, status = result["id"], result["status"]
    lines = [f"{identifier} · {REVIEW['status'][status]}"]

    def command(name):
        return review_command(args, "call", name, "--args", json.dumps({"proposal_id": identifier}))

    if "review" in result:
        lines += [result["effect"], result["test"], *comparison_lines(result["review"])]
        if result["address"]:
            lines.append(f"{result['key']} · {result['address']}")
        for item in result["credentials"]:
            field = item["field"]
            if field in result["private_fields"]:
                action = REVIEW["edit" if item["provided"] else "enter"]
                lines.append(f"{action}{settings_catalog()['fieldLabels'][field + '_file']}  " +
                             review_command(args, "private-input", "--proposal", identifier, field))
        if status == "NEEDS_APPROVAL":
            lines += [REVIEW["save"], REVIEW["approve"] + "  " + command("approve_setup")]
        if result["can_discard"]:
            lines.append(REVIEW["discard"] + "  " + command("discard_setup"))
        if result["can_rollback"]:
            lines.append(REVIEW["rollback"] + "  " + command("rollback_setup"))
    else:
        check = result.get("verification")
        lines.append(check["summary"] if isinstance(check, dict) else REVIEW["results"].get(check))
        if status == "APPLIED":
            lines.append(command("get_setup_proposal"))
    return "\n".join(terminal_text(line).replace("\n", r"\n") for line in lines if line)


def format_config(result):
    if isinstance(result, list):
        lines = []
        messages = settings_catalog()["settingsHistory"]
        for row in result:
            at = datetime.fromtimestamp(row["time"], timezone.utc).isoformat(timespec="seconds")
            detail = ", ".join(row["keys"]) if row["keys"] else messages["unavailable"]
            lines.append(terminal_text(f"{at}  {row['id']}  {row['source']}  {detail}"))
            lines.extend(comparison_lines(row))
        return "\n".join(line.replace("\n", r"\n") for line in lines) or "No changes"
    if "valid" in result:
        error = result["error"]
        lines = [f"{error['path']} ({error['location']}): {error['message']}" if error else "OK"]
        lines.extend("警告：" + message for message in result.get("warnings", []))
        for service, check in result["listeners"].items():
            lines.append(f"{service}: {check['status']}" + (" — " + check["message"] if "message" in check else ""))
        return "\n".join(lines)
    if "settings" in result:
        state = result["file"]
        lines = [state["path"] + (" (writable)" if state["writable"] else " (read-only)")]
        if choice := result.get("chat_backend"):
            sources = {"route": "对话路由", "default": "默认后端", "only_backend": "唯一后端"}
            lines.append(f"对话模型：{terminal_text(choice['name'])}（{sources[choice['source']]}）" if choice["name"] else "对话模型：待选择")
        if state["read_only_reason"]:
            lines.append(state["read_only_reason"])
        if error := state["last_load_error"]:
            lines.append(f"{error['location']}: {error['message']}")
        for field in ("abandoned_references", "unresolved_references", "pending_backup_cleanup"):
            if names := result.get(field):
                lines.append(f"{field}: {', '.join(names)}")
        for key, row in result["settings"].items():
            markers = [row["tier"], *(tag for tag in ("default", "locked", "deployment", "restart") if row[tag])]
            value = row["status"] if row["credential"] else json.dumps(row["value"], ensure_ascii=False)
            if "folder_scope_verified" in row:
                markers.append("已确认" if row["folder_scope_verified"] else "未验证，扫描所有数据源；可用 services confirm-tmm-path 验证")
            if row.get("section_label"):
                markers.append(row["section_label"])
            if row.get("override"):
                markers.append("由 " + row["override"] + " 提供")
            if "chat_value" in row:
                markers.append(f'chat default {row["chat_value"]}')
            lines.append(f"{key} = {value}  [{', '.join(markers)}]")
        return "\n".join(lines)
    if "notices" in result:
        return "\n".join([result["id"] + "  " + ", ".join(result["keys"]), *result["notices"]])
    return json.dumps(result, allow_nan=False, ensure_ascii=False)


MAPPING_REASONS = {
    "pathspace": "PathSpace 已接管此实例的路径，映射表不会生效",
    "conflict": "路径证据有冲突", "low_confidence": "置信度低", "matches_current": "与现有映射一致",
    "overrides_current": "将改变现有文件的解析路径，需要 --replace-suspect",
    "current_suspect": "现有映射可能有误，替换需要 --replace-suspect", "mapping_limit": "已达到 32 条映射上限",
}


PLEX_STATUS = {
    "sensitive_location": "路径未核对。Plex 返回的目录含访问令牌，已排除该路径。",
    "missing_sections": "路径未核对。请选择可访问的 Plex 媒体库。",
    "matched": "已用 {count} 个 Plex 已收录的文件确认路径对应关系。每次整理任务都会再次核对 Plex 是否已收录本次整理的文件。",
    "conflict": "已匹配的文件对应多个 Plex 媒体库根目录，请按示例核对分区挂载。",
    "not_indexed": "Plex 尚未收录 MediaAgent 整理的文件。请先整理一个条目后重新检测，或手动填写路径。",
    "no_items": "所选 Plex 媒体库还没有已收录的条目。",
    "limit": "检测结果不完整，路径未核对。", "no_library": "未核对：请先设置 MediaAgent 媒体库。",
    "storage_unavailable": "检测结果不完整：无法读取本地媒体库，路径未核对。",
    "pathspace_incomplete": "路径未核对。PathSpace 的 Plex 视图未覆盖媒体库根目录，请核对挂载配置。",
    "pathspace": "Plex 路径由 PathSpace 提供，无需设置 visible_root。",
}


def plex_section_label(row):
    kind = {"show": "剧集", "movie": "电影"}.get(row["type"], row["type"])
    return f'{row["title"]}（{kind}）' if row["title"] else kind


def format_service_detection(report):
    lines = [f"待整理文件夹 {name} 离线，请重新挂载后再检查。" for name in report["offline_folders"]]
    labels = {"qbittorrent": "qBittorrent", "plex": "Plex", "tmm": "TMM", "tmdb": "TMDB", "resource_source": "资源源"}
    for row in report["services"]:
        title = labels[row["kind"]]
        if row["kind"] == "qbittorrent" and row["configured"]:
            title += " (" + row["name"] + ")"
        status = row["status"]
        if status == "failed":
            detail = "连接失败 · " + row["message"]
        elif row.get("complete") is False:
            detail = "检查未完成 · " + row["message"] + "".join(" · " + url for url in row["candidates"])
        elif status == "found":
            detail = ("找到了，需要登录" if row["address"] else "请选择服务地址") + " · " + "、".join(row["candidates"])
        elif status == "connected":
            detail = "已连接" + (f' · {row["libraries"]} 个媒体库' if "libraries" in row else "")
        else:
            detail = "尚未设置" if row["kind"] == "tmdb" else "没找到"
        lines.append(f"{title}：{detail}")
    return "\n".join(lines)


def format_plex_sections(report):
    sections = {row["id"]: row for row in report["sections"]}
    lines = [] if report["complete"] else [TASK_MESSAGES["incompleteSections"]]
    for name, choices in report["choices"].items():
        if name in report["saved"]:
            state = TASK_MESSAGES["plexSectionSaved"].format(id=report["saved"][name])
        elif name in report["omitted"]:
            state = TASK_MESSAGES["plexSectionOmitted"]
        elif name in report["suggested"]:
            state = TASK_MESSAGES["plexSectionSuggested"].format(id=report["suggested"][name])
        elif match := report["libraries"].get(name):
            state = TASK_MESSAGES["plexSectionVerified"].format(id=match["section"])
        else:
            state = TASK_MESSAGES["plexSectionChoose"]
        lines.append(f"{name} · {state}")
        for key in choices:
            section = sections[key]
            locations = " · ".join(section["locations"]) or TASK_MESSAGES["plexSectionMissing"]
            lines.append(f"  {key} · {plex_section_label(section)} · {locations}")
    lines.extend([TASK_MESSAGES["plexSectionRevision"].format(revision=report["revision"]),
                  TASK_MESSAGES["plexSectionUsage"]])
    return terminal_text("\n".join(lines))


def format_plex_report(report):
    lines = [f'{s["id"]} · {plex_section_label(s)}' for s in report["sections"]]
    lines.append(PLEX_STATUS[report["status"]].format(count=report["matched_files"]))
    if report.get("reason") == "timeout":
        lines.append("读取超时，检测结果不完整。")
    for row in report.get("conflicts", []):
        lines.append(f'{row["visible_root"]}（示例：{row["example"]}）')
    if suggestion := report.get("suggestion"):
        lines.append(f'建议路径：Plex 看到 {suggestion["visible_root"]} → MediaAgent 看到 {suggestion["library"]}（第一次整理后自动确认）')
        lines.append("核对后可用 --apply --accept-suggestion 保存。")
    elif report.get("reason") == "empty_section":
        lines.append("没有找到对应的文件夹。请在网页「高级」中手动填写路径。")
    if report["visible_root"]:
        lines.append(("路径相同，无需设置 visible_root" if report["same_path"] else "建议的 visible_root")
                     + "：" + report["visible_root"])
    if "applied" in report:
        lines.append("已保存。" if report["applied"] else "配置未更改。")
    return "\n".join(terminal_text(line) for line in [*lines, *report.get("notices", [])])


def apply_plex_root(service, args, report):
    # Open writable state only once there is an authorized change to publish.
    def save(name, payload):
        writer = Service.from_file(service.config.filename, integrations=service.integrations)
        return invoke(writer, args, name, payload)

    changed = False
    notices = []
    if args.accept_suggestion and report.get("suggestion") and report["complete"]:
        update = save("save_plex_libraries", {
            "sections": {}, "endpoint": report["endpoint"], "reviewed_path": report["suggestion"]["visible_root"],
            "expected_revision": report["revision"], "accept_suggestion": True, "reviewed_sections": report["reviewed_sections"]})
        changed = True
        notices = update["notices"]
    elif report["status"] == "matched" and report["complete"]:
        value = None if report["same_path"] else report["visible_root"]
        if value != report["current"]:
            update = save("settings_update", {
                "key": "plex.visible_root", "expected_revision": report["revision"],
                **({"unset": True} if value is None else {"value": value})})
            changed = True
            notices = update["notices"]
    return {**report, "applied": changed, "notices": notices}


def annotate_plex_sections(service, args, result):
    field = result.get("settings", {}).get("library.libraries", {})
    libraries = [row for row in field.get("value", []) if "plex_section" in row]
    if not libraries:
        return
    try:
        sections = invoke(service, args, "list_plex_sections", {})["sections"]
    except AgentError:
        return
    labels = {row["id"]: plex_section_label(row) for row in sections}
    field["section_label"] = "、".join(f'{row["name"]} → {labels[str(row["plex_section"])]}'
                                      for row in libraries if str(row["plex_section"]) in labels)


def apply_qbit_mappings(service, args, report):
    merged = list(report["current_mappings"])
    applied, skipped = [], []
    for row in report["suggestions"]:
        mapping = {key: row[key] for key in ("remote", "source")}
        if report["mode"] == "pathspace":
            reason = "pathspace"
        elif row["conflicts"]:
            reason = "conflict"
        elif row["status"] == "matches_current":
            reason = "matches_current"
        elif row["confidence"] != "high":
            reason = "low_confidence"
        elif row["status"] in {"current_suspect", "overrides_current"} and not args.replace_suspect:
            reason = row["status"]
        elif len(merged) >= 32 and not row["current"]:
            reason = "mapping_limit"
        else:
            merged = [item for item in merged if item not in row["current"]]
            merged.append(mapping)
            applied.append(mapping)
            continue
        skipped.append({**mapping, "reason": reason})
    notices = []
    if applied:
        update = invoke(service, args, "settings_update", {
            "key": report["key"], "value": merged,
            "expected_revision": report["revision"]})
        notices = update["notices"]
    return {**report, "applied": applied, "skipped": skipped, "notices": notices}


def format_download_folders(report):
    messages = HEALTH_MESSAGES["locations"]
    lines = []
    for folder in report["folders"]:
        if folder.get("hidden"):
            lines.append(messages["hidden"])
            continue
        remote = folder["remote"]
        assessment = report["assessments"][remote]
        lines.append(f'{remote} · {assessment["message"]}')
        if folder["local"]:
            label = messages["adopted" if folder["adopted"] else "suggestion"]
            lines.append(f'  {label} · {folder["local"]}')
    if not report["complete"]:
        lines.append(messages["incomplete"])
    return "\n".join(terminal_text(line.replace("\n", r"\n")) for line in lines) or messages["empty"]


def format_mapping_report(report):
    lines = []
    if report["mode"] == "pathspace":
        lines.append(MAPPING_REASONS["pathspace"])
    if not report["complete"]:
        lines.append("检测结果不完整。")
    if report["unverified_roots"]:
        lines.append("无法核对的下载源：" + "、".join(report["unverified_roots"]))
    if report["reason"]:
        lines.append({
            "no_completed_torrents": "暂无已完成的种子，请先完成一个下载或手动填写映射。",
            "unverified_roots": "部分下载源无法核对，暂时无法确定映射。",
            "no_matches": "在下载源中没有找到匹配的文件，可手动填写映射。",
            "time_budget": "检测已超时，可重试或手动填写映射。",
        }[report["reason"]])
    status = {"missing": "缺少映射", "overrides_current": "将改变现有文件的解析路径", "current_suspect": "现有映射可能有误", "matches_current": "与现有映射一致"}
    for row in report["suggestions"]:
        confidence = "可信" if row["confidence"] == "high" else "低置信度"
        conflict = " · 路径证据有冲突" if row["conflicts"] else ""
        lines.append(f'{row["remote"]} → {row["source"]} · {row["matched_files"]} 个文件匹配，其中 {row["qualifying_files"]} 个视频计入置信度 · {confidence} · {status[row["status"]]}{conflict}')
        lines.append(f'  {row["example"]["qbittorrent"]} → {row["example"]["mediaagent"]}')
    for row in report.get("applied", []):
        lines.append(f'已保存 {row["remote"]} → {row["source"]}')
    for row in report.get("skipped", []):
        lines.append(f'已跳过 {row["remote"]} → {row["source"]}（{MAPPING_REASONS[row["reason"]]}）')
    lines.extend(report.get("notices", []))
    return "\n".join(terminal_text(line) for line in lines)


def format_usage(result):
    dimensions = {"day": ("day",), "model": ("provider", "model"), "purpose": ("purpose",)}[result["group_by"]]

    def amount(row):
        flags = [label for key, label in (("unknown_price", "含未知价格"), ("unknown_tokens", "用量不全")) if row[key]]
        return f'${row["estimated_cost"]:.6f}' + ("（" + "，".join(flags) + "）" if flags else "")

    lines = [f'{result["since"]} 至 {result["until"]}（UTC，美元）',
             "分组  调用  失败  输入 token  输出 token  估算费用"]
    for row in result["rows"]:
        name = "/".join(row[k] for k in dimensions)
        tokens = ["未知" if row[k] is None else str(row[k]) for k in ("input_tokens", "output_tokens")]
        lines.append("  ".join((name, str(row["calls"]), str(row["failed_calls"]), *tokens, amount(row))))
    lines.append(f'合计 {amount(result["total"])}  今日 {amount(result["today"])}  本月 {amount(result["month"])}')
    return "\n".join(lines)


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--json" in arguments and arguments.index("--json") != 0:
        arguments.remove("--json")
        arguments.insert(0, "--json")
    if "--confirm-plan-impact" in arguments:
        index = arguments.index("--confirm-plan-impact")
        pair = arguments[index:index + 2]
        del arguments[index:index + 2]
        arguments[:0] = pair
    parser = build_parser(JsonArgumentParser if "--json" in arguments else argparse.ArgumentParser)
    args = parser.parse_args(arguments)

    def output(value):
        return json.dumps(value, allow_nan=False, ensure_ascii=False, indent=None if args.json else 2,
                          separators=(",", ":") if args.json else None)

    try:
        command = args.command
        if command == "collect-mounts":
            from ..app.host import collect_mounts
            print(output(collect_mounts(args.storage, args.containers, args.docker)))
            return 0
        if command == "path-sample":
            from ..app.host import sample_signature
            path = Path(args.path).absolute()
            print(output({"path": str(path), **sample_signature(path)}))
            return 0
        inspect = {"config check": "settings_check", "config show": "settings_show",
                   "health": "health_report"}.get(command_path(args))
        if (command_path(args) == "services detect-paths" and args.target == "plex"
                and not (args.sections or args.select)):
            inspect = "detect_plex_paths"
        service = Service.from_file(args.config, inspect=inspect)
        if command == "private-input":
            private_input(service, args.reference, args.proposal)
            return 0
        if command == "web":
            if args.action == "reset-password":
                web_reset_password(service)
            elif args.action:
                result = web_hosts(service, args)
                if args.json:
                    print(output(result))
                else:
                    print(*(result["allowed_hosts"] or [HOST_ACCESS["empty"]]), *result.get("notices", []), sep="\n")
            else:
                try:
                    from .web.server import run
                except ImportError as exc:
                    raise AgentError("missing_dependency", "Install mediaagent[web]") from exc
                run(service)
            return 0
        if command == "mcp":
            from .mcp import run
            run(service, args.transport)
            return 0
        if command == "rollback":
            name, payload = capability_call(args)
            preview = invoke(service, args, "preview_rollback", payload)
            if args.digest is None and not args.yes:
                print(output(preview))
                raise AgentError("rollback_changed", "Confirm the preview with --digest DIGEST or --yes")
            print(output(preview), file=sys.stderr)
            digest = preview["digest"] if args.yes else args.digest
            result = invoke(service, args, name, {**payload, "expected_digest": digest})
        elif command == "chat" and args.topic:
            result = settings_chat(service, args)
        elif command == "serve":
            if not 0 < args.interval <= 86400:
                raise AgentError("invalid_arguments", "Interval must be in (0, 86400] seconds")
            result = serve(service, args.interval, args.once)
        elif command_path(args) in {"models list", "models test"} and args.name and (args.url or getattr(args, "model", None)):
            raise AgentError("invalid_arguments", "已保存后端使用配置中的地址。")
        elif command_path(args) == "models test" and args.preset and not args.model:
            raise AgentError("invalid_arguments", "请用 --model 指定要测试的模型。")
        elif command_path(args) == "models add" or command_path(args) in {"models list", "models test"} and args.preset:
            result = private_model_command(service, args)
        elif command_path(args) == "services add":
            interactive = is_terminal(sys.stdin)
            if not isinstance(args.settings, dict) or not interactive and args.kind != "resource_source":
                raise AgentError("invalid_arguments", "请提供公开设置对象，并在交互终端中输入凭据。")
            fields = service.credential_fields(args.kind) if interactive else ()
            result = reviewed_write(args, service.add_service, args.kind, args.name, {**args.settings, "url": args.url},
                                         {field: getpass("token（可留空）: " if args.kind == "resource_source" else f"{field}: ")
                                          for field in fields})
        elif command_path(args) == "credentials set":
            result = set_credentials(service, args)
        elif command_path(args) == "goals serve":
            serve_goals(service, args.interval)
        elif command in {"upload", "attach-subtitle"}:
            if command == "attach-subtitle":
                from ..app.subtitles import stage
                print("attach-subtitle is deprecated. Use mediaagent upload.", file=sys.stderr)
            else:
                from ..app.uploads import stage_upload as stage
            if args.stdin:
                result = stage(service, args.filename, sys.stdin.buffer)
            else:
                with Path(args.filename).open("rb") as handle:
                    result = stage(service, Path(args.filename).name, handle)
        else:
            result = invoke(service, args, *capability_call(args))
        if command_path(args) == "services detect-paths" and args.sections:
            # Bind the CLI's single review token to both the file and the resolved Plex connection.
            result["revision"] += "." + result["endpoint"]
        if command_path(args) == "config show":
            annotate_plex_sections(service, args, result)
            if (row := result.get("settings", {}).get("tmm.visible_root")) and row.get("value"):
                row["folder_scope_verified"] = service.tmm_path_confirmed()
        if command_path(args) == "services detect-paths" and args.apply:
            if args.target == "plex":
                result = apply_plex_root(service, args, result)
            else:
                result = apply_qbit_mappings(service, args, result)
        if command == "chat" and args.topic and not args.json:
            print(format_settings_chat(args, result))
        elif command == "call" and not args.json and args.capability in {
                "propose_service", "propose_credential_rotation", "get_setup_proposal",
                "approve_setup", "discard_setup", "rollback_setup"}:
            if args.capability.startswith("propose_"):
                result = invoke(service, args, "get_setup_proposal", {"proposal_id": result["id"]})
            print(format_proposal(args, result))
        elif command == "overview" and not args.json:
            print(format_overview(args, result))
        elif command == "health" and not args.json:
            print(format_health(result))
        elif command == "download-files" and not args.json:
            print(format_download_files(args, result))
        elif command_path(args) == "services detect" and not args.json:
            print(format_service_detection(result))
        elif command_path(args) == "services detect-paths" and not args.json and args.sections:
            print(format_plex_sections(result))
        elif command_path(args) == "services detect-paths" and not args.json and args.select:
            name, section = args.select
            print(terminal_text(TASK_MESSAGES["plexSectionDone"].format(name=name, id=section)))
            for notice in result.get("notices", []):
                print(terminal_text(notice))
        elif command_path(args) == "services detect-paths" and not args.json and args.folders:
            print(format_download_folders(result))
        elif command_path(args) == "services detect-paths" and not args.json:
            print(format_plex_report(result) if args.target == "plex" else format_mapping_report(result))
        elif command_path(args) == "services confirm-tmm-path" and not args.json:
            print("已恢复扫描所有数据源。" if args.clear else "已确认数据源路径。")
            for notice in result.get("notices", []):
                print(terminal_text(notice))
        elif command_path(args) == "services test-scrape" and not args.json:
            print(terminal_text(result["message"]))
            if result.get("status") == "queued" and result.get("owner"):
                print(terminal_text(TASK_MESSAGES["cliQueuedTask"].format(job_id=result["owner"])))
            if "folder" in result:
                print(terminal_text("提交的文件夹：" + result["folder"]))
        elif command_path(args) == "jobs resume" and args.preview and not args.json:
            lines = [file_title(result["identity"], ""), TASK_MESSAGES["previewOnly"]]
            for item in result["items"]:
                lines.append(f"{item['root']}/{item['source']} → {item['target']}")
            for missing in result["unavailable"]:
                warning = missing["explanation"]
                lines.append(f"{missing['root']}/{missing['path']}  {warning['what']} {warning['fix']}")
            for paths in result["conflicts"].values():
                lines.append(TASK_MESSAGES["previewConflict"] + "、".join(paths))
            if result["ambiguous_existing_works"]:
                lines.append(TASK_MESSAGES["previewFolders"] + "、".join(result["ambiguous_existing_works"]))
            if warning := result.get("mount_explanation"):
                lines.extend(format_explanation(warning, args.job_id, args))
            print(terminal_text("\n".join(lines)))
        elif command_path(args) in {"jobs status", "jobs show"} and not args.json:
            print(format_job(result, output, args))
        elif command_path(args) in {"jobs list", "jobs pending"} and not args.json:
            print(format_jobs(result, args))
        elif command == "jobs" and not args.json:
            for row in result if isinstance(result, list) else [result]:
                if "status" in row:
                    try:
                        view = invoke(service, args, "get_job_status", {"job_id": row["id"], "review": True})
                    except (AgentError, OSError):
                        # The action already succeeded. Keep the original result and continue the batch.
                        print(terminal_text(f"{row['id']}  {status_text(row['status'], row.get('step'), row.get('error'))}"))
                    else:
                        print(format_jobs([view], args))
                else:
                    error = row["error"]
                    problem = error.get("explanation") or explain(error["code"])
                    message = error["message"] if error["code"] == "plan_changed" else problem["what"]
                    print(terminal_text(f"{row['id']}  {message} {problem['fix']}"))
        elif command == "usage" and not args.json:
            print(format_usage(result))
        elif command == "config" and not args.json:
            print(format_config(result))
        elif command == "audit" and not args.json:
            lines = []
            for row in result:
                at = datetime.fromtimestamp(row["at"], timezone.utc).isoformat(timespec="seconds")
                lines.append(terminal_text(f"{at}  {row['interface'] or '-'}  {row['action']}  {row['subject'] or '-'}"))
            print("\n".join(lines) or "No audit events")
        elif command == "sessions" and not args.json:
            print(format_sessions(args.session_command, result))
        else:
            print(output(result))
        if command_path(args) == "services test-scrape":
            return int(result.get("status") in {"no_nfo", "unavailable", "busy", "still_busy"})
        if command_path(args) == "models test" and result.get("code", "ok") != "ok":
            return 1
        return int(command_path(args) == "config check" and result.get("valid") is False)
    except PlanImpact as exc:
        messages = settings_catalog()["planImpact"]
        error = {"code": exc.code, "message": str(exc), **exc.details,
                 "retry": messages["retry"].format(**exc.details), "jobs": messages["jobs"]}
    except AgentError as exc:
        error = {"code": exc.code, "message": str(exc)}
    except (TypeError, ValueError, KeyError, ParseError) as exc:
        error = {"code": "invalid_data", "message": str(exc)}
    except OSError as exc:
        error = {"code": "io_error", "message": str(exc)}
    except KeyboardInterrupt:
        return 130
    print(json.dumps({"error": error}, ensure_ascii=False, separators=(",", ":") if args.json else None), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
