"""Generate the CLI and capability reference pages from the parser and the capability registry.

Run from the repository root:

  PYTHONPATH=src python scripts/gen_reference.py          write docs/reference/cli.md and capabilities.md
  PYTHONPATH=src python scripts/gen_reference.py --check  exit 1 when the files in the repository are stale
"""

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from mediaagent.capabilities import AUDIENCES  # noqa: E402
from mediaagent.interfaces.cli import build_parser  # noqa: E402
from mediaagent.app.service import REGISTRY  # noqa: E402

CLI_PAGE = "docs/reference/cli.md"
CAPABILITY_PAGE = "docs/reference/capabilities.md"
NOTICE = "<!-- 本页由 scripts/gen_reference.py 生成，请修改生成脚本。 -->"
CONFIG_ENV = "MEDIAAGENT_CONFIG"
EFFECTS = {"read": "只读", "propose": "提议", "mutate": "变更"}
AUDIENCE_ORDER = ("operator", "web", "mcp", "chat", "planner", "goal")
AUDIENCE_NOTES = {
    "operator": "本地 CLI（`mediaagent call`），所有能力都包含",
    "web": "WebUI，等于 operator 去掉内部调度和目标会话专用能力",
    "mcp": "普通 MCP 客户端（`mediaagent mcp`，stdio 或 http）",
    "chat": "聊天助手（`mediaagent chat`）",
    "planner": "识别后端，以及目标 MCP（`mediaagent mcp --transport goal-http`）",
    "goal": "绑定到已认证 harness 会话的目标 MCP（`mediaagent mcp --transport goal-http`）",
}
LONG_SCHEMA = 80

