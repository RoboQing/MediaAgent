"""Plain-language explanations of job states, error codes and recognition hints.

The WebUI and the CLI's human output show the same texts: each problem says what happened, the likely
causes and how to fix it, and names the settings page and field when the fix is a setting. Codes stay in the
JSON records; these texts are only added beside them.
"""

import json
import re
import shlex
from pathlib import Path

from ..config.catalog import SETTINGS_CATALOG, display, key_parts, lookup, setting_label, setting_page
from ..config.file_service import needs_confirmation
from ..errors import ErrorCode

# The settings UI imports the same labels and field-to-page sections from this catalog.
TASK_MESSAGES = SETTINGS_CATALOG["taskMessages"]
HEALTH_MESSAGES = SETTINGS_CATALOG["healthMessages"]
SETTINGS_PAGES = SETTINGS_CATALOG["settingsPages"]
HOST_ACCESS = SETTINGS_CATALOG["hostAccess"]

AI_SETTINGS_CHANGE = "AI 只能提出修改建议，需由管理员确认。"
ENVIRONMENT_VALUE = "此项由部署环境提供，请修改 .env 中对应的环境变量，再重新创建容器（如 `docker compose up -d`，仅 restart 不会读取新值）"


def web_change_note(key, row, writable, data):
    """Describe the administrator's control on the settings page for a focused chat lookup."""
    path = key_parts(key)
    kind, field = path[0], lookup(path).path[-1]
    page = setting_page(key)
    model = path[:2] == ("intelligence", "backends")
    section = data
    for part in path[:-1]:
        section = section.get(part, {})

    if field.endswith("_env"):
        if not section.get(field):
            return "要使用环境变量，请在部署配置中指定变量名，在 .env 中设置值后重新创建容器（如 `docker compose up -d`）"
        return "环境变量名由部署配置指定，请在 .env 中修改对应的值，再重新创建容器（如 `docker compose up -d`）"
    if field in {"model", "url"} and section.get(field + "_env"):
        return ENVIRONMENT_VALUE
    if row["locked"]:
        return "此项已被管理员锁定"
    if row["tier"] == "read_only" or row.get("override"):
        return "此项由部署环境管理"
    if not writable:
        return "配置文件当前不可写"

    action = "修改并保存"
    confirm = needs_confirmation([key])
    if model and field == "type":
        return "模型后端类型固定为模型 API"
    if model and field in {"provider", "preset"}:
        if section.get("url_env"):
            return "服务地址由部署环境提供，页面中的常用服务商已锁定"
        action = "选择「常用服务商」后点「测试并使用」"
        confirm = True
    elif model and field in {"model", "url"}:
        action = "修改后点「测试并使用」"
        confirm = True
    elif page in {"media", "downloader"} and kind in {"plex", "qbittorrent", "tmm", "tmdb", "resource_source"} and not data.get(kind):
        action = "填写连接信息后点「保存」"
        confirm = True
    elif row["credential"]:
        if section.get(field.removesuffix("_file") + "_env"):
            return ENVIRONMENT_VALUE
        if page not in {"models", "media", "downloader"}:
            return "此凭据由部署环境管理"
        action = "更换密钥后点「测试并使用」" if model else "更换凭据后点「保存」"
    elif key == "library.libraries":
        action = "选择对应媒体库的 Plex 分区后点「保存媒体库」"
    elif page == "storage" and (kind in {"library", "recognition", "anidb"} or key in {"tmdb.language", "mount_markers.library"}):
        action = "修改后点「保存媒体库」"
    elif kind in {"sources", "mount_markers"}:
        action = "修改后点「保存下载目录」"
    note = f"在 设置 → {SETTINGS_PAGES[page]} 中{action}"
    return note + "，保存时需验证管理员密码" if confirm else note


def field_location(field):
    return setting_page(field), setting_label(field)


