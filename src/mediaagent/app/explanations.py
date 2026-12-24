"""Plain-language explanations of job states, error codes and recognition hints.

The WebUI and the CLI's human output show the same texts: each problem says what happened, the likely
causes and how to fix it, and names the settings page and field when the fix is a setting. Codes stay in the
JSON records; these texts are only added beside them.
"""

import json
import shlex
from pathlib import Path

from ..i18n import CatalogSection, language, msg, use_language
from ..config.catalog import SETTINGS_CATALOG, display, key_parts, lookup, setting_label, setting_page
from ..config.file_service import needs_confirmation
from ..errors import ErrorCode

# The settings UI imports the same labels and field-to-page sections from this catalog.
TASK_MESSAGES = CatalogSection("taskMessages")
HEALTH_MESSAGES = CatalogSection("healthMessages")
SETTINGS_PAGES = CatalogSection("settingsPages")
HOST_ACCESS = CatalogSection("hostAccess")


def _filter_source(rule, reason):
    if plugin := rule.get("plugin"):
        return msg("plugin_ignore_reason", name=plugin["name"], reason=reason)
    return reason


def ignore_rule_text(rule):
    """Render the evidence saved with this file, irrespective of today's rules."""
    labels = SETTINGS_CATALOG["ignoreRules"]
    if not rule:
        return labels["keep"]
    template = labels.get(rule.get("kind"), labels["other"])
    return _filter_source(rule, template.format(matched=rule.get("matched", "")))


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
            return msg("set_environment")
        return msg("edit_environment")
    if field in {"model", "url"} and section.get(field + "_env"):
        return msg("environment_value")
    if row["locked"]:
        return msg("admin_locked")
    if row["tier"] == "read_only" or row.get("override"):
        return msg("deployment_managed")
    if not writable:
        return msg("read_only_config")

    action = msg("edit_save")
    confirm = needs_confirmation([key])
    if model and field == "type":
        return msg("fixed_backend")
    if model and field in {"provider", "preset"}:
        if section.get("url_env"):
            return msg("provider_locked")
        action = msg("select_provider")
        confirm = True
    elif model and field in {"model", "url"}:
        action = msg("test_model")
        confirm = True
    elif page in {"media", "downloader"} and kind in {"plex", "qbittorrent", "tmm", "tmdb", "resource_source"} and not data.get(kind):
        action = msg("add_connection")
        confirm = True
    elif row["credential"]:
        if section.get(field.removesuffix("_file") + "_env"):
            return msg("environment_value")
        if page not in {"models", "media", "downloader"}:
            return msg("deployment_credential")
        action = msg("change_model_key") if model else msg("change_credentials")
    elif key == "library.libraries":
        action = msg("choose_plex")
    elif page == "storage" and (kind in {"library", "recognition", "anidb"} or key in {"tmdb.language", "mount_markers.library"}):
        action = msg("save_libraries")
    elif kind in {"sources", "mount_markers"}:
        action = msg("save_download_folder")
    note = msg("settings_action", page=SETTINGS_PAGES[page], action=action)
    return note + msg("password_to_save") if confirm else note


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


FIELD_LOCATIONS = {"hardlink_cross_mount": "library.link_mode",
                   "qbittorrent_file_missing": "qbittorrent.*.mappings"}
PAGE_MESSAGES = CatalogSection("pageMessages")

STATUS_TEXT = CatalogSection("jobStatus")
WAITING_TEXT = CatalogSection("waitingStatus")
WAITING_STEPS = {"download", "download_wait", "added_wait"}

# code: (what happened, likely causes, how to fix, settings page, settings field)
PROBLEMS = CatalogSection("jobExplanations")

# Why a filename-rule match still needs the operator's confirmation.
RISKS = CatalogSection("recognitionRisks")
MODEL_ERRORS = {"decision_budget", "invalid_decision", "invalid_response", "auth_failed", "model_not_found",
                "no_tool_call", "no_tool_support", "backend_unavailable", "backend_waiting"}
