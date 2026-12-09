import argparse
import hmac
import json
import os
import sched
import sys
import tomllib
from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
from xml.etree.ElementTree import ParseError

from ..domain import JobStatus
from ..errors import AgentError
from ..app.secrets import private_reference
from ..app.service import REGISTRY, Service
from ..app.worker import schedule_rounds


def private_input(service, reference):
    """Read a credential from the operator's terminal without echo and store it."""
    private_reference(reference)
    if not sys.stdin.isatty():
        raise AgentError("invalid_arguments", "Private input requires an interactive terminal")
    service.replace_private_credential(reference, getpass("Private value: "))


def set_credentials(service, args):
    fields = service.credential_fields(args.kind, args.field)
    values = {}
    for field in fields:
        if sys.stdin.isatty():
            values[field] = getpass(f"{field}: ")
        else:
            values[field] = sys.stdin.readline(8194).rstrip("\r\n")
    return service.change_credentials(args.kind, args.name, values)


def private_model_command(service, args):
    options = {"preset": args.preset, "url": args.url}
    if args.models_command == "list" and not service.preview_requires_key(**options):
        return service.preview_backend_models(**options)
    if not sys.stdin.isatty():
        raise AgentError("invalid_arguments", "请在交互终端中输入模型密钥。")
    key = getpass("模型密钥（本地无密钥服务可留空）: ")
    options["key"] = key
    if args.models_command == "list":
        return service.preview_backend_models(**options)
    if args.models_command == "test":
        return service.preview_backend_test(args.model, **options)
    limits = {k: v for k, v in vars(args).items() if k in MODEL_LIMITS and v is not None}
    return service.add_backend(args.name, model=args.model, limits=limits, **options)


MODEL_LIMITS = {"request_timeout": float, "deadline": float, "context_chars": int, "max_tokens": int,
                "max_tool_calls": int, "max_turns": int}


def web_reset_password(service):
    from ..app.web_auth import reset_password

    if not sys.stdin.isatty():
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
LOCAL_COMMANDS = frozenset({"private-input", "upload", "attach-subtitle", "collect-mounts", "path-sample", "mcp", "web", "serve",
                            "goals serve", "credentials set", "services add", "models list", "models add"})
SIMPLE = {"sync": "sync", "storage": "storage_status", "tick": "tick"}
PLAN_COMMANDS = {"apply": "apply_plan", "validate": "validate_plan", "show": "get_plan", "rollback": "rollback",
                 "preview-subtitles": "preview_subtitle_plan", "scrape": "scrape_media", "refresh": "refresh_library", "verify": "verify_library"}


def command_path(args):
    nested = {"goals": "goal_command", "jobs": "job_command", "config": "config_command",
              "services": "services_command", "credentials": "credentials_command", "sessions": "session_command", "models": "models_command"}.get(args.command)
    return f"{args.command} {getattr(args, nested)}" if nested else args.command


def capability_call(args):
    """Translate a parsed subcommand into a capability name and its arguments."""
    command = command_path(args)
    if command == "models presets":
        return "model_presets", {}
    if command in {"models test", "models list"}:
        return ("test_backend" if command == "models test" else "list_backend_models"), {"name": args.name}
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
        return "inspect_download_files", {"instance": args.instance, "torrent_hash": args.torrent_hash,
                                          "limit": args.limit, "offset": args.offset}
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
        return "chat", {"message": args.message, "session": args.session, "turn": args.turn,
                        "files": load_json(args.files, []) or [], "execution": args.execution}
    if command in {"plan", "recognize"}:
        return "create_plan", {"files": load_json(args.files), "mappings": load_json(args.mappings)}
    if command == "migrate":
        return "migrate_links", {"limit": args.limit, "to": args.to, "targets": args.target}
    if command == "check":
        return "check_links", {"limit": args.limit, "offset": args.offset}
    if command == "jobs resume":
        return "resume_task", {"job_id": args.job_id, "mappings": load_json(args.mappings), "approve": args.approve,
                               **({"expected_plan_id": args.plan} if args.plan is not None else {})}
    if command == "jobs approve":
        if args.plan and len(args.plan) != len(args.job_ids):
            raise AgentError("invalid_arguments", "Repeat --plan once per job, in job order")
        plans = dict(zip(args.job_ids, args.plan or ()))
        if args.plan and any(plans[job] != plan for job, plan in zip(args.job_ids, args.plan)):
            raise AgentError("invalid_arguments", "A job cannot have two different reviewed plan IDs")
        return "approve_jobs", {"job_ids": args.job_ids, **({"expected_plan_ids": plans} if args.plan else {})}
    if command == "jobs cancel":
        return "cancel_task", {"job_id": args.job_id}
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