def explain_health(row, cli="mediaagent", space=None):
    """Attach the same diagnosis, settings location and shell-safe commands for both interfaces."""
    def command(*args):
        return cli + " " + shlex.join(args)

    def show_views(service):
        if space:
            for mount in space.mounts:
                if mount.service == service:
                    for key in ("path", "visible"):
                        view = display(("pathspace", "storages", mount.storage, "views", service, key))
                        if view != field:
                            commands.append(command("config", "show", view))

    code, advice = row["code"], row["advice"]
    field = row["settings"]["field"]
    page, breadcrumb = field_location(field)
    commands = [command("config", "show", field)]
    example = HEALTH_MESSAGES["examplePath"]
    note = HEALTH_MESSAGES["cliNotes"].get(advice)
    if advice in {"deployment_pathspace", "separate_pathspace_root"}:
        breadcrumb = breadcrumb.rpartition(" → ")[0] + " → " + HEALTH_MESSAGES["deploymentSection"]
    if code == "qbittorrent_path":
        instance = row["instance"]
        subject = f"{instance} · {row['remote']}" if row.get("remote") else instance
        if advice == "deployment_pathspace":
            show_views("qbit." + instance)
        else:
            prefix, _, label = breadcrumb.rpartition(" → ")
            breadcrumb = f"{prefix} → {instance} → {label}"
        check = HEALTH_MESSAGES["checks"][row["evidence"]]
        commands.append(command("services", "detect-paths", "qbittorrent." + instance, "--folders"))
        if advice == "configure_mapping" and row.get("remote"):
            commands.append(command("services", "adopt-download-folder", example, "--instance=" + instance,
                                    "--remote", row["remote"]))
        elif advice == "merge_duplicate_mappings":
            commands.append(command("config", "set", field, HEALTH_MESSAGES["mappingPlaceholder"]))
    else:
        subject = row["source"] + (" → " + row["library"] if row["library"] else "")
        check = HEALTH_MESSAGES["checks"][code]
        if code == "hardlink_cross_mount":
            commands.append(command("config", "set", "library.link_mode", "symlink"))
        elif code == "plex_unreachable_source":
            commands.append(command("config", "show", "path_evidence.mounts"))
            show_views("plex")
            commands.append(command("services", "detect-paths", "plex"))
        elif advice == "separate_download_directory":
            commands.append(command("config", "set", field, json.dumps(example, ensure_ascii=False)))
    return {**row, **check, "subject_text": subject, "impact": check["impact"].format(**row),
            "fix": HEALTH_MESSAGES["fixes"][advice],
            "settings": {"page": page, "field": field, "label": SETTINGS_PAGES[page], "breadcrumb": breadcrumb},
            "commands": commands, "cli_note": note}


LINK_MODE_PAGE, LINK_MODE_LOCATION = field_location("library.link_mode")
MAPPINGS_PAGE, MAPPINGS_LOCATION = field_location("qbittorrent.*.mappings")
FIELD_LOCATIONS = {"hardlink_cross_mount": LINK_MODE_LOCATION, "qbittorrent_file_missing": MAPPINGS_LOCATION}
STORAGE_LAYOUT = {"panel": "storage_layout", "label": TASK_MESSAGES["storageLayout"],
                  "url": "https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.md#推荐的存储布局"}
SYMLINK_CAUSE = TASK_MESSAGES["linkAccess"]
NO_MODEL_QUESTION = "没有设置识别用的模型，只能按文件名识别。"
# HardlinkCrossMount stores its message, not its code, when it blocks a job at review.
HARDLINK_MARK = "硬链接要求源文件和媒体库在同一个挂载中"

PAGE_MESSAGES = {
    "reopen": "请重新打开设置页。",
    "language": "请输入语言代码，例如 en-US。",
    "fields": "请检查此页的设置字段。",
    "revision": "配置已更改，请重新加载并核对后再保存。",
    "plex_libraries": "请核对 Plex 媒体库。",
    "downloader_connection": "下载器连接已更改，请保存连接后重新检测路径映射。",
    "plex_connection": "Plex 连接已更改，请保存连接后重新检测路径。",
    "credentials": "请检查服务凭据。",
    "credential_owner": "请核对服务名称和凭据。",
    "all_credentials": "请填写此服务的全部凭据。",
    "model": "请先设置对话模型。",
    "storage_form": "请提供需要核验的存储路径和标记。",
    "storage_keys": "存储表单只接受下载目录、媒体库路径、挂载标记和语言设置。",
    "storage_value": "无效的存储字段。",
    "address": "请先填写服务地址。",
    "detect_path": "请重新检测 Plex 路径。",
    "review_path": "请重新核对 Plex 检测结果。",
    "manual_path": "请核对手动填写的路径和检测结果。",
    "empty": "没有需要保存的修改。",
}

STATUS_TEXT = {
    "NEEDS_APPROVAL": "待审批", "NEEDS_INPUT": "需要你确认", "READY": "排队中", "RUNNING": "正在整理",
    "WAITING_EVENT": "等待中", "DRY_RUN": "演练完成", "COMPLETED": "已完成", "FAILED": "失败", "CANCELLED": "已取消",
}
WAITING_TEXT = {"tmm_pending": "等待 TMM 刮削", "plex_pending": "等待 Plex 刷新"}
WAITING_STEPS = {"download", "download_wait", "added_wait"}

