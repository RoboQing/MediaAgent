import argparse
import hmac
import json
import os
import sys
import time
from getpass import getpass
from pathlib import Path
from xml.etree.ElementTree import ParseError

from ..errors import AgentError
from ..app.secrets import private_reference
from ..app.service import REGISTRY, Service


def private_input(service, reference):
    """Read a credential from the operator's terminal without echo and store it."""
    private_reference(reference)
    if not sys.stdin.isatty():
        raise AgentError("invalid_arguments", "Private input requires an interactive terminal")
    service.replace_private_credential(reference, getpass("Private value: "))


def web_reset_password(service):
    from ..app.web_auth import reset_password

    if not sys.stdin.isatty():
        raise AgentError("invalid_arguments", "Password reset requires an interactive terminal")
    first = getpass("New admin password: ")
    second = getpass("Confirm new admin password: ")
    if not hmac.compare_digest(first.encode(), second.encode()):
        raise AgentError("invalid_arguments", "Passwords do not match")
    reset_password(service.store, first)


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
                            "goals serve"})
SIMPLE = {"sync": "sync", "storage": "storage_status", "tick": "tick"}
PLAN_COMMANDS = {"apply": "apply_plan", "validate": "validate_plan", "show": "get_plan", "rollback": "rollback",
                 "scrape": "scrape_media", "refresh": "refresh_library", "verify": "verify_library"}


def command_path(args):
    nested = {"goals": "goal_command", "jobs": "job_command"}.get(args.command)
    return f"{args.command} {getattr(args, nested)}" if nested else args.command


def capability_call(args):
    """Translate a parsed subcommand into a capability name and its arguments."""
    command = command_path(args)
    if command in SIMPLE:
        return SIMPLE[command], {}
    if command in PLAN_COMMANDS:
        payload = {"plan_id": args.plan_id}
        if command == "validate":
            payload["full_scan"] = args.full_scan
        return PLAN_COMMANDS[command], payload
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
        return "resume_task", {"job_id": args.job_id, "mappings": load_json(args.mappings), "approve": args.approve}
    if command == "jobs approve":
        return "approve_jobs", {"job_ids": args.job_ids}
    if command == "jobs cancel":
        return "cancel_task", {"job_id": args.job_id}
    if command == "jobs status":
        return "get_job_status", {"job_id": args.job_id}
    if command == "jobs list":
        return "list_jobs", {"limit": args.limit, "offset": args.offset}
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
    while True:
        result = service.invoke("run_worker_once", {}, interface="cli")
        if once:
            return result
        errors = result["errors"]
        if errors or result.get("sync", {}).get("errors"):
            print(json.dumps({"errors": errors + result.get("sync", {}).get("errors", [])}),
                  file=sys.stderr, flush=True)
        time.sleep(interval)


def serve_goals(service, interval):
    if not 0 < interval <= 86400:
        raise AgentError("invalid_arguments", "Goal worker interval must be in (0, 86400] seconds")
    while True:
        service.invoke("dispatch_harness_goal", {}, interface="cli")
        time.sleep(interval)


def build_parser():
    parser = argparse.ArgumentParser(prog="mediaagent")
    parser.add_argument("--config", default=os.environ.get("MEDIAAGENT_CONFIG", "config.toml"))
    commands = parser.add_subparsers(dest="command", required=True)
    for key in ("sync", "storage", "tick"):
        commands.add_parser(key)
    commands.add_parser("mcp").add_argument("--transport", choices=["stdio", "http", "goal-http"], default="stdio")
    commands.add_parser("web").add_argument("action", nargs="?", choices=["reset-password"])
    chat = commands.add_parser("chat")
    chat.add_argument("message")
    chat.add_argument("--session")
    chat.add_argument("--turn")
    chat.add_argument("--files")
    chat.add_argument("--execution", choices=["dry_run", "apply"], default="dry_run")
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
    for key in ("apply", "validate", "show", "rollback", "scrape", "refresh", "verify"):
        command = commands.add_parser(key)
        command.add_argument("plan_id")
        if key == "validate":
            command.add_argument("--full-scan", action="store_true")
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
    jobs.add_parser("approve").add_argument("job_ids", nargs="+")
    for key in ("status", "cancel", "resume"):
        job = jobs.add_parser(key)
        job.add_argument("job_id")
        if key == "resume":
            job.add_argument("--mappings")
            job.add_argument("--approve", action="store_true")
    generic = commands.add_parser("call")
    generic.add_argument("capability", choices=REGISTRY.names())
    generic.add_argument("--args", default="{}")
    parser.add_argument("--json", action="store_true", help="Output is JSON by default")
    return parser


def main(argv=None):
    parser = build_parser()
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--json" in arguments and arguments.index("--json") != 0:
        arguments.remove("--json")
        arguments.insert(0, "--json")
    args = parser.parse_args(arguments)
    try:
        command = args.command
        if command == "collect-mounts":
            from ..app.host import collect_mounts
            print(json.dumps(collect_mounts(args.storage, args.containers, args.docker), ensure_ascii=False, indent=2))
            return 0
        if command == "path-sample":
            from ..app.host import sample_signature
            path = Path(args.path).absolute()
            print(json.dumps({"path": str(path), **sample_signature(path)}, ensure_ascii=False, indent=2))
            return 0
        service = Service.from_file(args.config)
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
        if command == "serve":
            if not 0 < args.interval <= 86400:
                raise AgentError("invalid_arguments", "Interval must be in (0, 86400] seconds")
            result = serve(service, args.interval, args.once)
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
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except AgentError as exc:
        error = {"code": exc.code, "message": str(exc)}
    except (TypeError, ValueError, KeyError, ParseError) as exc:
        error = {"code": "invalid_data", "message": str(exc)}
    except OSError as exc:
        error = {"code": "io_error", "message": str(exc)}
    except KeyboardInterrupt:
        return 130
    print(json.dumps({"error": error}, ensure_ascii=False), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