def invoke(service, command, name, payload):
    deferred = DEFERRED_ARGUMENTS & payload.keys() if command != "call" else frozenset()
    return service.invoke(name, payload, interface="cli", deferred=deferred)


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
    parser.add_argument("--config", default=os.environ.get("MEDIAAGENT_CONFIG", "config.toml"))
    commands = parser.add_subparsers(dest="command", required=True)
    for key in ("sync", "storage", "tick"):
        commands.add_parser(key)
    commands.add_parser("mcp").add_argument("--transport", choices=["stdio", "http", "goal-http"], default="stdio")
    commands.add_parser("web").add_argument("action", nargs="?", choices=["reset-password"])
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
    commands.add_parser("private-input").add_argument("reference")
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
    for key in ("status", "cancel", "resume"):
        job = jobs.add_parser(key)
        job.add_argument("job_id")
        if key == "resume":
            job.add_argument("--mappings")
            job.add_argument("--plan", type=reviewed_plan, help="Reviewed plan ID")
            job.add_argument("--approve", action="store_true")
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


def format_config(result):
    if isinstance(result, list):
        lines = []
        for row in result:
            at = datetime.fromtimestamp(row["time"], timezone.utc).isoformat(timespec="seconds")
            detail = ", ".join(row["keys"]) if row["keys"] is not None else row["detail"]
            lines.append(f"{at}  {row['id']}  {row['source']}  {detail}")
        return "\n".join(lines) or "No changes"
    if "valid" in result:
        error = result["error"]
        lines = [f"{error['path']} ({error['location']}): {error['message']}" if error else "OK"]
        for service, check in result["listeners"].items():
            lines.append(f"{service}: {check['status']}" + (" — " + check["message"] if "message" in check else ""))
        return "\n".join(lines)
    if "settings" in result:
        state = result["file"]
        lines = [state["path"] + (" (writable)" if state["writable"] else " (read-only)")]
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
            if row.get("override"):
                markers.append("由 " + row["override"] + " 提供")
            if "chat_value" in row:
                markers.append(f'chat default {row["chat_value"]}')
            lines.append(f"{key} = {value}  [{', '.join(markers)}]")
        return "\n".join(lines)
    if "notices" in result:
        return "\n".join([result["id"] + "  " + ", ".join(result["keys"]), *result["notices"]])
    return json.dumps(result, allow_nan=False, ensure_ascii=False)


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
        inspect = {"config check": "settings_check", "config show": "settings_show"}.get(command_path(args))
        service = Service.from_file(args.config, inspect=inspect)
        if command == "private-input":
            private_input(service, args.reference)
            return 0
        if command == "web":
            if args.action == "reset-password":
                web_reset_password(service)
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
            preview = invoke(service, command, "preview_rollback", payload)
            if args.digest is None and not args.yes:
                print(output(preview))
                raise AgentError("rollback_changed", "Confirm the preview with --digest DIGEST or --yes")
            print(output(preview), file=sys.stderr)
            digest = preview["digest"] if args.yes else args.digest
            result = invoke(service, command, name, {**payload, "expected_digest": digest})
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
            interactive = sys.stdin.isatty()
            if not isinstance(args.settings, dict) or not interactive and args.kind != "resource_source":
                raise AgentError("invalid_arguments", "请提供公开设置对象，并在交互终端中输入凭据。")
            fields = service.credential_fields(args.kind) if interactive else ()
            result = service.add_service(args.kind, args.name, {**args.settings, "url": args.url},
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
            result = invoke(service, command_path(args), *capability_call(args))
        if command == "usage" and not args.json:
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
        if command_path(args) == "models test" and result.get("code", "ok") != "ok":
            return 1
        return int(command_path(args) == "config check" and result.get("valid") is False)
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