SYMLINK_CODES = {"tmm_data_source", "tmm_missing_metadata", "scrape_failed", "scrape_unresolved", "tmm_path", "plex_pending"}


def step_note(note):
    """Localize stored step reasons, including the fixed notes used by earlier workers."""
    if isinstance(note, str):
        for code in ("no_tmm", "no_plex_refresh", "no_plex_verify", "unscraped"):
            with use_language("zh"):
                original = step_note({"code": code})
            if original == note:
                return step_note({"code": code})
        return note
    if not isinstance(note, dict):
        return ""
    code = note.get("code")
    if code in ("no_tmm", "metadata_off", "no_plex_refresh", "no_plex_verify"):
        return msg(code)
    if code == "unscraped":
        return TASK_MESSAGES["unscraped"]
    if code == "plex_skipped" and note.get("action") in ("refresh", "verify"):
        names = [msg(kind + "_library") if kind in ("movie", "tv") else kind
                 for kind in note.get("libraries") or () if isinstance(kind, str)]
        return msg(code, names=(", " if language() == "en" else "、").join(names), action=msg(note["action"]))
    return ""


def display_job(row):
    """Return a view. Raw worker messages and model replies stay in the journal."""
    body = row["body"]
    if notes := body.get("step_notes"):
        body = {**body, "step_notes": {key: step_note(value) for key, value in notes.items()}}
        row = {**row, "body": body}
    decision = row.get("decision") or {}
    if decision.get("question_code") == "no_recognition_model":
        refs = body.get("files") or []
        indices = decision.get("backend_indices") or []
        hints = {int(i): hint for i, hint in (decision.get("rule_hints") or {}).items()
                 if i.isdigit() and int(i) < len(refs) and isinstance(hint, dict) and hint.get("risks")}
        question = msg("no_model")
        if indices and all(type(i) is int and 0 <= i < len(refs) for i in indices):
            question += " " if language() == "en" else ""
            question += hint_question(hints, refs) if hints else unresolved_question(refs, indices)
        row = {**row, "decision": {**decision, "question": question}}
        if row.get("error") and row["error"] == decision.get("question"):
            row["error"] = question
    return row


def status_text(status, step=None, error=None):
    if status == "NEEDS_INPUT" and step == "verify":
        return msg("one_step_left")
    if status == "WAITING_EVENT":
        if error in WAITING_TEXT:
            return WAITING_TEXT[error]
        if step in WAITING_STEPS:
            return msg("await_download")
        return msg("retry_scheduled") if error else STATUS_TEXT[status]
    return STATUS_TEXT.get(status, msg("unknown_status"))


def setting_field(code, instance=None):
    if code in {"unmapped_download", "qbittorrent_file_missing"} and isinstance(instance, str) and instance:
        return display(("qbittorrent", instance, "mappings"))
    return PROBLEMS.get(code, PROBLEMS["unknown"])[4]


def explain(code, *, owner_job_id=None, symlink=False, instance=None, reported_path=None, client=None):
    """The three-part explanation of one code. Unknown codes get a generic sentence."""
    what, causes, fix, page, _ = PROBLEMS.get(code, PROBLEMS["unknown"])
    if code == "qbittorrent_file_missing" and isinstance(reported_path, str) and reported_path:
        name = {"transmission": "Transmission", "deluge": "Deluge"}.get(client, "qBittorrent")
        what = msg("missing_qbit_file", reported_path=reported_path, client=name)
    if code in FIELD_LOCATIONS:
        location = setting_label(FIELD_LOCATIONS[code])
        fix = fix.replace("{linkMode}", location).replace("{mappings}", location)
    if page:
        fix = fix.replace("{page}", SETTINGS_PAGES[page])
    result = {"code": code, "what": what, "causes": list(causes), "fix": fix}
    if page:
        result["settings"] = {"page": page, "label": SETTINGS_PAGES[page],
                              **({"field": field} if (field := setting_field(code, instance)) else {})}
    if code in FIELD_LOCATIONS:
        result["settings"]["breadcrumb"] = location
        return result  # These diagnostics have structured fields. Keep the raw message in technical details.
    if symlink and code in SYMLINK_CODES:
        result["causes"].insert(0, TASK_MESSAGES["linkAccess"])
        result["docs"] = {"panel": "storage_layout", "label": TASK_MESSAGES["storageLayout"],
                          "url": msg("storage_url")}
    if code == "source_owned" and owner_job_id:
        result["detail"] = TASK_MESSAGES["sourceOwned"].format(job=owner_job_id)
    return result