# Page text is localized here so the CLI and MCP descriptions keep their public contracts.
COMMAND_DESCRIPTIONS = {
    "apply": "执行已审阅的整理或链接转换计划。",
    "attach-subtitle": "已弃用，请改用 mediaagent upload。仍可上传支持的字幕文件或压缩包。",
    "upload": "从文件或标准输入流式上传附件，返回 uploads 引用，供聊天或 harness 检查。",
    "call": "按能力名称和 JSON 参数调用应用服务。",
    "chat": "向配置的聊天模型发送消息，可附文件或继续已有会话。请勿在消息中粘贴凭据。",
    "check": "分页检查媒体库中的符号链接是否可读。",
    "collect-mounts": "在 Docker 宿主机上收集指定容器的挂载记录。",
    "goal": "创建整理任务，或通过 `--harness` 把目标交给独立的 harness。普通整理任务省略 `--files` 或传入内容为 `[]` 的文件时，会扫描所有配置的源。要限定范围，把所选视频和字幕的引用保存为非空清单，再运行 `mediaagent goal organize_and_scrape --files /config/state/refs.json --execution dry_run`。",
    "goals": "管理交给 harness 的目标。",
    "goals approve": "批准指定目标下的一项提案。",
    "goals dispatch": "派发指定目标，省略目标 ID 时派发一个排队中的目标。",
    "goals serve": "循环派发排队中的目标。",
    "goals status": "查看目标状态、子任务和待处理事项。",
    "jobs": "查看和处理整理任务。",
    "jobs approve": "逐个批准 `NEEDS_APPROVAL` 任务。`NEEDS_INPUT` 项返回 `invalid_state`。",
    "jobs cancel": "取消指定任务。",
    "jobs list": "分页列出任务。",
    "jobs pending": "列出 `NEEDS_APPROVAL` 和 `NEEDS_INPUT` 任务。前者核对后用 `jobs approve` 批准，后者按步骤用 `jobs resume --mappings` 补充映射或修正刮削问题后用 `jobs resume` 重试。",
    "jobs resume": "继续任务，可在规划阶段提交人工映射，或批准已生成的计划。",
    "jobs status": "查看指定任务的状态、步骤、计划 ID 和识别记录。",
    "mcp": "启动普通 MCP 服务或按目标会话鉴权的 MCP 服务。",
    "web": "启动 WebUI 服务；加 `reset-password` 时在交互终端中重置管理员密码，并使所有登录会话失效。",
    "migrate": "为媒体库中已有的链接生成转换计划。",
    "notify": "按实例和种子哈希处理下载完成通知，返回对应任务。",
    "path-sample": "在文件使用方的环境中读取视频样本，生成路径、大小和内容摘要收据。",
    "plan": "根据源文件清单、文件名规则和可选的人工映射生成整理计划。",
    "private-input": "在交互终端中录入凭据，按引用名保存，成功时标准输出为空。",
    "recognize": "根据源文件清单生成整理计划，用法与 `plan` 相同。",
    "refresh": "根据计划刷新 Plex 中对应的媒体库分区。",
    "rollback": "撤回指定整理或链接转换计划已执行的改动。",
    "scan": "列出源目录中的媒体文件，可按目录分组创建任务。",
    "scrape": "检查计划中的作品元数据，按需提交 TMM 刮削。",
    "serve": "循环同步下载器、扫描已配置的目录并推进到期任务，可选择只运行一轮。",
    "show": "显示计划中的文件、目标路径和核对信息。",
    "storage": "检查源目录与媒体库的在线状态和剩余空间。",
    "sync": "同步已配置路径映射或视图的下载器，返回任务 ID 和各实例的错误。",
    "tick": "推进一轮已到期任务。",
    "validate": "核验计划并检查文件冲突，可选择扫描整个媒体库。",
    "verify": "核对 Plex 是否已收录计划中的路径和对应作品。",
}
CAPABILITY_DESCRIPTIONS = {
    "apply_plan": "执行指定的整理或链接转换计划。",
    "apply_subtitle_plan": "执行字幕计划，把已核对的字幕复制到目标视频旁。",
    "approve_goal_proposal": "批准指定目标下的一项字幕、链接转换或下载提案。",
    "approve_jobs": "逐个批准等待审批的任务，分别返回任务或错误。",
    "approve_setup": "验证并启用指定的配置提案。",
    "cancel_task": "取消指定任务。",
    "chat": "发送聊天消息，返回回复和本轮工具调用记录。",
    "get_chat_turn": "读取聊天轮次的状态、工具步骤摘要和最终回复。摘要只包含工具名、状态和可公开的对象标识。传入已读事件序号 after 可只取后续事件；较早的事件已截断时会返回 events_truncated。",
    "start_chat": "在后台开始聊天轮次，立即返回会话和轮次标识，供查询进度。重试时传入相同的 session、turn 和输入可查询原轮次。同一会话已有轮次运行或后台工作线程已满时返回 busy。",
    "check_links": "分页列出媒体库符号链接及其可读状态。",
    "compare_episode_titles": "按集 ID 对照 TMDB 两种语言记录中的标题、日期和编号。",
    "create_harness_goal": "创建交给独立 harness 的目标，并记录其执行策略。",
    "create_plan": "根据源文件引用和可选的人工映射生成整理计划。",
    "discover_subtitles": "在指定源目录查找字幕文件和字幕压缩包。",
    "dispatch_harness_goal": "向配置的 runner 派发一个排队中的目标。",
    "find_missing_episodes": "对照已拥有的集数，列出指定季已播出但缺少的集。",
    "get_episode_group": "查看某个 TMDB 剧集分组的顺序与季集编号。",
    "get_episode_groups": "列出一部剧在 TMDB 中登记的替代分组或播出顺序。",
    "get_episodes": "分页读取指定季的 TMDB 剧集记录。",
    "get_harness_goal": "查看目标、子任务进度和待处理事项。",
    "get_job_status": "查看任务状态、步骤、识别依据和警告。",
    "get_plan": "读取指定计划的内容和状态。",
    "get_setup_proposal": "查看指定配置提案及拟议变更。",
    "goal_context": "读取当前目标、允许整理的文件及执行策略。",
    "goal_propose_conversion": "为当前目标提出指定条目的链接转换计划。",
    "goal_propose_download": "按资源 ID 为当前目标提出授权下载申请并检查策略。",
    "goal_propose_organization": "为当前目标中的文件创建整理任务。",
    "goal_propose_subtitles": "为当前目标生成待批准的字幕计划。",
    "inspect_collection": "分页查看一个源目录中的文件及其文件名解析结果。",
    "inspect_download": "检查指定种子是否可归档，读取完成事件及文件清单。",
    "inspect_movie": "读取候选电影的原名、上映日期和片长，用于核对片源。",
    "inspect_paths": "查看挂载证据推导出的候选路径与建链条件。",
    "inspect_qbit_paths": "用种子文件清单抽查候选路径，返回匹配的样本数。",
    "inspect_series": "查看候选剧集的标题、季集资料和相关媒体库路径。",
    "inspect_uploads": "按内容识别附件类型，列出压缩包成员，或返回最多 2 KiB 的不可信文本预览。",
    "inspect_subtitle_inputs": "检查字幕输入，列出字幕文件或压缩包成员。",
    "library_search": "按路径关键词分页查找媒体库文件。",
    "list_downloads": "从新到旧列出种子，并附上已关联的任务 ID 和状态。",
    "list_goals": "从新到旧列出目标、整体状态及待处理事项数。",
    "list_jobs": "分页列出任务及其状态。",
    "list_pending_approvals": "分页列出等待批准或需要补充信息的任务。",
    "list_seasons": "列出指定剧集的季号、名称、集数和播出日期。",
    "list_setup_proposals": "从新到旧列出配置提案及其待批准、已生效或已被取代的状态。",
    "list_sources": "列出已配置的源标识。",
    "mapping_history": "按源和关键词查找以往确认的文件映射。",
    "migrate_links": "为媒体库已有链接生成硬链接或符号链接转换计划。",
    "notify_download": "处理指定种子的完成通知，返回对应的整理任务。",
    "probe_source_media": "读取最多四个指定源视频的时长、章节和轨道信息。",
    "probe_subtitle_tracks": "检查媒体库视频的内嵌字幕轨。",
    "propose_credential_rotation": "为已有集成生成使用新凭据引用的提案，供管理员录入、验证和批准。",
    "propose_service": "提出一项配置变更，供管理员核对和批准。",
    "propose_subtitles": "根据字幕来源、目标视频和语言生成复制计划。",
    "queue_harness_goal": "将当前聊天目标按本轮执行策略交给 harness。",
    "refresh_library": "刷新计划中涉及的 Plex 媒体库分区。",
    "resume_task": "继续任务，可补充人工映射或批准计划。",
    "rollback": "回滚指定整理或链接转换计划所作的改动。",
    "rollback_setup": "撤回指定配置提案的变更。",
    "run_worker_once": "运行一轮同步、扫描及到期任务处理，汇总结果和错误。",
    "scan": "扫描源目录，列出媒体文件或按目录创建任务。",
    "scrape_media": "核对作品元数据，按需提交 TMM 更新和刮削。",
    "search_metadata": "按标题、类型和可选年份搜索 TMDB。",
    "search_resources": "向配置的资源服务查询候选资源。",
    "setup_status": "查看存储、集成、凭据就绪状态及生效策略。",
    "storage_status": "检查各存储根目录的状态（在线、离线或未配置）和剩余空间。",
    "submit_downloads": "核验授权资源与下载策略并创建下载任务。",
    "submit_goal": "根据目标和可选的源文件清单创建整理任务。",
    "submit_organization": "使用当前聊天轮次的执行策略为指定文件创建整理任务。",
    "subtitle_inventory": "分页列出所有视频的外置字幕和缺少的语言，筛选 `missing_external` 非空项可找出缺字幕的视频。",
    "suggest_mounts": "为存储根目录建议 Compose 挂载及下载器、TMM、Plex 的样本核对步骤。",
    "sync": "轮询下载器，按下载事件创建或复用任务。",
    "tick": "执行到期任务的当前步骤。",
    "validate_plan": "核验指定计划的源、目标和已有媒体冲突。",
    "verify_library": "核对 Plex 中的收录路径与 TMDB 身份。",
    "verify_path_sample": "核对消费端路径收据与本地样本，并记录匹配证据。",
    "web_overview": "汇总自动化策略、聊天模型可用性、集成、任务和存储状态。",
}
SCHEMA_DESCRIPTIONS = {
    "Public fields for the chosen integration. For TMM use url and visible_root. The system generates credential references.":
        "所选集成的公开配置字段。TMM 使用 url 和 visible_root，凭据引用由系统生成。",
    "HTTP base URL for qBittorrent, TMM or Plex": "qBittorrent、TMM 或 Plex 的 HTTP 基础地址",
    "Absolute path or UNC path as seen by TMM or Plex": "TMM 或 Plex 看到的绝对路径或 UNC 路径",
}


def cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def code(value):
    return f"`{value}`"


def parser_without_environment():
    """Build the parser with defaults that do not depend on the caller's environment."""
    saved = os.environ.pop(CONFIG_ENV, None)
    try:
        return build_parser()
    finally:
        if saved is not None:
            os.environ[CONFIG_ENV] = saved


def subcommands(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices
    return {}


def argument_rows(parser, capability_names):
    rows = []
    for action in parser._actions:
        if isinstance(action, (argparse._HelpAction, argparse._SubParsersAction)):
            continue
        positional = not action.option_strings
        name = action.metavar or action.dest if positional else ", ".join(action.option_strings)
        if positional:
            count = {"+": "，一个或多个", "*": "，零个或多个", "?": "，可省略"}.get(action.nargs, "")
            required = "是" if action.nargs not in ("?", "*") else "否"
            kind = "位置参数" + count
        else:
            required = "是" if action.required else "否"
            if action.nargs == 0:
                kind = "开关"
            elif action.nargs == "?":
                const = "空字符串" if action.const == "" else code(action.const)
                kind = f"选项，可不带值（不带值时为{const}）"
            elif isinstance(action, argparse._AppendAction):
                kind = "选项，可重复"
            else:
                kind = "选项"
        if action.choices is not None and list(action.choices) == capability_names:
            values = "任一能力名称，见[能力参考](capabilities.md)"
        elif action.choices is not None:
            values = "、".join(code(choice) for choice in action.choices)
        elif action.type is int:
            values = "整数"
        elif action.type is float:
            values = "数字"
        else:
            values = ""
        if action.dest == "config":
            default = f"环境变量 {code(CONFIG_ENV)}，未设置时为 {code(action.default)}"
        elif action.nargs == 0 or action.default is None:
            default = ""
        else:
            default = code(action.default)
        if action.dest == "json":
            kind += "；单次查询或操作默认输出 JSON"
        rows.append((code(name), kind, required, values, default))
    return rows


def render_arguments(parser, capability_names):
    rows = argument_rows(parser, capability_names)
    if not rows:
        return ["无参数。", ""]
    lines = ["| 参数 | 形式 | 必填 | 取值 | 默认值 |", "| --- | --- | --- | --- | --- |"]
    lines += ["| " + " | ".join(cell(value) for value in row) + " |" for row in rows]
    return lines + [""]


def render_commands(parser, path, capability_names, level):
    lines = []
    for name, command in sorted(subcommands(parser).items()):
        full = [*path, name]
        lines += ["#" * level + " " + code(" ".join(full)), ""]
        lines += [COMMAND_DESCRIPTIONS[" ".join(full[1:])], ""]
        nested = subcommands(command)
        if nested:
            lines += [f"子命令：{'、'.join(code(item) for item in sorted(nested))}。", ""]
            if argument_rows(command, capability_names):
                lines += render_arguments(command, capability_names)
            lines += render_commands(command, full, capability_names, level + 1)
        else:
            lines += render_arguments(command, capability_names)
    return lines


def render_cli():
    parser = parser_without_environment()
    capability_names = REGISTRY.names()
    lines = [
        NOTICE, "",
        "# CLI 命令参考", "",
        "本页根据 `mediaagent` 的参数解析器生成。单次查询或操作通常输出 JSON。"
        "`private-input` 成功时标准输出为空。参数解析错误显示用法并以状态码 2 退出。"
        "各命令的用法说明见[入门](../README.md#入门)和[指南](../README.md#指南)。", "",
        "## 全局参数", "",
        "全局参数写在子命令之前，例如 `mediaagent --config /config/config.toml jobs list`。"
        "`--json` 可以写在任意位置。", "",
    ]
    lines += render_arguments(parser, capability_names)
    lines += ["## 命令", ""]
    lines += render_commands(parser, ["mediaagent"], capability_names, 3)
    return "\n".join(lines).rstrip() + "\n"


def type_of(schema):
    kind = schema.get("type", "任意")
    if kind == "array" and schema.get("items", {}).get("type"):
        return f"array<{schema['items']['type']}>"
    return kind


def localized_schema(value):
    if isinstance(value, list):
        return [localized_schema(item) for item in value]
    if isinstance(value, dict):
        return {key: SCHEMA_DESCRIPTIONS[item] if key == "description" else localized_schema(item)
                for key, item in value.items()}
    return value


def constraints(schema):
    rest = {key: value for key, value in schema.items() if key != "type"}
    if schema.get("type") == "array" and set(schema.get("items", {})) <= {"type"}:
        rest.pop("items", None)
    if not rest:
        return "", None
    rest = localized_schema(rest)
    text = json.dumps(rest, ensure_ascii=False, sort_keys=True)
    if len(text) > LONG_SCHEMA:
        return "结构见下方", json.dumps(rest, ensure_ascii=False, sort_keys=True, indent=2)
    return code(text), None


def render_capability(item):
    audiences = "、".join(code(name) for name in AUDIENCE_ORDER if name in item.audiences)
    lines = [f"### {code(item.name)}", "",
             f"- 副作用：{EFFECTS[item.effect]}（{code(item.effect)}）",
             f"- 受众：{audiences}",
             f"- 说明：{CAPABILITY_DESCRIPTIONS[item.name]}"]
    lines.append("")
    if not item.properties:
        return lines + ["无参数。", ""]
    lines += ["| 参数 | 类型 | 必填 | 约束 |", "| --- | --- | --- | --- |"]
    blocks = []
    for name, schema in item.properties.items():
        summary, block = constraints(schema)
        required = "是" if name in item.required else "否"
        lines.append(f"| {code(name)} | {cell(code(type_of(schema)))} | {required} | {cell(summary)} |")
        if block:
            blocks += [f"`{name}` 的结构：", "", "```json", block, "```", ""]
    return lines + [""] + blocks


def render_capabilities():
    items = [REGISTRY.capabilities[name] for name in REGISTRY.names()]
    assert set(AUDIENCE_ORDER) == AUDIENCES
    lines = [
        NOTICE, "",
        "# 能力与 MCP 工具参考", "",
        "本页由 `scripts/gen_reference.py` 根据能力注册表生成。每项能力是一个应用服务方法，"
        "参数校验、策略检查和文件操作都在服务内完成；同一能力通过不同接入方式提供给不同的受众。"
        "本地 CLI 可用 `mediaagent call 能力名 --args '{...}'` 按名称选择能力。", "",
        "## 受众", "",
        "| 受众 | 提供给 |", "| --- | --- |",
        *[f"| {code(name)} | {AUDIENCE_NOTES[name]} |" for name in AUDIENCE_ORDER], "",
        "MCP 工具名与能力名相同，参数即下表中的参数。`mediaagent mcp` 提供受众包含 `mcp` 的能力；"
        "`--transport goal-http` 向已认证的 harness 会话提供受众包含 `planner` 或 `goal` 的能力。", "",
        "`submit_organization` 和 `queue_harness_goal` 需要正在进行的聊天轮次。"
        "`goal_context` 和 `goal_propose_*` 需要有效的目标会话。直接用 CLI 调用这些能力会因缺少上下文而被拒绝。", "",
        "## 副作用", "",
        "- 只读（`read`）：只读取状态或外部信息。",
        "- 提议（`propose`）：记录计划、提案或任务，等待批准或按配置的策略执行。",
        "- 变更（`mutate`）：改动文件、外部服务或已生效的配置。", "",
        "## 总览", "",
        "| 能力 | 副作用 | " + " | ".join(AUDIENCE_ORDER) + " |",
        "| --- | --- | " + " | ".join("---" for _ in AUDIENCE_ORDER) + " |",
    ]
    for item in items:
        marks = " | ".join("✓" if name in item.audiences else "" for name in AUDIENCE_ORDER)
        lines.append(f"| [{code(item.name)}](#{item.name}) | {EFFECTS[item.effect]} | {marks} |")
    lines += ["", "## 能力", ""]
    for item in items:
        lines += render_capability(item)
    return "\n".join(lines).rstrip() + "\n"


def render():
    return {CLI_PAGE: render_cli(), CAPABILITY_PAGE: render_capabilities()}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate the CLI and capability reference pages")
    parser.add_argument("--check", action="store_true", help="Fail when a generated page differs from the repository")
    args = parser.parse_args(argv)
    stale = []
    for relative, content in render().items():
        target = ROOT / relative
        current = target.read_text(encoding="utf-8") if target.exists() else None
        if current == content:
            continue
        if args.check:
            stale.append(relative)
        else:
            target.write_text(content, encoding="utf-8")
    if stale:
        print("Stale reference pages: " + ", ".join(stale) + ". Run scripts/gen_reference.py.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