# code: (what happened, likely causes, how to fix, settings page, settings field)
PROBLEMS = SETTINGS_CATALOG["jobExplanations"]
UNKNOWN = PROBLEMS["unknown"]

# Why a filename-rule match still needs the operator's confirmation.
RISKS = {
    "verification_required": "设置要求每个按文件名识别的结果都经你确认",
    "specials_numbering": "这是特别篇（第 0 季），编号常与正片不同",
    "alternate_numbering": "TMDB 还记录了这部剧的其他集数编排，文件名里的集号可能对应另一种编排",
    "collection_context": "同一批里还有文件需要确认，这一集要和整批一起核对",
    "rule_error": "按文件名找到的影片没有通过 TMDB 核对",
    "metadata_language": TASK_MESSAGES["languageMismatch"],
}
MODEL_ERRORS = {"decision_budget", "invalid_decision", "invalid_response", "auth_failed", "model_not_found",
                "no_tool_call", "no_tool_support", "backend_unavailable", "backend_waiting"}
SYMLINK_CODES = {"tmm_data_source", "tmm_missing_metadata", "scrape_failed", "scrape_unresolved", "tmm_path", "plex_pending"}


def status_text(status, step=None, error=None):
    if status == "NEEDS_INPUT" and step == "verify":
        return "还差一步"
    if status == "WAITING_EVENT":
        if error in WAITING_TEXT:
            return WAITING_TEXT[error]
        if step in WAITING_STEPS:
            return "等待下载完成"
        return "稍后自动重试" if error else STATUS_TEXT[status]
    return STATUS_TEXT.get(status, "状态未知")


def setting_field(code, instance=None):
    if code in {"unmapped_download", "qbittorrent_file_missing"} and isinstance(instance, str) and instance:
        return display(("qbittorrent", instance, "mappings"))
    return PROBLEMS.get(code, UNKNOWN)[4]


def explain(code, *, detail=None, symlink=False, instance=None, reported_path=None):
    """The three-part explanation of one code. Unknown codes get a generic sentence."""
    what, causes, fix, page, _ = PROBLEMS.get(code, UNKNOWN)
    if code == "qbittorrent_file_missing" and isinstance(reported_path, str) and reported_path:
        what = f"qBittorrent 报告文件位于 {reported_path}，MediaAgent 在对应目录中未找到。"
    fix = fix.replace("{linkMode}", LINK_MODE_LOCATION).replace("{mappings}", MAPPINGS_LOCATION)
    if page:
        fix = fix.replace("{page}", SETTINGS_PAGES[page])
    result = {"code": code, "what": what, "causes": list(causes), "fix": fix}
    if page:
        result["settings"] = {"page": page, "label": SETTINGS_PAGES[page],
                              **({"field": field} if (field := setting_field(code, instance)) else {})}
    if code in FIELD_LOCATIONS:
        result["settings"]["breadcrumb"] = FIELD_LOCATIONS[code]
        return result  # These diagnostics have structured fields. Keep the raw message in technical details.
    if symlink and code in SYMLINK_CODES:
        result["causes"].insert(0, SYMLINK_CAUSE)
        result["docs"] = dict(STORAGE_LAYOUT)
    if isinstance(detail, str):
        # Questions often open with the same sentence as the summary; keep only what adds to it.
        detail = detail.strip()
        detail = detail[len(what):].strip() if detail.startswith(what) else detail
        if detail and re.search(r"[一-鿿]", detail):
            result["detail"] = detail[:1000]
    return result


def risk_text(risks):
    texts = [RISKS[code] for code in risks if code in RISKS]
    return "；".join(texts) if texts else "文件名规则无法单独确认"


def hint_question(hints, refs):
    """A Chinese question naming each file the filename rules could not verify and why."""
    return "请确认以下文件的识别结果：" + "；".join(
        f"{Path(refs[index]['path']).name}（{risk_text(hint['risks'])}）" for index, hint in sorted(hints.items())) + "。"


def unresolved_question(refs, indices):
    names = "、".join(Path(refs[index]["path"]).name for index in sorted(indices)[:5])
    more = f" 等 {len(indices)} 个文件" if len(indices) > 5 else ""
    return f"还不确定这些文件是哪部影片或哪一集：{names}{more}。请逐个确认识别结果。"


def work_title(item):
    """沙丘 Dune (2021) from a plan item or identity record."""
    if not isinstance(item, dict) or not isinstance(item.get("title"), str) or not item["title"]:
        return None
    aliases = item.get("aliases") or []
    original = aliases[0] if aliases and isinstance(aliases[0], str) else None
    name = item["title"] + (" " + original if original and original != item["title"] else "")
    return name + (f" ({item['year']})" if item.get("year") else "")