def risk_text(risks):
    texts = [RISKS[code] for code in risks if code in RISKS]
    return (" · " if language() == "en" else "；").join(texts) if texts else msg("rule_uncertain")


def hint_question(hints, refs):
    """Name each file the filename rules could not verify, with the reason."""
    if language() == "en":
        return msg("confirm_files") + ", ".join(
            f"{Path(refs[index]['path']).name} ({risk_text(hint['risks'])})" for index, hint in sorted(hints.items())) + "."
    return msg("confirm_files") + "；".join(
        f"{Path(refs[index]['path']).name}（{risk_text(hint['risks'])}）" for index, hint in sorted(hints.items())) + "。"


def unresolved_question(refs, indices):
    names = (", " if language() == "en" else "、").join(Path(refs[index]["path"]).name for index in sorted(indices)[:5])
    more = msg("more_files", count=len(indices)) if len(indices) > 5 else ""
    return msg("unknown_matches", names=names, more=more)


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


def correction_text(correction):
    def work(item):
        return f"{file_title(item, '')} · TMDB {item['tmdb_id']}"

    rule = correction["rule"]
    title = work({**rule, "episodes": correction.get("episodes")})
    text = msg("correction_matched", pattern=rule["pattern"], work=title)
    reason = correction.get("reason")
    if reason in {"correction_ambiguous", "correction_cache_conflict"}:
        return text + " " + msg(reason, other=work(correction["other"]))
    if reason == "correction_ignore_conflict":
        ignored = correction["ignored"]
        return text + " " + _filter_source(ignored, msg(reason, matched=ignored["matched"]))
    if reason:
        return text + " " + msg(reason)
    if correction.get("risks"):
        return text + " " + risk_text(correction["risks"])
    return text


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
        return works[0] + (msg("more_titles", count=len(works)) if len(works) > 1 else "")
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
        return Path(first).name + (msg("total_files", count=count) if count and count > 1 else "")
    return msg("organization_task")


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
    elif status == "NEEDS_INPUT" and step == "plan" and (decision or {}).get("question_code") in PROBLEMS:
        code = decision["question_code"]
    elif status == "NEEDS_INPUT" and step == "plan" and decision and error and error == decision.get("question"):
        code = "needs_recognition"
    else:
        code = "needs_input" if status == "NEEDS_INPUT" else "unknown"
    items = (plan or {}).get("items") or []
    symlink = any(item.get("mode") == "symlink" for item in items) if items else link_mode == "symlink"
    instance = job.get("download_instance") or ((job.get("body") or {}).get("download") or {}).get("instance")
    return explain(code, symlink=symlink, instance=instance, reported_path=details.get("reported_path"),
                   client=details.get("client"))


def failure_explanation(exc):
    if (exc.details or {}).get("recognition_failed") or exc.code in MODEL_ERRORS:
        return {"explanation": recognition_explanation(exc.code)}
    if exc.code in FIELD_LOCATIONS:
        diagnostic = exc.details or {}
        return {"explanation": explain(exc.code, instance=diagnostic.get("instance"),
                                       reported_path=diagnostic.get("reported_path"), client=diagnostic.get("client"))}
    return {}


def review_notes(decision):
    """Review note per file index for files whose recognition the operator must confirm."""
    notes = {}
    for index, hint in ((decision or {}).get("rule_hints") or {}).items():
        if isinstance(hint, dict):
            correction = hint.get("correction")
            if correction:
                if correction.get("reason") or correction.get("risks"):
                    notes[str(index)] = correction_text(correction)
            else:
                notes[str(index)] = risk_text(hint.get("risks") or [])
    return notes
