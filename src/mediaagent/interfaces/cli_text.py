"""CLI messages. Numbered entries carry singular and plural English forms."""

from ..i18n import language


MESSAGES = {
    # Arguments and help
    "usage": ("用法", "usage"),
    "positionals": ("位置参数", "positional arguments"),
    "options": ("选项", "options"),
    "help": ("显示帮助并退出", "show this help message and exit"),
    "parser_error": ("{command} 参数错误，{error}", "{command}: error: {error}"),
    "argument": ("参数 {name}，{message}", "argument {name}: {message}"),
    "required": ("缺少必填参数 {detail}", "the following arguments are required: {detail}"),
    "choose_one": ("请指定其中一项 {detail}", "one of the arguments {detail} is required"),
    "unknown_argument": ("无法识别的参数 {detail}", "unrecognized arguments: {detail}"),
    "invalid_choice": ("无效选项 {detail}，可选值为 {choices}", "invalid choice: {detail} (choose from {choices})"),
    "conflict": ("不能与参数 {detail} 同用", "not allowed with argument {detail}"),
    "value_required": ("需要一个值", "expected one argument"),
    "values_required": ("需要 {count} 个值", "expected {count} arguments"),
    "at_least_one": ("需要至少一个值", "expected at least one argument"),
    "invalid_value": ("无效的 {kind} 值 {detail}", "invalid {kind} value: {detail}"),
    "unexpected": ("无需提供值 {detail}", "ignored explicit argument {detail}"),
    "ambiguous": ("选项 {option} 不明确，可能是 {choices}", "ambiguous option: {option} could match {choices}"),
    "config_help": ("选择配置文件", "Use this configuration file"),
    "impact_help": ("确认本次保存将使已核对的待批准计划失效", "Confirm that saving will invalidate reviewed plans awaiting approval"),
    "item_help": ("已整理视频在媒体库中的相对路径", "Path of an organized video relative to the library"),
    "path_help": ("MediaAgent 中的待整理文件夹", "Source folder as seen by MediaAgent"),
    "instance_help": ("已连接的 qBittorrent 名称", "Name of a connected qBittorrent instance"),
    "remote_help": (
        "qBittorrent 中的保存位置，与 --instance 一起使用",
        "Save path as seen by qBittorrent. Use with --instance"),
    "folders_help": ("同时在可选挂载目录中查找下载文件夹", "Also look for download folders in available mounts"),
    "apply_help": (
        "保存已核对的 Plex 路径或可信且无冲突的下载器映射",
        "Save verified Plex paths or reliable downloader mappings without conflicts"),
    "accept_help": ("接受按文件夹名称推测的 Plex 建议路径", "Accept the suggested Plex path based on folder names"),
    "replace_help": (
        "允许替换可疑映射，或用更长的前缀改变已有文件的解析路径",
        "Allow replacing suspect mappings or changing existing paths with a longer prefix"),
    "settings_help": ("其他公开设置", "Additional public settings"),
    "upload_help": ("上传文件以供检查", "Stage a file for inspection"),
    "deprecated": (
        "attach-subtitle 已弃用。请用 mediaagent upload。",
        "attach-subtitle is deprecated. Use mediaagent upload."),
    "digest_help": ("确认之前预览的撤回摘要", "Confirm a previously previewed rollback digest"),
    "yes_help": ("确认当前撤回预览", "Confirm the current rollback preview"),
    "plans_help": ("已核对的方案编号，按任务顺序各提供一次", "Reviewed plan ID, once per job in order"),
    "revision_help": ("已核对的版本，见 jobs show 中的 review_version", "Reviewed version (review_version from jobs show)"),
    "index_help": ("只确认此文件序号，多个文件可重复指定", "Confirm only this file index. Repeat for more files"),
    "formal_help": ("将演练方案转为待批准方案", "Prepare this preview for explicit approval"),
    "plan_help": ("已核对的方案编号", "Reviewed plan ID"),
    "preview_help": ("预览整份修正后的整理方案", "Preview the entire revised plan"),
    "token_help": (
        "保存刚刚预览的整份方案，加 --approve 确认并整理",
        "Save the complete previewed plan. Add --approve to confirm and organize"),
    "redirect_help": (
        "允许将现有凭据发送到此生效端点，多个端点请分别指定",
        "Allow sending existing credentials to this effective endpoint. Repeat for other endpoints"),
    "json_help": ("以 JSON 输出结果", "Print the capability result as JSON"),
    # Private input and validation
    "interactive": (
        "请在支持隐藏输入的交互终端中录入凭据。使用 docker compose exec 时请去掉 -T。",
        "Enter credentials in an interactive terminal that hides input. Omit -T with docker compose exec."),
    "credentials_help": (
        "在终端中隐藏输入凭据，也可通过标准输入按字段逐行提供。",
        "Enter credentials privately in a terminal or pass one field per line on standard input."),
    "private": ("私密值：", "Private value: "),
    "proposal_state": ("请核对提案状态和待填写的凭据。", "Check the proposal status and its required credentials."),
    "unsafe": ("无法安全地隐藏输入，已取消录入。", "Input cancelled because it could not be hidden safely."),
    "stdin": ("请通过终端或标准输入提供凭据。", "Provide credentials through a terminal or standard input."),
    "model_key": ("模型密钥（本地无密钥服务可留空）：", "Model API key (leave blank for a local service without a key): "),
    "optional_token": ("令牌（可留空）：", "Token (optional): "),
    "password": ("新管理员密码：", "New admin password: "),
    "confirm_password": ("确认新管理员密码：", "Confirm new admin password: "),
    "password_mismatch": ("两次输入的密码不一致。", "Passwords do not match"),
    "accept_usage": ("--accept-suggestion 需要与 plex --apply 一起使用。", "Use --accept-suggestion with plex --apply."),
    "folders_usage": ("--folders 仅用于查看下载文件夹。", "Use --folders only to inspect download folders."),
    "replace_usage": ("--replace-suspect 仅适用于下载器映射。", "Use --replace-suspect only with downloader mappings."),
    "target_usage": ("请指定 plex 或 qbittorrent.<实例名>。", "Specify plex or qbittorrent.<instance>."),
    "replace_apply": ("--replace-suspect 需要与 --apply 一起使用。", "Use --replace-suspect with --apply."),
    "toml": ("请提供 TOML 字面量或单个单词。", "Expected a TOML literal or a bare word"),
    "toml_single": ("请提供一个 TOML 字面量。", "Expected one TOML literal"),
    "review_usage": (
        "请同时提供 --plan 和 --mappings，预览时不要提交批准。",
        "Provide both --plan and --mappings. Approval is unavailable during preview."),
    "review_submit": (
        "提交预览需要 --plan 和 --mappings，不能同时使用 --preview。",
        "Submit a preview with --plan and --mappings, without --preview."),
    "plans_usage": ("按任务顺序为每个任务指定一次 --plan。", "Repeat --plan once per job, in job order"),
    "plans_duplicate": ("同一个任务不能指定两个不同的已核对方案编号。", "A job cannot have two different reviewed plan IDs"),
    "json_object": ("工具参数必须是 JSON 对象。", "Capability arguments must be a JSON object"),
    "unknown_command": ("未知命令 {command}", "Unknown command: {command}"),
    "interval": ("间隔必须大于 0 秒且不超过 86400 秒。", "Interval must be in (0, 86400] seconds"),
    "plan_empty": ("--plan 需要非空的已核对方案编号。", "--plan requires a non-empty reviewed plan ID"),
    "web_required": ("请安装 mediaagent[web]。", "Install mediaagent[web]"),
    "rollback": ("使用 --digest DIGEST 或 --yes 确认撤回预览。", "Confirm the preview with --digest DIGEST or --yes"),
    "backend_address": ("已保存后端使用配置中的地址。", "Saved backends use the configured address."),
    "model_required": ("请用 --model 指定要测试的模型。", "Use --model to specify the model to test."),
    "public_settings": ("请提供公开设置的 JSON 对象。", "Provide public settings as a JSON object."),
    "invalid_json": ("JSON 格式有误，请检查第 {line} 行第 {column} 列。", "Invalid JSON at line {line}, column {column}."),
    "missing_file": ("找不到文件 {path}", "File not found: {path}"),
    # Jobs and history
    "label": ("{label}：{value}", "{label}: {value}"),
    "list_separator": ("、", ", "),
    "details": ("{value}（{detail}）", "{value} ({detail})"),
    "empty_sessions": ("暂无会话", "No sessions"),
    "session_running": ("> {message}（进行中）", "> {message} (running)"),
    "earlier": ("查看更早的对话：--before {cursor}", "Older turns: --before {cursor}"),
    "deleted": ("已删除 {id}", "Deleted {id}"),
    "what": ("发生了什么：{what}", "What happened: {what}"),
    "causes": ("可能的原因：", "Possible causes:"),
    "missing_model": (
        "在 设置 → AI 助手 添加识别用的模型，然后运行 {command} 重新识别。",
        "Add a recognition model in Settings → AI assistant, then run {command} to identify the files again."),
    "settings_link": ("去设置：{location}", "Open settings: {location}"),
    "settings_page": ("设置 → {page}", "Settings → {page}"),
    "reference": ("参考：{label} {url}", "See {label} {url}"),
    "pending": ("待处理", "Pending"),
    "proposal": ("配置提案  {key}  {command}", "Settings proposal  {key}  {command}"),
    "goal": ("目标提案  {objective}  {command}", "Goal proposal  {objective}  {command}"),
    "remaining": (
        "还有 {count} 条待处理事项，请在网页「待确认」中查看。",
        "See {count} more item in Needs review in the WebUI.",
        "See {count} more items in Needs review in the WebUI."),
    "empty": ("暂无条目", "No items"),
    "recent": ("最近完成", "Recently completed"),
    "organized_at": ("整理时间：{at}", "Organized at {at}"),
    "health": ("健康检查", "Health check"),
    "no_jobs": ("没有任务", "No jobs"),
    "job_status": ("状态：{status}", "Status: {status}"),
    "job_manual": ("本任务单独指定：整理前先审批", "This job requires approval before organizing."),
    "retry": ("重新核验：{command}", "Verify again: {command}"),
    "tmm_folders": ("发给 TMM 的文件夹：", "Folders sent to TMM:"),
    "technical": ("技术详情：", "Technical details:"),
    "no_audit": ("暂无审计记录", "No audit events"),
    "skip": ("跳过 {source}", "Skip {source}"),
    "deferred": ("待核对 {source}", "Needs review  {source}"),
    "invalid_plan": ("可以先保存识别结果，当前不能执行整理。", "Identification results can be saved, but this plan cannot run yet."),
    # Setup and settings
    "start_guide": ("开始引导（新安装会暂缓首次同步）", "Start setup (pauses the first sync on a new installation)"),
    "reviewed": ("已核对服务", "Confirm reviewed services"),
    "skip_remaining": ("跳过其余服务", "Skip remaining services"),
    "finish_guide": ("使用当前设置完成引导", "Finish setup with current settings"),
    "continue": ("继续", "Continue"),
    "continue_message": ("继续。", "Continue."),
    "session": ("会话 {id}", "Session {id}"),
    "setup_step": ("首次设置第 {step} 步", "Initial setup, step {step}"),
    "setup_done": ("首次设置已完成", "Initial setup complete"),
    "review_changed": (
        "当前设置与这轮回复不一致，请继续会话，重新核对。",
        "Settings have changed since this reply. Continue the conversation to review them again."),
    "no_changes": ("暂无变更", "No changes"),
    "warning": ("警告：{message}", "Warning: {message}"),
    "writable": ("可写", "writable"),
    "read_only": ("只读", "read-only"),
    "route": ("对话路由", "chat route"),
    "default": ("默认后端", "default backend"),
    "only_backend": ("唯一后端", "only backend"),
    "chat_choice": ("对话模型：{name}（{source}）", "Chat model: {name} ({source})"),
    "chat_missing": ("对话模型：待选择", "Chat model: not selected"),
    "verified": ("已确认", "confirmed"),
    "not_verified": (
        "未验证，扫描所有数据源；可用 services confirm-tmm-path 验证",
        "Unverified. All sources will be scanned. Run services confirm-tmm-path to verify."),
    "supplied": ("由 {name} 提供", "Provided by {name}"),
    "chat_default": ("对话默认值 {value}", "chat default {value}"),
    # Services and paths
    "offline": ("待整理文件夹 {name} 离线，请重新挂载后再检查。", "Source folder {name} is offline. Remount it and check again."),
    "resources": ("资源源", "Resource source"),
    "failed": ("连接失败", "Connection failed"),
    "incomplete": ("检查未完成", "Check incomplete"),
    "login": ("找到了，需要登录", "Found. Sign in to connect"),
    "choose_address": ("请选择服务地址", "Select a service address"),
    "connected": ("已连接", "Connected"),
    "libraries": ("{count} 个媒体库", "{count} library", "{count} libraries"),
    "not_configured": ("尚未设置", "Not configured"),
    "not_found": ("没找到", "Not found"),
    "scan_all": ("已恢复扫描所有数据源。", "Scanning all sources again."),
    "source_confirmed": ("已确认数据源路径。", "Source path confirmed."),
    "submitted": ("提交的文件夹：{folder}", "Submitted folder: {folder}"),
    "show": ("剧集", "TV shows"),
    "movie": ("电影", "Movies"),
    "plex_sensitive_location": (
        "路径未核对。Plex 返回的目录含访问令牌，已排除该路径。",
        "Path unverified. A folder returned by Plex contained an access token and was excluded."),
    "plex_missing_sections": ("路径未核对。请选择可访问的 Plex 媒体库。", "Path unverified. Select an accessible Plex library."),
    "plex_matched": (
        "已用 {count} 个 Plex 已收录的文件确认路径对应关系。每次整理任务都会再次核对 Plex 是否已收录本次整理的文件。",
        "Path verified using {count} file indexed by Plex. Each job checks that Plex indexed the organized files.",
        "Path verified using {count} files indexed by Plex. Each job checks that Plex indexed the organized files."),
    "plex_conflict": (
        "已匹配的文件对应多个 Plex 媒体库根目录，请按示例核对分区挂载。",
        "Matched files point to multiple Plex roots. Check the section mounts against the examples."),
    "plex_not_indexed": (
        "Plex 尚未收录 MediaAgent 整理的文件。请先整理一个条目后重新检测，或手动填写路径。",
        "Plex has not indexed any files organized by MediaAgent. Organize one item and check again, or enter the path manually."),
    "plex_no_items": ("所选 Plex 媒体库还没有已收录的条目。", "The selected Plex libraries have no indexed items yet."),
    "plex_limit": ("检测结果不完整，路径未核对。", "Check incomplete. The path remains unverified."),
    "plex_no_library": ("未核对：请先设置 MediaAgent 媒体库。", "Path unverified. Set up a MediaAgent library first."),
    "plex_storage_unavailable": (
        "检测结果不完整：无法读取本地媒体库，路径未核对。",
        "Check incomplete. The local library could not be read and the path remains unverified."),
    "plex_pathspace_incomplete": (
        "路径未核对。PathSpace 的 Plex 视图未覆盖媒体库根目录，请核对挂载配置。",
        "Path unverified. The PathSpace view for Plex does not cover the library root. Check your mounts."),
    "plex_pathspace": (
        "Plex 路径由 PathSpace 提供，无需设置 visible_root。",
        "PathSpace supplies the Plex path. No visible_root setting is needed."),
    "plex_timeout": ("读取超时，检测结果不完整。", "The read timed out. Results are incomplete."),
    "plex_example": ("{visible_root}（示例：{example}）", "{visible_root} (example: {example})"),
    "plex_suggestion": (
        "建议路径：Plex 看到 {visible_root} → MediaAgent 看到 {library}（第一次整理后自动确认）",
        "Suggested path: Plex sees {visible_root} → MediaAgent sees {library} (verified automatically after the first job)"),
    "plex_apply": (
        "核对后可用 --apply --accept-suggestion 保存。",
        "After checking the path, save it with --apply --accept-suggestion."),
    "plex_empty": (
        "没有找到对应的文件夹。请在网页「高级」中手动填写路径。",
        "No matching folder found. Enter the path under Advanced in the WebUI."),
    "plex_same": ("路径相同，无需设置 visible_root：{root}", "Paths match. No visible_root needed: {root}"),
    "plex_root": ("建议的 visible_root：{root}", "Suggested visible_root: {root}"),
    "plex_saved": ("已保存。", "Saved."),
    "unchanged": ("配置未更改。", "Configuration unchanged."),
    # Downloader mappings
    "mapping_pathspace": (
        "PathSpace 已接管此实例的路径，映射表不会生效",
        "PathSpace handles paths for this instance. Mappings have no effect."),
    "mapping_conflict": ("路径证据有冲突", "Conflicting path evidence"),
    "mapping_low_confidence": ("置信度低", "Low confidence"),
    "mapping_matches_current": ("与现有映射一致", "Matches the existing mapping"),
    "mapping_overrides_current": (
        "将改变现有文件的解析路径，需要 --replace-suspect",
        "Would change resolved paths for existing files. Requires --replace-suspect"),
    "mapping_current_suspect": (
        "现有映射可能有误，替换需要 --replace-suspect",
        "Existing mapping may be incorrect. Replacing it requires --replace-suspect"),
    "mapping_mapping_limit": ("已达到 32 条映射上限", "Limit of 32 mappings reached"),
    "mapping_incomplete": ("检测结果不完整。", "Check incomplete."),
    "unverified_roots": ("无法核对的下载源：{roots}", "Unverified download sources: {roots}"),
    "mapping_no_completed_torrents": (
        "暂无已完成的种子，请先完成一个下载或手动填写映射。",
        "No completed torrents. Finish a download or enter a mapping manually."),
    "mapping_unverified_roots": (
        "部分下载源无法核对，暂时无法确定映射。",
        "Some download sources could not be verified. Mappings are still uncertain."),
    "mapping_no_matches": (
        "在下载源中没有找到匹配的文件，可手动填写映射。",
        "No matching files in the download sources. Enter a mapping manually."),
    "mapping_time_budget": ("检测已超时，可重试或手动填写映射。", "The check timed out. Retry or enter a mapping manually."),
    "status_missing": ("缺少映射", "Missing mapping"),
    "status_overrides_current": ("将改变现有文件的解析路径", "Would change resolved paths for existing files"),
    "status_current_suspect": ("现有映射可能有误", "Existing mapping may be incorrect"),
    "high_confidence": ("可信", "High confidence"),
    "low_confidence": ("低置信度", "Low confidence"),
    "matched": ("{count} 个文件匹配", "{count} matched file", "{count} matched files"),
    "qualifying": (
        "其中 {count} 个视频计入置信度",
        "{count} video counted toward confidence",
        "{count} videos counted toward confidence"),
    "mapping_result": (
        "{remote} → {source} · {matched}，{qualifying} · {confidence} · {status}",
        "{remote} → {source} · {matched}, {qualifying} · {confidence} · {status}"),
    "mapping_saved": ("已保存 {remote} → {source}", "Saved {remote} → {source}"),
    "mapping_skipped": ("已跳过 {remote} → {source}（{reason}）", "Skipped {remote} → {source} ({reason})"),
    # Model usage
    "unknown_price": ("含未知价格", "Includes unknown prices"),
    "unknown_tokens": ("用量不全", "Incomplete usage"),
    "period": ("{since} 至 {until}（UTC，美元）", "{since} to {until} (UTC, USD)"),
    "group": (
        "分组  调用  失败  输入 token  输出 token  估算费用",
        "Group  Calls  Failed  Input tokens  Output tokens  Estimated cost"),
    "unknown": ("未知", "Unknown"),
    "totals": ("合计 {total}  今日 {today}  本月 {month}", "Total {total}  Today {today}  This month {month}"),
}


def text(message_id, **values):
    forms = MESSAGES[message_id]
    if language() == "zh":
        template = forms[0]
    else:
        template = forms[2] if len(forms) == 3 and values["count"] != 1 else forms[1]
    return template.format(**values)