def file_title(item, path):
    title = work_title(item) or Path(path).name
    if item and item.get("season") is not None and item.get("episodes"):
        episodes = "-".join(str(n) for n in item["episodes"])
        title += f" · S{item['season']}E{episodes}"
    if item and item.get("edition"):
        title += f" · {item['edition']}"
    return title


def job_title(job, plan=None, decision=None):
    """Download name or recognised title for a job; never the internal goal identifier."""
    works = []
    for item in (plan or {}).get("items", []):
        title = work_title(item)
        if title and title not in works:
            works.append(title)
    if not works:
        for hint in ((decision or {}).get("rule_hints") or {}).values():
            title = work_title(hint.get("rule_guess")) if isinstance(hint, dict) and isinstance(hint.get("rule_guess"), dict) \
                and hint["rule_guess"].get("tmdb_id") else None
            if title and title not in works:
                works.append(title)
    if works:
        return works[0] + (f" 等 {len(works)} 部" if len(works) > 1 else "")
    body = job.get("body") or {}
    download = job.get("download_name") or (body.get("download") or {}).get("name")
    if isinstance(download, str) and download.strip():
        return download.strip()
    goal = job.get("goal")
    if isinstance(goal, str) and goal.strip() and goal != "organize_and_scrape":
        return goal.strip()[:120]
    files = body.get("files") or []
    first = job.get("first_file") or (files[0].get("path") if files and isinstance(files[0], dict) else None)
    if isinstance(first, str) and first:
        count = job.get("file_count") or len(files)
        return Path(first).name + (f" 等 {count} 个文件" if count and count > 1 else "")
    return "整理任务"


def recognition_explanation(code):
    result = explain("recognition_failed")
    if code in MODEL_ERRORS or code in {"remote_unavailable", "remote_quota"}:
        result["causes"] = list(PROBLEMS[code][1])
    return result


def recognition_failed(job):
    return (job.get("step") == "plan" and (job.get("error") in MODEL_ERRORS
            or (job.get("status") in {"FAILED", "WAITING_EVENT"} and job.get("error") in
                {"remote_quota", "remote_unavailable", "remote_error", "invalid_mapping"})
            or (job.get("error_details") or {}).get("recognition_failed")))


def job_problem(job, plan=None, decision=None, link_mode=None):
    """Explain the job's error, hint or open question, or None when there is nothing to explain."""
    error, status, step = job.get("error"), job.get("status"), job.get("step")
    details = job.get("error_details") or {}
    if not error and status not in {"NEEDS_INPUT", "FAILED"}:
        return None
    codes = {code.value for code in ErrorCode}
    if recognition_failed(job):
        return recognition_explanation(error)
    elif details.get("hint") in PROBLEMS:
        code = details["hint"]
    elif error in codes:
        code = error
    elif step == "scrape" and status in {"NEEDS_INPUT", "FAILED"}:
        code = "scrape_failed"
    elif isinstance(error, str) and HARDLINK_MARK in error:
        code = "hardlink_cross_mount"
    elif status == "NEEDS_INPUT" and step == "plan" and (decision or {}).get("question_code") in PROBLEMS:
        code = decision["question_code"]
    elif status == "NEEDS_INPUT" and step == "plan" and decision and error and error == decision.get("question"):
        code = "needs_recognition"
    else:
        code = "needs_input" if status == "NEEDS_INPUT" else "unknown"
    items = (plan or {}).get("items") or []
    symlink = any(item.get("mode") == "symlink" for item in items) if items else link_mode == "symlink"
    instance = job.get("download_instance") or ((job.get("body") or {}).get("download") or {}).get("instance")
    return explain(code, symlink=symlink, instance=instance, reported_path=details.get("reported_path"))


def failure_explanation(exc):
    if (exc.details or {}).get("recognition_failed") or exc.code in MODEL_ERRORS:
        return {"explanation": recognition_explanation(exc.code)}
    if exc.code in FIELD_LOCATIONS:
        diagnostic = exc.details or {}
        return {"explanation": explain(exc.code, instance=diagnostic.get("instance"),
                                       reported_path=diagnostic.get("reported_path"))}
    return {}


def review_notes(decision):
    """Chinese note per file index for files whose recognition the operator must confirm."""
    notes = {}
    for index, hint in ((decision or {}).get("rule_hints") or {}).items():
        if isinstance(hint, dict):
            notes[str(index)] = risk_text(hint.get("risks") or [])
    return notes
