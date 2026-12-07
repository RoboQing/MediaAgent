import argparse
import json
import os
import sys
import time
from pathlib import Path
from xml.etree.ElementTree import ParseError

from .config import AgentError, Config
from .service import REGISTRY, Service


def load_json(filename, default=None):
    if filename is None:
        return default
    if filename == "-":
        return json.load(sys.stdin)
    return json.loads(Path(filename).read_text(encoding="utf-8-sig"))


def serve(service, interval, once):
    while True:
        service.reload_setup()
        errors = []
        result = {}
        if service.config.mode != "consult":
            if service.config.automation.sync_downloads:
                result["sync"] = service.sync()
            for source in service.config.automation.scan_sources:
                try:
                    service.scan(source, enqueue=True)
                except (AgentError, OSError) as exc:
                    errors.append({"source": source, "code": getattr(exc, "code", "io_error")})
            if service.config.automation.schedules:
                try:
                    result["scheduled"] = service.run_scheduled_scans()
                except (AgentError, OSError) as exc:
                    errors.append({"event": "scheduled", "code": getattr(exc, "code", "io_error")})
            try:
                result["jobs"] = service.tick()
            except AgentError as exc:
                if exc.code != "busy":
                    raise
                errors.append({"code": "busy"})
        result["errors"] = errors
        if once:
            return result
        if errors or result.get("sync", {}).get("errors"):
            print(json.dumps({"errors": errors + result.get("sync", {}).get("errors", [])}),
                  file=sys.stderr, flush=True)
        time.sleep(interval)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mediaagent")
    parser.add_argument("--config", default=os.environ.get("MEDIAAGENT_CONFIG", "config.toml"))
    commands = parser.add_subparsers(dest="command", required=True)
    for key in ("sync", "storage", "tick"):
        commands.add_parser(key)
    commands.add_parser("mcp").add_argument("--transport", choices=["stdio", "http", "goal-http"], default="stdio")
    chat = commands.add_parser("chat")
    chat.add_argument("message")
    chat.add_argument("--session")
    chat.add_argument("--turn")
    chat.add_argument("--files")
    chat.add_argument("--execution", choices=["dry_run", "apply"], default="dry_run")
    commands.add_parser("private-input").add_argument("reference")
    upload = commands.add_parser("attach-subtitle")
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
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--json" in arguments and arguments.index("--json") != 0:
        arguments.remove("--json")
        arguments.insert(0, "--json")
    args = parser.parse_args(arguments)
    try:
        command = args.command
        if command == "private-input":
            from .setup import private_input
            private_input(args.reference)
            return 0
        if command == "collect-mounts":
            from .topology import collect_mounts
            print(json.dumps(collect_mounts(args.storage, args.containers, args.docker), ensure_ascii=False, indent=2))
            return 0
        if command == "path-sample":
            from .topology import sample_signature
            path = Path(args.path).absolute()
            print(json.dumps({"path": str(path), **sample_signature(path)}, ensure_ascii=False, indent=2))
            return 0
        service = Service(Config(args.config))
        simple = {"sync": "sync", "storage": "storage_status", "tick": "tick", "mcp": ""}
        plan_commands = {"apply": "apply_plan", "validate": "validate_plan", "show": "get_plan",
                         "rollback": "rollback", "scrape": "scrape_media", "refresh": "refresh_library",
                         "verify": "verify_library"}
        if command == "mcp":
            from .mcp_interface import run
            run(service, args.transport)
            return 0
        if command in simple:
            result = service.invoke(simple[command], {})
        elif command in plan_commands:
            payload = {"plan_id": args.plan_id}
            if command == "validate":
                payload["full_scan"] = args.full_scan
            result = service.invoke(plan_commands[command], payload)
        elif command == "serve":
            if not 0 < args.interval <= 86400:
                raise AgentError("invalid_arguments", "Interval must be in (0, 86400] seconds")
            result = serve(service, args.interval, args.once)
        elif command == "notify":
            result = service.notify_download(args.instance, args.torrent_hash)
        elif command == "scan":
            result = service.scan(args.source, args.enqueue)
        elif command == "goal":
            if args.harness is not None:
                result = service.create_harness_goal(args.goal, args.harness or None, load_json(args.files),
                                                     args.approval, args.execution or "dry_run")
            else:
                result = service.submit_goal(args.goal, load_json(args.files, []), args.approval, args.execution)
        elif command == "goals":
            if args.goal_command == "status":
                result = service.get_harness_goal(args.goal_id)
            elif args.goal_command == "dispatch":
                result = service.dispatch_harness_goal(args.goal_id)
            elif args.goal_command == "approve":
                result = service.approve_goal_proposal(args.goal_id, args.proposal_id)
            else:
                if not 0 < args.interval <= 86400:
                    raise AgentError("invalid_arguments", "Goal worker interval must be in (0, 86400] seconds")
                while True:
                    service.reload_setup()
                    service.dispatch_harness_goal()
                    time.sleep(args.interval)
        elif command == "chat":
            result = service.chat(args.message, args.session, args.turn, load_json(args.files, []), args.execution)
        elif command == "attach-subtitle":
            from .subtitles import stage
            if args.stdin:
                result = stage(service, args.filename, sys.stdin.buffer)
            else:
                with Path(args.filename).open("rb") as handle:
                    result = stage(service, Path(args.filename).name, handle)
        elif command in {"plan", "recognize"}:
            result = service.create_plan(load_json(args.files), load_json(args.mappings))
        elif command == "migrate":
            result = service.migrate_links(args.limit, args.to, args.target)
        elif command == "check":
            result = service.check_links(args.limit, args.offset)
        elif command == "jobs":
            command = args.job_command
            if command == "resume":
                result = service.resume_task(args.job_id, load_json(args.mappings), args.approve)
            elif command == "approve":
                result = []
                for job_id in args.job_ids:
                    try:
                        if service.get_job_status(job_id)["status"] != "NEEDS_APPROVAL":
                            raise AgentError("invalid_state", "Job is not waiting for approval")
                        result.append(service.resume_task(job_id, approve=True))
                    except AgentError as exc:
                        result.append({"id": job_id, "error": {"code": exc.code, "message": str(exc)}})
            elif command == "cancel":
                result = service.cancel_task(args.job_id)
            elif command == "status":
                result = service.get_job_status(args.job_id)
            elif command == "list":
                result = service.list_jobs(args.limit, args.offset)
            else:
                result = service.list_pending_approvals(args.limit, args.offset)
        else:
            payload = json.loads(args.args)
            if not isinstance(payload, dict):
                raise AgentError("invalid_arguments", "Capability arguments must be a JSON object")
            result = service.invoke(args.capability, payload)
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
