"""Generate CLI, capability and model connection test reference documentation.

Run from the repository root:

  PYTHONPATH=src python scripts/gen_reference.py          update the reference documentation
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
from mediaagent.i18n import SUPPORTED, language, use_language  # noqa: E402
from mediaagent.interfaces.cli import build_parser  # noqa: E402
from mediaagent.app.service import REGISTRY  # noqa: E402

CLI_PAGE = "docs/reference/cli.md"
CAPABILITY_PAGE = "docs/reference/capabilities.md"
ERROR_PAGE = "docs/reference/error-codes.md"
NOTICE = "<!-- 本页由 scripts/gen_reference.py 生成，请修改生成脚本。 -->"
CONFIG_ENV = "MEDIAAGENT_CONFIG"
EFFECTS = {"read": "只读", "propose": "提议", "mutate": "变更"}
AUDIENCE_ORDER = ("operator", "web", "mcp", "chat", "planner", "goal")
AUDIENCE_NOTES = {
    "operator": "本地 CLI（`mediaagent call`），可调用标记为 operator 的能力",
    "web": "WebUI",
    "mcp": "普通 MCP 客户端（`mediaagent mcp`，stdio 或 http）",
    "chat": "聊天助手（`mediaagent chat`）",
    "planner": "识别后端，以及目标 MCP（`mediaagent mcp --transport goal-http`）",
    "goal": "绑定到已认证 harness 会话的目标 MCP（`mediaagent mcp --transport goal-http`）",
}
LONG_SCHEMA = 80

# Page text is localized here so the CLI and MCP descriptions keep their public contracts.
COMMAND_DESCRIPTIONS = {
    "library": "管理媒体库。",
    "library categories": "查看分类预设和已登记的媒体库。指定作品可试算去向。用 --save 和 --revision 保存规则。",
    "library naming": "试用电影或剧集的文件名模板，可用任务文件核对去向。用 --reset 恢复默认，保存需加 --save 和 --revision。",
    "library list": "列出媒体库、默认媒体库和例外。",
    "library add": "按名称、内容类型和文件夹添加媒体库。",
    "library rename": "重命名媒体库，并更新对它的引用。",
    "library set-folder": "更改未来整理使用的文件夹。",
    "library remove": "移除未被引用的媒体库，保留已有文件。",
    "library set-default": "设为该内容类型的默认媒体库。",
    "preview-subtitles": "核对字幕整理方案的目标状态并返回确认摘要。",
    "download-files": "先用 `mediaagent call list_downloads --args '{\"instance\":\"nas\"}'` 查找下载，"
                      "再用 `mediaagent download-files INSTANCE HASH` 分页核对文件和关联任务（最新在前）。"
                      "每页都显示整次下载中已整理、剩余和需核对的视频数。需核对的视频已计入剩余数。"
                      "核对剩余视频、配套字幕和原任务的审批方式后，按清单给出的命令同时传入 `--organize INDEX` 和 "
                      "`--review-version VERSION`，创建单独的整理任务或查看已有任务。",
    "list-uploads": "分页列出暂存附件、关联记录和身份摘要。",
    "discard-upload": "传入暂存附件路径和已核对的身份摘要，移除该附件。",
    "services": "管理服务连接。",
    "services confirm-tmm-path": "验证已保存的 TMM 路径，或通过 --movie、--tv 指定数据源。--clear 恢复扫描所有数据源。",
    "services test-scrape": "测试 TMM 能否刮削已整理的视频。--item 接受媒体库相对路径。未生成资料文件（NFO）或服务不可用时以状态码 1 退出。",
    "services detect-paths": "用 server 检测媒体库目录，或用 downloader.实例名 检测路径映射。媒体服务器按已收录文件的路径和大小核对媒体库根。加 --apply 保存可信且无冲突的建议。替换可疑映射，或用更长的前缀改变已有文件的解析路径，还需 --replace-suspect。",
    "services detect": "检测已配置的服务，并在默认地址查找本地下载器、TMM 和媒体服务器。检测不会保存配置。",
    "services adopt-download-folder": "添加 MediaAgent 可见的待整理文件夹。加 --instance 名称 --remote 下载位置可同时保存 qBittorrent 的路径对应关系。先用 services detect-paths qbittorrent.名称 --folders 查看两个程序看到的位置。",
    "services add": "选择下载器（qbittorrent、transmission、deluge）或媒体服务器（plex、jellyfin、emby）。交互输入凭据，通过连接验证后保存。免登录的 Transmission 或 qBittorrent 可加 --anonymous。--settings 接受公开字段的 JSON 对象。",
    "audit": "按时间倒序查看审计记录，使用 --limit 指定条数。记录只含操作和标识符。",
    "models": "管理模型预设、后端和连接测试。",
    "models presets": "列出预设 ID、接口、默认地址和模型列表路径。",
    "models list": "指定后端名称时使用已存密钥。使用 --preset 时按需从终端隐藏读取临时密钥，--url 可覆盖预设地址。智谱返回 not_supported，请在 models add 的 --model 参数中手填模型名称。",
    "models add": "从终端隐藏读取密钥，验证工具调用后一次保存后端及其凭据引用。Ollama 可留空密钥。",
    "models test": "用已保存的后端或预设与临时密钥测试工具调用。失败时输出诊断并以状态码 1 退出。",
    "usage": "按 UTC 日期（含两端）查看用量与美元估算费用。默认本月至今。--by model 按提供商和模型分组，--json 返回含未知价格和用量标志的明细、今日与本月汇总。",
    "sessions": "管理聊天会话，默认输出简明文本，使用 --json 输出完整结果。",
    "sessions list": "按最近活动列出会话。可按标题筛选，使用 --limit 和 --offset 分页。",
    "sessions show": "查看最近一页消息和正在运行的轮次。使用返回的 --before 游标查看更早的一页。",
    "sessions rename": "更改会话标题，最多 80 个可打印字符。",
    "sessions delete": "删除指定会话和历史。会话有运行中的轮次时无法删除。",
    "config": "查看或编辑配置，默认以简明文本显示，使用 --json 输出能力结果。",
    "config corrections": "列出记住的修正。用 `--at N --season S` 修改目标季，或用 `--remove N` 删除，均需加上列表中的 `--revision`。",
    "config ignore": "查看忽略规则。用 `--set suffix --value 花絮` 新增文件名结尾规则，加 `--at N` 替换第 N 条。用 `--remove N` 删除，`--reset` 恢复默认。加 `--preview downloads` 只试用，不保存。保存时加 `--revision REVISION` 可核对试用时的设置版本。",
    "config show": "按 TOML 键查看生效值、权限、锁定、重启标记和文件状态。省略键可查看全部。",
    "config set": "设置一个键。值使用 TOML 字面量，未加引号的普通单词按字符串处理。CLI 可设置 confirm 层的键，会提示该键敏感。网页修改敏感权限需在当前会话中重新验证管理员密码；凭据引用通过验证并更换凭据来修改。",
    "credentials": "私密录入现有服务的新凭据并验证连接。",
    "credentials set": "用于 downloader 实例、HTTP 模式的 TMM、媒体服务器 server、TMDB 或资源源。模型凭据使用 model 和后端名称。其他单实例名称为 default。终端隐藏输入，管道按字段顺序每行读取一个值。重复 --field 可只更换指定字段。验证通过后切换引用，历史可撤回。",
    "config unset": "从文件中删除指定的键，恢复其默认行为。",
    "config check": "校验文件，显示错误位置。配置无效时返回非零退出码。",
    "config history": "按时间倒序查看设置项、变更前后的值和记录编号。凭据只显示当时的设置状态。--limit 指定条数，--offset 跳过已读条目。",
    "config revert": "撤回指定历史记录。相关键已变化时返回 configuration_changed。",
    "apply": "执行已审阅的整理或链接转换方案。",
    "attach-subtitle": "已弃用，请改用 mediaagent upload。仍可上传支持的字幕文件或压缩包。",
    "upload": "从文件或标准输入流式上传附件，返回 uploads 引用，供聊天或 harness 检查。",
    "call": "按能力名称和 JSON 参数调用应用服务。用 `mediaagent call discard_setup --args '{\"proposal_id\":\"提案ID\"}'` 放弃待审或需重新创建的提案。",
    "chat": "发送消息或继续会话。用 --topic guide 询问首次设置进度，或用设置页标识提问。开始引导需单独运行输出中的 update_guide_state 命令。--field 聚焦当前页的设置，--propose 允许本轮生成一项待审提案。设置会话不能附文件。请勿在消息中粘贴凭据。",
    "check": "分页检查媒体库中的符号链接是否可读。",
    "collect-mounts": "在 Docker 宿主机上收集指定容器的挂载记录。",
    "goal": "创建整理任务，或通过 `--harness` 把目标交给独立的 harness。普通整理任务省略 `--files` 或传入内容为 `[]` 的文件时，会扫描所有配置的源。要限定范围，把所选视频和字幕的引用保存为非空清单，再运行 `mediaagent goal organize_and_scrape --files /config/state/refs.json --execution dry_run`。",
    "goals": "管理交给 harness 的目标。",
    "goals approve": "批准指定目标下的一项提案。",
    "goals dispatch": "派发指定目标，省略目标 ID 时派发一个排队中的目标。",
    "goals serve": "循环派发排队中的目标。",
    "goals status": "查看目标状态、子任务和待处理事项。",
    "jobs": "查看和处理整理任务。操作后显示任务状态、文件去向和下一步，批量批准逐项显示结果或错误。加 `--json` 获取原始结果。",
    "jobs approve": "逐个批准 `NEEDS_APPROVAL` 任务。移动原件请改用 `jobs resume JOB_ID --approve --plan PLAN_ID`。`NEEDS_INPUT` 项返回 `invalid_state`。按任务顺序为每项传入一个 --plan 整理方案 ID 可绑定所审整理方案。整理方案已更新时，该项返回 plan_changed 和当前整理方案 ID。",
    "jobs cancel": "取消指定任务。",
    "jobs confirm": "直接确认识别结果：把审阅页中尚未确认、已有建议身份的文件按原样提交，与用 `jobs resume --mappings` 重新提交不变的映射相同。--plan 传入 `jobs show` 返回的 review_version，--index 可只确认指定文件（可重复）。",
    "jobs list": "分页列出任务，--status 可筛选状态。",
    "jobs pending": "列出 `NEEDS_APPROVAL` 和 `NEEDS_INPUT` 任务。前者核对后用 `jobs resume JOB_ID --approve --plan PLAN_ID` 批准，后者按步骤用 `jobs resume --mappings` 补充映射或修正刮削问题后用 `jobs resume` 重试。",
    "jobs replan": "按当前设置为同一任务重新生成方案。只看效果时生成预览。人工审阅或已手动保存过修正的任务等待确认，其余符合条件的任务可自动执行。对演练任务加 --formal 可为本任务生成待批准的正式方案。全部跳过的任务可用 --restore-index 和 --plan（审阅版本）恢复单个文件。",
    "jobs skip-scrape": "跳过等待中或失败的刮削，继续刷新并核验 Plex。",
    "jobs remember": "用 `--plan` 和 `--mappings` 预览一个视频的修正适用范围。核对后加上返回的 `--token` 为新方案保存修正。当前任务不变。",
    "jobs resume": "继续任务或提交人工映射。用 --plan 指定 `jobs show` 的 review_version，--mappings 提供映射文件。加 --preview 预览单条映射，--preview-review 预览整份草稿。用相同的映射和版本，加 --review-token TOKEN 保存预览过的修改。再同时提供 --approve 即可确认并整理。",
    "jobs show": "查看任务详情、待核对的文件清单及每行的 source_revision。",
    "jobs status": "查看指定任务的状态、步骤、整理方案 ID 和识别记录。",
    "mcp": "启动普通 MCP 服务或按目标会话鉴权的 MCP 服务。",
    "web": "启动 WebUI 服务。",
    "web reset-password": "在交互终端中重置管理员密码，所有登录会话随即失效。",
    "web hosts": "列出额外登记的访问地址。可加 --json 供脚本读取。",
    "web allow-host": "登记访问地址，域名可带端口，保存后立即生效。",
    "web disallow-host": "移除登记的访问地址。局域网默认地址仍可访问。",
    "plugins": "查看、试用和管理插件。",
    "plugins list": "列出插件、启用状态及当前设置版本。",
    "plugins preview": "在本地检查 JSON 插件。返回操作、内容摘要 digest 和设置版本 revision。",
    "plugins install": "使用预览的摘要和设置版本安装插件。安装后需单独启用。",
    "plugins update": "核对文件并更新插件，更新后需重新启用。",
    "plugins enable": "按标识启用插件。启用新的资源目录会替换当前目录。",
    "plugins disable": "按标识停用插件，保留已安装的内容。",
    "plugins remove": "移除自定义插件，保留已有任务。",
    "placement-options": "检查源目录与媒体库可用的整理方式。--root 填源目录名，--path 可填其中一个文件的相对路径。",
    "rename": "在媒体库内原地改名。每个 --file 后填媒体库相对路径和新文件名。先预览，再用相同清单和 --digest 执行。",
    "metadata": "预览已整理视频的 NFO 和海报。加 --item 媒体库相对路径和 --digest 预览摘要，仅试写这一部。",
    "migrate": "为媒体库中已有的链接生成转换方案。",
    "notify": "按实例和种子哈希处理下载完成通知，返回对应任务。",
    "path-sample": "在文件使用方的环境中读取视频样本，生成路径、大小和内容摘要收据。",
    "plan": "根据源文件清单、文件名规则和可选的人工映射生成整理方案。",
    "private-input": "用 `mediaagent private-input --proposal PROPOSAL_ID password` 为待审批提案录入或更正密码。其他字段按提案提示填写。终端必须支持隐藏输入。录入后仍需批准并测试，测试通过后才启用。",
    "recognize": "根据源文件清单生成整理方案，用法与 `plan` 相同。",
    "refresh": "根据整理方案刷新 Plex 中对应的媒体库分区。",
    "rollback": "撤回指定整理或链接转换方案已执行的改动。",
    "scan": "列出源目录中的媒体文件，可按目录分组创建任务。",
    "scrape": "检查整理方案中的作品元数据，按需提交 TMM 刮削。",
    "serve": "循环同步下载器、扫描已配置的目录并推进到期任务，可选择只运行一轮。",
    "show": "显示整理方案中的文件、目标路径和核对信息。",
    "storage browse": "列出可选文件夹，或预览指定文件夹中的子目录和视频。",
    "storage": "检查源目录与媒体库的在线状态和剩余空间。",
    "overview": "查看待处理的任务、提案、存储问题和最近三个已核实的整理结果。",
    "health": "重新检查下载目录、路径映射和媒体库，列出未解决的问题、检查时间和修复步骤。使用 --json 查看结构化结果。",
    "sync": "同步已配置路径映射或视图的下载器，返回任务 ID 和各实例的错误。",
    "tick": "推进一轮已到期任务。",
    "validate": "核验整理方案并检查文件冲突，可选择扫描整个媒体库。",
    "verify": "核对 Plex 是否已收录整理方案中的路径和对应作品。",
}
CAPABILITY_DESCRIPTIONS = {
    "list_libraries": "列出媒体库、默认媒体库和例外。",
    "change_library": "管理媒体库及默认去向。",
    "inspect_library_folders": "检查目录中的作品数量、建议类型和链接条件。",
    "preview_subtitle_plan": "检查字幕整理方案的每个目标，返回写入状态、确认摘要及关联的目标提案。",
    "inspect_download_files": "分页列出下载文件。`summary` 统计整次下载选中的视频，`placed` 为已核实放置的视频数，"
                              "`remaining` 为剩余数，其中 `needs_review` 为需核对数。"
                              "视频的 `work_row` 显示整理结果和下一步。修正识别时使用 `work_row.job_id` 和 `work_row.index`。"
                              "单独整理时核对配套字幕和原任务的审批与执行方式，提交文件的 `index` 和 `selection.review_version`。",
    "list_uploads": "分页列出暂存附件、大小、暂存时长、关联的对话轮次和字幕整理方案，以及上传限制。",
    "discard_upload": "在暂存目录中核对文件身份并移除指定附件。",
    "preview_rollback": "返回待撤回文件的路径、操作类型和身份标记，以及绑定该整理方案和有序清单的摘要 digest。",
    "list_pending_items": "按待处理类别分页返回行摘要和总数。",
    "list_audit": "分页查看审计日志，凭据引用和调用参数值不显示。",
    "model_prices": "读取 OpenRouter 单价缓存、刷新状态和配置的覆盖值。价格单位为美元／百万 token。",
    "refresh_model_prices": "检查并刷新价格缓存。每 24 小时最多尝试一次，关闭联网计价时跳过。",
    "usage_summary": "按 UTC 日期（含两端）、模型或用途统计调用、token 和费用。另返回今日及本月汇总。",
    "model_presets": "列出模型预设的标识、显示名称、接口、默认地址和模型列表路径。",
    "harness_status": "检查已配置执行引擎的 HTTP 可达性，不派发任务。",
    "worker_busy": "查看后台是否正在处理任务。",
    "inspect_tmm_source": "根据已配置的媒体库核对 TMM 数据源并推导媒体库根目录。",
    "scrape_test_status": "查看最近一次测试刮削的排队状态或结果。",
    "confirm_tmm_path": "检查 TMM 写入的资料文件（NFO）后启用文件夹刮削，或恢复扫描所有数据源。",
    "test_tmm_scrape": "选择一个已整理的视频，让 TMM 刮削其文件夹并核对匹配的资料文件。",
    "detect_services": "并行检查服务连接并识别固定地址上的本地服务。",
    "adopt_download_folder": "保存下载目录，可同时保存对应的 qBittorrent 路径。",
    "save_plex_libraries": "按 MediaAgent 媒体库名称提交 Plex 分区编号，连同核对后的媒体库根目录一起保存。接受建议路径时，请提交检测报告中的 reviewed_sections，并将建议路径作为 reviewed_path。",
    "test_service": "使用已保存的地址和凭据验证服务连接。",
    "test_backend": "发送一次最小工具调用，返回固定的 code 和当前语言的 message。",
    "list_backend_models": "用已保存的凭据获取模型 ID 和显示名称。智谱返回 not_supported，可手填模型名称。OpenRouter 还返回每百万 token 的美元单价以及工具支持状态。",
    "list_chat_sessions": "按最近活动时间列出会话，可按标题搜索。",
    "get_chat_session": "按页读取最近的会话轮次和关联条目，并返回运行中的轮次。使用 next_before 作为 before 加载更早记录。",
    "rename_chat_session": "修改会话标题。",
    "delete_chat_session": "删除会话的轮次、历史和标题；运行中无法删除。",
    "settings_show": "查看配置项和文件状态，凭据只显示状态与更新时间。",
    "settings_update": "验证后原子保存指定键，unset 可删除该键。key 为 storage 时，value 是来源、媒体库路径和标记的键值对象。key 为 automation 时，value 是自动化设置和权限的键值对象，须提交 expected_revision。",
    "settings_check": "校验当前文件并显示错误位置。",
    "settings_history": "按时间倒序查看设置变更及旧版审计记录。",
    "settings_revert": "当前值仍符合历史记录时，恢复该记录修改前的值。",
    "apply_plan": "执行指定的整理或链接转换方案。",
    "apply_subtitle_plan": "执行字幕整理方案，把已核对的字幕复制到目标视频旁。",
    "approve_goal_proposal": "批准指定目标下的一项字幕、链接转换或下载提案。",
    "approve_jobs": "逐个批准等待审批的任务，分别返回任务或错误。",
    "discard_setup": "放弃待审或需重新创建的配置提案。已放弃（DISCARDED）的提案不能再批准。",
    "approve_setup": "批准并测试指定的配置提案，测试通过后保存。",
    "cancel_task": "取消指定任务。",
    "chat": "返回回复和本轮工具调用记录。仅 Web 和本机管理员可指定 topic（guide 或设置页标识）和可选的设置键 field。设置会话固定主题，只有 propose 为 true 时才允许生成一项提案。",
    "get_chat_turn": "读取聊天轮次的状态、工具步骤摘要和最终回复。摘要只包含工具名、状态和可公开的对象标识。传入已读事件序号 after 可只取后续事件；较早的事件已截断时会返回 events_truncated。",
    "start_chat": "在后台开始聊天轮次，立即返回会话和轮次标识，供查询进度。设置主题和提案权限与 chat 相同。重试时传入相同的 session、turn 和输入可查询原轮次。同一会话已有轮次运行或后台工作线程已满时返回 busy。",
    "check_links": "分页检查符号链接，并对照已执行的整理方案报告失效或发生变化的链接。",
    "compare_episode_titles": "按集 ID 对照 TMDB 两种语言记录中的标题、日期和编号。",
    "create_harness_goal": "创建交给独立 harness 的目标，并记录其执行策略。",
    "create_plan": "根据源文件引用和可选的人工映射生成整理方案。",
    "discover_subtitles": "在源目录查找字幕和压缩包。传入媒体库内的视频相对路径 `video` 可筛选该视频的候选，省略时浏览目录中的全部字幕。",
    "dispatch_harness_goal": "向配置的 runner 派发一个排队中的目标。",
    "find_missing_episodes": "对照已拥有的集数，列出指定季已播出但缺少的集。",
    "get_episode_group": "查看某个 TMDB 剧集分组的顺序与季集编号。",
    "get_episode_groups": "列出一部剧在 TMDB 中登记的替代分组或播出顺序。",
    "get_episodes": "分页读取指定季的 TMDB 剧集记录。",
    "get_harness_goal": "查看目标、子任务进度和待处理事项。",
    "get_job_status": "查看任务状态、步骤、识别依据和警告。",
    "get_plan": "读取指定整理方案的内容和状态，可核对字幕目标是否存在或冲突。",
    "get_setup_proposal": "查看指定配置提案及拟议变更。",
    "goal_context": "读取当前目标、允许整理的文件及执行策略。",
    "goal_propose_conversion": "为当前目标提出指定条目的链接转换方案。",
    "goal_propose_download": "按资源 ID 为当前目标提出授权下载申请并检查策略。",
    "goal_propose_organization": "为当前目标中的文件创建整理任务。",
    "goal_propose_subtitles": "为当前目标生成待批准的字幕整理方案。",
    "inspect_collection": "分页查看一个源目录中的文件及其文件名解析结果。",
    "inspect_download": "检查指定种子是否可归档，读取完成事件及文件清单。",
    "inspect_movie": "读取候选电影的原名、上映日期和片长，用于核对片源。",
    "inspect_paths": "查看挂载证据推导出的候选路径与建链条件。",
    "qbit_mapping_keys": "按下载器的路径规则核对映射草稿，用于在网页中合并等价的远程路径。",
    "list_plex_sections": "读取 Plex 分区的编号、名称、类型与目录。",
    "detect_plex_paths": "读取各媒体库所选 Plex 分区中已收录文件的路径和大小，在本地媒体库中核对最长的相对路径。所有匹配文件指向同一前缀时，返回 Plex 媒体库根和匹配文件数。前缀冲突时列出各自的示例。检测只读，每次整理任务仍会核对本次文件的收录情况。",
    "detect_qbit_mappings": "按已完成种子的文件路径和大小检测下载源映射。至少匹配 3 个各不小于 1 MiB 的非样片视频才标为可信。结果包含匹配总数、计入置信度的视频数和无法核对的下载源。网页和本地 CLI 还会显示文件示例。",
    "inspect_qbit_paths": "用种子文件清单抽查候选路径，返回匹配的样本数。",
    "inspect_series": "查看候选剧集的标题、季集资料和相关媒体库路径。",
    "inspect_uploads": "按内容识别附件类型，列出压缩包成员，或返回最多 2 KiB 的不可信文本预览。",
    "inspect_subtitle_inputs": "检查字幕输入，列出字幕文件或压缩包成员。",
    "library_search": "按路径关键词分页查找媒体库文件。",
    "list_downloads": "从新到旧列出种子、关联任务 ID 和状态。可显示的保存路径见 `save_path`，映射到的下载源见 `source`。传入 `source` 或 `save_path`（路径片段）可筛选当前页。",
    "list_goals": "从新到旧列出目标、整体状态及待处理事项数。",
    "list_jobs": "分页列出任务及其状态。",
    "list_pending_approvals": "分页列出等待批准或需要补充信息的任务。",
    "list_seasons": "列出指定剧集的季号、名称、集数和播出日期。",
    "list_setup_proposals": "从新到旧列出配置提案及其待批准、已生效或已被取代的状态。服务配置已漂移的提案显示为 NEEDS_RECREATION。",
    "list_sources": "列出已配置的源标识。",
    "mapping_history": "按源和关键词查找以往确认的文件映射。",
    "placement_options": "核对链接、复制与移动的存储条件和授权。",
    "preview_renames": "预览同一目录内改名的文件清单。",
    "apply_renames": "按核对过的清单和摘要执行改名。",
    "list_plugins": "列出插件、内容和启用状态。",
    "preview_plugin": "检查插件内容及版本，返回预览摘要和设置版本。",
    "change_plugin": "安装、更新、启停或移除插件。安装和更新时核对预览摘要。",
    "preview_metadata": "预览内置写入的资料和海报。",
    "test_builtin_scrape": "按预览摘要试写一部已整理影片的资料。",
    "migrate_links": "为媒体库已有链接生成硬链接或符号链接转换方案。",
    "organize_download_file": "按下载文件序号和核对版本，为剩余的一个视频及配套字幕创建整理任务，返回新任务或已有任务的编号。",
    "notify_download": "处理指定种子的完成通知，返回对应的整理任务。",
    "preview_category": "列出分类预设和候选媒体库，可用草稿规则和 TMDB 作品试算命中条件及目标库。",
    "preview_naming": "预览电影或剧集视频与字幕的文件名。默认使用示例，也可核对任务中的文件和可能的冲突。",
    "preview_correction": "向 TMDB 核对作品及季集，列出候选来源和文件名模式、同批视频的识别变化以及保存所需的 token。",
    "save_correction": "复核任务、源文件、TMDB 资料和设置版本后保存长期修正。不会修改或批准当前任务。",
    "change_correction": "提交原规则和设置版本，修改目标季或移除指定修正。",
    "preview_ignore_rules": "不传参数时列出当前规则、默认规则和设置版本。指定源目录后用当前或草稿规则检查视频，也可用 paths 限定文件。返回命中片段和原因，命中项排在前面。不会创建任务或保存设置。",
    "probe_source_media": "读取最多四个指定源视频的时长、章节和轨道信息。对于难以辨认的动画，可以对单个视频设置 `include_anidb=true`，用文件哈希查询 AniDB 发行版和分集标题，再核对 TMDB 编号。",
    "probe_subtitle_tracks": "检查媒体库视频的内嵌字幕轨。",
    "propose_credential_rotation": "提议更换已有服务的凭据。管理员私下录入并批准后，系统测试连接，通过后保存。",
    "propose_service": "提出一项配置变更，供管理员核对和批准。",
    "propose_subtitles": "根据字幕来源、目标视频和语言生成复制整理方案。",
    "queue_harness_goal": "将当前聊天目标按本轮执行策略交给 harness。",
    "refresh_library": "刷新整理方案中涉及的 Plex 媒体库分区。",
    "replan_job": "按当前策略重新生成同一任务的整理方案。网页须提交正在核对的整理方案 ID。",
    "confirm_recognition": "按原样确认文件的建议识别结果，与提交不变的映射相同。expected_plan_id 须使用 get_job_status 返回的 review_version；indices 省略时确认全部可确认的文件（见 confirmable）。",
    "skip_scrape": "记录跳过刮削的决定，并从媒体库刷新继续执行。",
    "preview_review": "预览整份审阅草稿中的视频、配套字幕、跳过项和冲突。确认并整理时提交相同的 mappings 和返回的 review_token。",
    "preview_recognition": "用 get_job_status 的 review_version 和一条带来源、文件版本的映射核对 TMDB 身份，预览目标和冲突。确认后通过 resume_task 提交返回的 mapping。",
    "resume_task": "继续任务、保存识别修正或批准整理方案。expected_plan_id 使用审阅时的 review_version。要一次确认并整理，请提交 preview_review 核对过的 mappings、review_token、approve=true 和 expected_execution=apply。",
    "rollback": "撤回已执行的整理或转换。网页确认时须将此次预览返回的 digest 传入 expected_digest；收到 rollback_changed 后须重新预览。",
    "rollback_setup": "撤回指定配置提案的变更。",
    "run_worker_once": "运行一轮同步、扫描及到期任务处理，汇总结果和错误。",
    "scan": "扫描源目录，列出媒体文件或按目录创建任务。",
    "scrape_media": "核对作品元数据，按需提交 TMM 更新和刮削。",
    "search_metadata": "按标题、类型和可选年份搜索 TMDB。",
    "search_resources": "向配置的资源服务查询候选资源。",
    "setup_status": "查看存储、集成、凭据就绪状态及生效策略。管理员可传入 guide=true 读取四步就绪状态 guide_ready 和首个未完成步骤 guide_step（1 至 4，全部完成时为空）。",
    "browse_storage": "列出可选文件夹，或预览指定文件夹中的子目录和视频。",
    "storage_status": "检查各存储根目录的状态（在线、离线或未配置）和剩余空间。",
    "health_report": "读取最近一次检查发现的未解决问题和修复步骤。传入 refresh=true 可重新检查。检查不完整时保留上次发现的问题。",
    "submit_downloads": "核验授权资源与下载策略并创建下载任务。",
    "submit_goal": "根据目标和可选的源文件清单创建整理任务。",
    "submit_organization": "使用当前聊天轮次的执行策略为指定文件创建整理任务。",
    "subtitle_inventory": "分页列出所有视频的外置字幕和缺少的语言，筛选 `missing_external` 非空项可找出缺字幕的视频。",
    "suggest_mounts": "为存储根目录建议 Compose 挂载及下载器、TMM、Plex 的样本核对步骤。",
    "sync": "轮询下载器，按下载事件创建或复用任务。",
    "tick": "执行到期任务的当前步骤。",
    "validate_plan": "核验指定整理方案的源、目标和已有媒体冲突。",
    "verify_library": "核对 Plex 中的收录路径与 TMDB 身份。",
    "verify_path_sample": "核对消费端路径收据与本地样本，并记录匹配证据。",
    "get_guide_state": "读取管理员的首次使用引导进度。",
    "update_guide_state": "保存首次使用引导进度。命令行首次以 initialize=true 启动引导时，尚无自动化配置和任务的新安装会暂缓下载同步。核对服务时须回传 serviceVersion，完成引导时须回传 serviceVersion 和 automationVersion。传入 automation 键值对象和核对过的 settings_revision 可同时保存自动化设置。使用当前策略完成时传入空对象。配置变更后须重新核对。「稍后继续」须提交页面读取的进度修订号，进度已变更时保留最新记录。初始化仅在没有记录时导入进度，返回当前记录与是否首次创建。",
    "task_list_versions": "检查任务列表和相关记录的更新版本。",
    "web_shell_status": "读取待处理数量、聊天可用性、引导进度所需的配置状态和配置文件状态。",
    "work_summary": "按待确认页顺序汇总任务、提案和未解决的存储问题，按任务创建顺序返回最近三个已核实的整理结果。",
    "web_overview": "汇总自动化策略、聊天模型可用性、集成、任务和存储状态。",
}
EN_COMMANDS = {
    "library": "Manage movie and TV libraries.",
    "library categories": "List presets and destination libraries or try rules with a title. Save using --save and --revision.",
    "library naming": "Try movie or TV filenames on an example or a file from a job. Use --reset for defaults. Save using --save and --revision.",
    "library list": "List libraries, defaults and routing exceptions.",
    "library add": "Add a library by name, content type and folder.",
    "library rename": "Rename a library and update references to its name.",
    "library set-folder": "Change the destination folder for future jobs.",
    "library remove": "Remove an unreferenced library. Existing files stay in place.",
    "library set-default": "Select the default library for a content type.",
    "preview-subtitles": "Check each subtitle destination and get a digest for confirmation.",
    "download-files": "Find a torrent with `mediaagent call list_downloads --args '{\"instance\":\"nas\"}'`. "
                      "Use `mediaagent download-files INSTANCE HASH` to page through its files and related jobs, newest first. "
                      "Every page gives totals for the download. The remaining count includes videos needing review. "
                      "Check the matching subtitles and the original policy. To organize one remaining video, use "
                      "`--organize INDEX` and `--review-version VERSION` together. The command may return an existing job.",
    "list-uploads": "Page through staged attachments, their uses and identity digests.",
    "discard-upload": "Remove a staged attachment by path after checking its identity digest.",
    "services": "Manage service connections.",
    "services confirm-tmm-path": "Verify the saved TMM path or supply data sources with `--movie` and `--tv`. "
                                 "Use `--clear` to return to scanning all data sources.",
    "services test-scrape": "Test scraping on an organized video. Use a path relative to the library folder with `--item`. "
                            "Exit status 1 indicates a missing NFO or an unavailable service.",
    "services detect-paths": "Use `server` to detect the library folder, or `downloader.INSTANCE` to check download path mappings. "
                             "The check uses indexed paths and file sizes. Use `--apply` to save trusted, conflict-free results. "
                             "Replacing a suspect mapping or changing how a path resolves with a longer prefix also needs `--replace-suspect`.",
    "services detect": "Check saved services and look for downloaders, TMM and media servers at default local addresses without saving.",
    "services adopt-download-folder": "Add a source folder visible to MediaAgent. To save the matching qBittorrent path, "
                                        "include `--instance NAME --remote SAVE_PATH`. Compare both views with "
                                        "`services detect-paths qbittorrent.NAME --folders` first.",
    "services add": "Choose qbittorrent, transmission, deluge, plex, jellyfin or emby. Enter credentials privately and save after a successful check. Use --anonymous only with Transmission or qBittorrent. "
                    "Supply public fields to `--settings` as a JSON object.",
    "audit": "List recent audit entries, newest first. Set the count with `--limit`. Entries show actions and identifiers.",
    "models": "Manage model presets, backends and connection tests.",
    "models presets": "List preset IDs, protocols, default endpoints and model list paths.",
    "models list": "Use a saved key with a named backend. With `--preset`, enter a temporary key privately if prompted. "
                   "Override the preset address with `--url`. Zhipu returns `not_supported`. Supply its model ID to `models add --model`.",
    "models add": "Enter a key privately and test tool calling before saving the backend and credential reference. "
                  "Ollama accepts an empty key.",
    "models test": "Test tool calling with a saved backend or a preset and temporary key. A failed test prints a diagnosis and exits with status 1.",
    "usage": "Show token counts and estimated USD cost for inclusive UTC dates. Defaults to the current month to date. "
             "Use `--by model` to group by provider and model. `--json` includes unknown usage and price flags plus daily and monthly totals.",
    "sessions": "Manage chat sessions. Use `--json` for full results.",
    "sessions list": "List sessions by recent activity. Filter by title or page with `--limit` and `--offset`.",
    "sessions show": "Read the latest messages and any running turn. Use the returned cursor with `--before` for earlier messages.",
    "sessions rename": "Give a session a title of up to 80 printable characters.",
    "sessions delete": "Delete a session and its history. Wait for any running turn to finish.",
    "config": "Inspect or change settings. Use `--json` for the full result.",
    "config corrections": "List saved corrections. Use `--at N --season S` to change a season or `--remove N` to delete a rule. Both changes require the displayed `--revision`.",
    "config ignore": "List ignore rules. Append one with `--set suffix --value bonus` or use `--at N` to replace rule N. Use `--remove N` to delete or `--reset` for defaults. Add `--preview downloads` to try changes without saving. Use `--revision REVISION` when saving to check the settings still match the preview.",
    "config show": "Show the effective value, access tier, lock, restart requirements and file status for a TOML key. Omit the key for all settings.",
    "config set": "Set one key, using a TOML literal or a plain word for a string. The CLI warns about sensitive `confirm` keys. "
                  "The web app requires recent password verification for sensitive permissions. Rotate credentials through connection tests.",
    "credentials": "Privately enter and test replacement credentials for an existing service.",
    "credentials set": "Choose a `downloader` instance, TMM over HTTP, `server`, TMDB, a resource service, or `model` and a backend name. "
                       "Use `default` for single-instance services. Terminal input is hidden. A pipe supplies one line per field in order. "
                       "Repeat `--field` for selected fields. References change only after a successful test. History supports undo.",
    "config unset": "Remove a key from the file and restore its default behavior.",
    "config check": "Check the configuration and report error locations. Invalid files produce a nonzero exit status.",
    "config history": "Review changes, previous and new values, and record IDs, newest first. Credentials show status only. "
                      "Page with `--limit` and `--offset`.",
    "config revert": "Undo a change by history ID. Returns `configuration_changed` if the affected settings have changed again.",
    "apply": "Apply a reviewed organization or link conversion plan.",
    "attach-subtitle": "Deprecated. Use `mediaagent upload`. This command still accepts supported subtitles and archives.",
    "upload": "Stream an attachment from a file or standard input. The resulting `uploads` reference is available to chat or a harness.",
    "call": "Invoke an application capability by name with JSON arguments. Discard a pending or outdated proposal with "
            "`mediaagent call discard_setup --args '{\"proposal_id\":\"ID\"}'`.",
    "chat": "Send a message or continue a session. Use `--topic guide` for setup progress or a settings page ID for help. "
            "Start setup with the separate `update_guide_state` command in the reply. `--field` narrows the topic. "
            "`--propose` permits one proposal this turn. Settings chats cannot include files. Keep credentials out of messages.",
    "check": "Page through library link checks and find broken or changed links.",
    "collect-mounts": "Read mount information for selected containers on the Docker host.",
    "goal": "Create a job or send a goal to an independent `--harness`. For ordinary jobs, omitting `--files` or passing a file "
            "containing `[]` scans all source folders. To limit scope, save a nonempty list of video and subtitle references, "
            "then run `mediaagent goal organize_and_scrape --files /config/state/refs.json --execution dry_run`.",
    "goals": "Manage goals sent to a harness.",
    "goals approve": "Approve one proposal under a goal.",
    "goals dispatch": "Dispatch a goal by ID or omit the ID to dispatch one queued goal.",
    "goals serve": "Dispatch queued goals in a loop.",
    "goals status": "Check a goal, its child jobs and pending decisions.",
    "jobs": "Inspect and manage jobs. Results show status, destinations and next steps. Batch approvals show each outcome. Use `--json` for scripts.",
    "jobs approve": "Approve `NEEDS_APPROVAL` jobs individually. For moves, use `jobs resume JOB_ID --approve --plan PLAN_ID`. `NEEDS_INPUT` returns `invalid_state`. "
                    "Pass one `--plan` per job in the same order to bind approval to specific plans. "
                    "A changed plan returns `plan_changed` with the current ID.",
    "jobs cancel": "Cancel a job.",
    "jobs confirm": "Accept suggested matches as shown, equivalent to resubmitting unchanged mappings. "
                    "Pass `review_version` from `jobs show` to `--plan`. Repeat `--index` to select files.",
    "jobs list": "Page through jobs or filter by `--status`.",
    "jobs pending": "List `NEEDS_APPROVAL` and `NEEDS_INPUT` jobs. Review before using `jobs resume JOB_ID --approve --plan PLAN_ID`. "
                    "For missing information, supply `jobs resume --mappings` or fix scraping and run `jobs resume`.",
    "jobs replan": "Rebuild the plan for this job under current settings. Preview only creates a preview. "
                   "Manual review and saved corrections wait for confirmation. Other eligible jobs can run automatically. "
                   "Use `--formal` to request an actionable plan for a preview. For an entirely skipped job, "
                   "provide `--restore-index` and the review version as `--plan` to reopen a file.",
    "jobs skip-scrape": "Skip a pending or failed scrape and continue with Plex refresh and verification.",
    "jobs remember": "Preview one corrected video from a review with `--plan` and `--mappings`. Add the returned `--token` to save a rule for new plans. The current job stays unchanged.",
    "jobs resume": "Continue a job or submit corrections. Pass `review_version` from `jobs show` as `--plan` and a file as `--mappings`. "
                   "Use `--preview` for a single mapping or `--preview-review` for the whole draft. Submit the same mappings and version "
                   "with `--review-token TOKEN` to save. Add `--approve` to confirm and organize in one step.",
    "jobs show": "Show review details, files needing attention and a `source_revision` for each available file.",
    "jobs status": "Show job status, step, plan ID and identification records.",
    "mcp": "Start the standard MCP service or the service scoped to authenticated goal sessions.",
    "web": "Start the web app.",
    "web reset-password": "Reset the administrator password in an interactive terminal and invalidate all sessions.",
    "web hosts": "List additional allowed addresses. Use `--json` for scripts.",
    "web allow-host": "Allow an address immediately. A domain can include a port.",
    "web disallow-host": "Remove a registered address. Default LAN addresses remain available.",
    "plugins": "Review and manage plugins.",
    "plugins list": "List installed plugins, activation states and the current settings revision.",
    "plugins preview": "Validate a JSON file locally and return the action, content digest and settings revision.",
    "plugins install": "Install the previewed file with its digest and revision. Enable it separately.",
    "plugins update": "Replace a plugin with the reviewed version. Enable it again after updating.",
    "plugins enable": "Activate a plugin by ID. Activating a catalog switches from the current catalog.",
    "plugins disable": "Turn off a plugin and keep it installed.",
    "plugins remove": "Remove a custom plugin and keep existing jobs.",
    "placement-options": "Check placement options for a named --root and an optional --path relative to that source.",
    "rename": "Rename files in place. Repeat --file with a library-relative path and new filename. Preview first, then repeat with --digest.",
    "metadata": "Preview NFO files and artwork for an organized video. Use --item with the library-relative video path and --digest to write one sample.",
    "migrate": "Plan a conversion of existing library links.",
    "notify": "Handle a completed download by instance and torrent hash and return its job.",
    "path-sample": "Run where a service reads a video to get a receipt with its path, size and sample digest.",
    "plan": "Build a plan from source files, filename rules and optional manual mappings.",
    "private-input": "Enter or correct a pending proposal's password with `mediaagent private-input --proposal PROPOSAL_ID password`. "
                     "Follow the proposal for other fields. Use a terminal with hidden input. Approval and a successful test are still required.",
    "recognize": "Build an organization plan from source files. Accepts the same arguments as `plan`.",
    "refresh": "Ask Plex to refresh the sections used by a plan.",
    "rollback": "Undo the recorded changes of an organization or link conversion plan.",
    "scan": "List media in source folders or create jobs grouped by directory.",
    "scrape": "Check metadata for a plan and ask TMM to scrape if needed.",
    "serve": "Poll downloaders, scan configured folders and advance due jobs repeatedly or for one round.",
    "show": "Show a plan's files, destinations and review details.",
    "storage browse": "List selectable folders or inspect a folder's subfolders and videos.",
    "storage": "Check source and library folder availability and free space.",
    "overview": "Show pending jobs, proposals, storage problems and the three latest verified outcomes.",
    "health": "Recheck source folders, mappings and the library. List outstanding issues, check times and remedies. "
              "Use `--json` for structured results.",
    "sync": "Poll downloaders with a path mapping or view. Return job IDs and errors by instance.",
    "tick": "Advance due jobs by one step.",
    "validate": "Check a plan for conflicts. Optionally scan the whole library.",
    "verify": "Check that Plex indexed the plan's paths under the expected titles.",
}

EN_CAPABILITIES = {
    "list_libraries": "List libraries, defaults and routing exceptions.",
    "change_library": "Manage libraries and default destinations.",
    "inspect_library_folders": "Count works, suggest content types and check link options for each folder.",
    "preview_subtitle_plan": "Return each subtitle destination's status, a confirmation digest and any related goal proposal.",
    "inspect_download_files": "Page through files. `summary` covers all selected videos in this download. "
                              "`placed` counts verified placements. `remaining` includes `needs_review`. "
                              "Read `work_row` for the outcome and next step. Use `work_row.job_id` and `work_row.index` for corrections. "
                              "For a separate job, check subtitles and the original policy, then supply `index` and `selection.review_version`.",
    "list_uploads": "List staged attachments with sizes, ages, related turns and subtitle plans, plus upload limits.",
    "discard_upload": "Check a staged file's identity before removing it.",
    "preview_rollback": "List paths, actions and file identities. The `digest` binds the ordered list to the plan.",
    "list_pending_items": "Page through pending items by category and get a total count.",
    "list_audit": "Read the audit log by page. Credential references and argument values are omitted.",
    "model_prices": "Read cached OpenRouter prices, refresh status and overrides in USD per million tokens.",
    "refresh_model_prices": "Try to refresh prices at most once per 24 hours. Skipped when online pricing is disabled.",
    "usage_summary": "Summarize calls, tokens and costs by inclusive UTC dates, model or purpose. Includes today and month-to-date totals.",
    "model_presets": "List preset IDs, names, protocols, default URLs and model list paths.",
    "harness_status": "Check whether the configured runners respond over HTTP without dispatching a goal.",
    "worker_busy": "Check whether the worker is handling a job.",
    "inspect_tmm_source": "Compare TMM data sources with your libraries to infer the library folder.",
    "scrape_test_status": "Get the queue status or result of the latest test scrape.",
    "confirm_tmm_path": "Enable folder-scoped scraping after checking the NFO written by TMM, or restore scanning of all data sources.",
    "test_tmm_scrape": "Select an organized video, ask TMM to scrape its folder and check for matching metadata.",
    "detect_services": "Check service connections in parallel and look for local services at known addresses.",
    "adopt_download_folder": "Save a source folder and optionally its matching qBittorrent path.",
    "save_plex_libraries": "Save Plex section IDs by library name and the reviewed library folder. "
                           "When accepting detection results, provide `reviewed_sections` and put the suggested path in `reviewed_path`.",
    "test_service": "Check a connection using the saved address and credentials.",
    "test_backend": "Test a minimal tool call and return a stable `code` and localized `message`.",
    "list_backend_models": "Retrieve model IDs and names using saved credentials. For Zhipu, enter the model manually after `not_supported`. "
                           "OpenRouter also returns USD prices per million tokens and tool support.",
    "list_chat_sessions": "List sessions by recent activity or search by title.",
    "get_chat_session": "Read recent turns, associated entries and any running turn. Pass `next_before` as `before` for older messages.",
    "rename_chat_session": "Change a session title.",
    "delete_chat_session": "Delete the turns, history and title of an idle session.",
    "settings_show": "Read settings and file status. Credentials show only status and update time.",
    "settings_update": "Validate and atomically save a key or remove it with `unset`. For `storage`, `value` can group sources, "
                       "the library path and markers. For `automation`, send settings and permissions together with `expected_revision`.",
    "settings_check": "Validate the current file and identify error locations.",
    "settings_history": "Read setting changes and older audit records, newest first.",
    "settings_revert": "Restore the previous values from a history entry if the current ones still match.",
    "apply_plan": "Apply the specified organization or link conversion plan.",
    "apply_subtitle_plan": "Copy reviewed subtitles alongside the target videos.",
    "approve_goal_proposal": "Approve one subtitle, link conversion or download proposal for a goal.",
    "approve_jobs": "Approve waiting jobs individually and report each result or error.",
    "discard_setup": "Discard a pending or outdated configuration proposal. A `DISCARDED` proposal cannot be approved.",
    "approve_setup": "Approve and test a configuration proposal. Save only after the test succeeds.",
    "cancel_task": "Cancel the specified job.",
    "chat": "Return the reply and tools used in this turn. Only the web and local administrator interfaces accept `topic` "
            "(`guide` or a settings page ID) and an optional `field` key. A settings session keeps its topic. "
            "Set `propose` to true to allow one proposal.",
    "get_chat_turn": "Read status, tool progress and the final reply. Progress contains only names, states and public object IDs. "
                     "Pass the last event number as `after`. `events_truncated` indicates earlier events have expired.",
    "start_chat": "Start a background turn and immediately return session and turn IDs. The same settings topics and proposal limits "
                  "apply as for `chat`. Retry with the same `session`, `turn` and input to retrieve the original turn. "
                  "`busy` indicates a running turn or no available worker.",
    "check_links": "Page through symbolic links and compare managed links with applied plans to find changed or broken entries.",
    "compare_episode_titles": "Compare TMDB episode titles, dates and numbers in two languages by episode ID.",
    "create_harness_goal": "Create a goal for an independent harness and save its execution policy.",
    "create_plan": "Prepare an organization plan from source references and optional manual mappings.",
    "discover_subtitles": "Find subtitles and archives in a source folder. Pass a library-relative `video` path to filter matches, or omit it to browse all subtitles.",
    "dispatch_harness_goal": "Send one queued goal to the configured runner.",
    "find_missing_episodes": "List aired episodes missing from your collection for the selected season.",
    "get_episode_group": "Inspect the order and numbering of a TMDB episode group.",
    "get_episode_groups": "List alternative TMDB groupings and broadcast orders for a series.",
    "get_episodes": "Page through TMDB episodes for one season.",
    "get_harness_goal": "Check a goal, child jobs and pending decisions.",
    "get_job_status": "Read the current status, step, match evidence and warnings.",
    "get_plan": "Read a plan and its status. Check whether subtitle destinations already exist or conflict.",
    "get_setup_proposal": "Inspect a configuration proposal and the requested changes.",
    "goal_context": "Read the current objective, allowed files and execution policy.",
    "goal_propose_conversion": "Propose a link conversion for selected items in the current goal.",
    "goal_propose_download": "Request an authorized download by resource ID and check the download policy.",
    "goal_propose_organization": "Queue an organization job for files in the current goal.",
    "goal_propose_subtitles": "Prepare a subtitle plan for approval in the current goal.",
    "inspect_collection": "List source files with parsed filename details by page.",
    "inspect_download": "Check whether a torrent is ready and read the completion event and files.",
    "inspect_movie": "Check a candidate's original title, release date and runtime against the source.",
    "inspect_paths": "Read candidate paths and link conditions inferred from mount evidence.",
    "qbit_mapping_keys": "Compare draft mappings using the downloader's path rules so the web app can merge equivalent remote paths.",
    "list_plex_sections": "Read Plex section IDs, names, types and folders.",
    "detect_plex_paths": "Compare indexed paths and sizes in the selected Plex sections with local files. "
                         "Use the longest matching relative paths. Return a common prefix and count or examples of conflicting prefixes. "
                         "Detection is read-only. Each job still checks indexing for its own files.",
    "detect_qbit_mappings": "Match completed torrent paths and sizes. Trust a mapping only after matching three or more "
                            "non-sample videos of at least 1 MiB each. Report totals, qualifying videos and unverifiable sources. "
                            "The web and local CLI also show examples.",
    "inspect_qbit_paths": "Check candidate paths against torrent contents and count matching samples.",
    "inspect_series": "Check a candidate series, its seasons and associated library paths.",
    "inspect_uploads": "Identify attachment types by content. List archive members or preview up to 2 KiB of untrusted text.",
    "inspect_subtitle_inputs": "Inspect subtitle files or archive members.",
    "library_search": "Search library paths by keyword and page through the results.",
    "list_downloads": "List torrents from newest to oldest with related job IDs and statuses. Results can include `save_path` and the mapped `source`. Filter the requested page by `source` or part of `save_path`.",
    "list_goals": "List goals, overall statuses and pending counts, newest first.",
    "list_jobs": "Page through jobs and statuses.",
    "list_pending_approvals": "List jobs waiting for approval or more information.",
    "list_seasons": "Read season numbers, names, episode counts and air dates for a series.",
    "list_setup_proposals": "Show configuration proposals by date with their pending, active or superseded state. "
                            "A changed service configuration may require `NEEDS_RECREATION`.",
    "list_sources": "List configured source IDs.",
    "mapping_history": "Search previously confirmed mappings by source and keyword.",
    "placement_options": "Check storage and permissions for links, copies and moves.",
    "preview_renames": "Preview same-folder library renames.",
    "apply_renames": "Apply reviewed renames after checking their digest.",
    "list_plugins": "List plugins, their contents and activation states.",
    "preview_plugin": "Check plugin contents and version. Return a digest and settings revision.",
    "change_plugin": "Install, update, enable, disable or remove a plugin. Check the preview digest on install and update.",
    "preview_metadata": "Preview built-in metadata and poster writes.",
    "test_builtin_scrape": "Write one reviewed metadata sample after checking its digest.",
    "migrate_links": "Prepare a conversion of existing library links to hard links or symbolic links.",
    "organize_download_file": "Check the file index and review version, then create or reuse a job for one remaining video and its subtitles.",
    "notify_download": "Process a completion notification for one torrent and return the corresponding job.",
    "preview_category": "List presets and libraries. Try draft rules against a TMDB title and explain which library would receive it.",
    "preview_naming": "Show movie or TV filenames and subtitle targets using a sample or a verified file from a job. Report possible conflicts.",
    "preview_correction": "Verify one match against TMDB. Show the proposed source and filename pattern, the effect on each video in the job and a token for saving.",
    "save_correction": "Recheck the reviewed job, sources, TMDB records and settings. Save the correction for future plans only.",
    "change_correction": "Change the season or remove a saved correction. Supply the full existing rule and the reviewed settings revision.",
    "preview_ignore_rules": "With no arguments, list current rules, defaults and the settings revision. Supply a source to test saved or draft rules on its videos or on selected paths within it. Return matched text and reasons, with matches first. Creates no jobs and saves no settings.",
    "probe_source_media": "Read duration, chapters and tracks for up to four source videos. For difficult anime matches, set "
                          "`include_anidb=true` for one file to query AniDB by hash and check the resulting episode against TMDB.",
    "probe_subtitle_tracks": "Check embedded subtitle tracks in a library video.",
    "propose_credential_rotation": "Propose replacing an existing service's credentials. The administrator enters and approves them "
                                   "privately. A successful connection test is required to save.",
    "propose_service": "Submit a configuration change for administrator review.",
    "propose_subtitles": "Prepare a copy plan from subtitle inputs, target videos and languages.",
    "queue_harness_goal": "Delegate the current chat goal to a harness using this turn's execution policy.",
    "refresh_library": "Refresh the Plex sections affected by the plan.",
    "replan_job": "Regenerate the plan for the same job under current policy. The web app sends the plan ID under review.",
    "confirm_recognition": "Accept suggestions unchanged. Use `review_version` from `get_job_status` for `expected_plan_id`. "
                           "Omit `indices` for all entries in `confirmable`.",
    "skip_scrape": "Record the decision to skip scraping and continue with library refresh.",
    "preview_review": "Preview the entire draft including videos, subtitles, skips and conflicts. "
                      "Submit the same `mappings` and returned `review_token` for confirmation.",
    "preview_recognition": "Check one TMDB match, destination and conflicts with `review_version` from `get_job_status`, "
                           "a source and file version. Submit the returned `mapping` through `resume_task`.",
    "resume_task": "Continue a job, save corrections or approve a plan. Use the reviewed `review_version` as `expected_plan_id`. "
                   "To confirm and organize together, send the `mappings` and `review_token` from `preview_review` with "
                   "`approve=true` and `expected_execution=apply`.",
    "rollback": "Undo recorded organization or conversion operations. The web app must supply the preview `digest` as "
                "`expected_digest`. Preview again after `rollback_changed`.",
    "rollback_setup": "Undo a configuration proposal by ID.",
    "run_worker_once": "Run one round of synchronization, scans and due jobs. Return results and errors.",
    "scan": "List source media or create jobs grouped by folder.",
    "scrape_media": "Check metadata and submit TMM updates and scrapes as needed.",
    "search_metadata": "Search TMDB by title, type and optional year.",
    "search_resources": "Search the configured resource service for candidates.",
    "setup_status": "Inspect storage, integrations, credential readiness and effective policy. Administrators can pass `guide=true` "
                    "for `guide_ready` and the first unfinished `guide_step` from 1 to 4, or null when complete.",
    "browse_storage": "List folder choices or preview subfolders and videos.",
    "storage_status": "Check storage roots for availability, configuration and free space.",
    "health_report": "Read outstanding issues and suggested remedies. Pass `refresh=true` for a new check. "
                     "Incomplete checks retain previous findings.",
    "submit_downloads": "Verify authorized resources and policy, then queue a download.",
    "submit_goal": "Create an organization job from an objective and optional source list.",
    "submit_organization": "Queue the specified files under the current chat turn's policy.",
    "subtitle_inventory": "Page through videos, external subtitles and missing languages. Filter for nonempty `missing_external`.",
    "suggest_mounts": "Suggest Compose mounts and sample checks for the downloader, TMM and Plex.",
    "sync": "Poll downloaders and create or reuse jobs for completion events.",
    "tick": "Advance each due job by one step.",
    "validate_plan": "Check a plan's sources, destinations and conflicts with existing media.",
    "verify_library": "Compare indexed Plex paths and TMDB identities with the plan.",
    "verify_path_sample": "Compare a service's path receipt with a local sample and record the match.",
    "get_guide_state": "Read the administrator's first-run progress.",
    "update_guide_state": "Save setup progress. Initializing a fresh installation with `initialize=true` can pause download sync "
                          "when there are no jobs or automation settings. Send `serviceVersion` after reviewing services and both "
                          "`serviceVersion` and `automationVersion` on completion. Use `automation` and the reviewed `settings_revision` "
                          "to save automation choices, or an empty object to keep the current policy. Review again after changes. "
                          "Send the last progress revision when pausing. Concurrent updates take precedence. Initialization only "
                          "imports progress when there is no record and reports whether it created one.",
    "task_list_versions": "Check update versions of job lists and related records.",
    "web_shell_status": "Read pending counts, chat availability, setup readiness and configuration file status.",
    "work_summary": "Summarize jobs, proposals and unresolved storage issues in review order. "
                    "Return the three latest verified results by job creation time.",
    "web_overview": "Summarize automation, chat model availability, integrations, jobs and storage.",
}

SCHEMA_DESCRIPTIONS = {
    "Deployment sections require a manual edit and restart.": "部署段须手改配置文件并重启。",
    "Public fields for the chosen integration. For TMM use url and visible_root. The system generates credential references.":
        "所选集成的公开配置字段。TMM 使用 url 和 visible_root，凭据引用由系统生成。",
    "HTTP base URL for qBittorrent, TMM, Plex or TMDB. Omit for the configured or default TMDB endpoint.":
        "qBittorrent、TMM、Plex 或 TMDB 的 HTTP 基础地址。TMDB 留空时使用已配置的地址或默认地址。",
    "Absolute path or UNC path as seen by TMM or Plex": "TMM 或 Plex 看到的绝对路径或 UNC 路径",
}


EN_AUDIENCE_NOTES = {
    "operator": "Local CLI via `mediaagent call`",
    "web": "Web app",
    "mcp": "Standard MCP clients over stdio or HTTP via `mediaagent mcp`",
    "chat": "Chat assistant via `mediaagent chat`",
    "planner": "Identification backends and authenticated goal MCP sessions",
    "goal": "Authenticated harness sessions via `mediaagent mcp --transport goal-http`",
}
EN_EFFECTS = {"read": "Read", "propose": "Propose", "mutate": "Change"}


def text(zh, en):
    return en if language() == "en" else zh


def page_path(name, lang):
    return name.replace(".md", ".en.md") if lang == "en" else name


def header(name, zh, en):
    switch = text(f"[English]({name}.en.md) · [用户手册](../README.md)",
                  f"[中文]({name}.md) · [User guide](../README.en.md)")
    return [text(NOTICE, "<!-- Generated by scripts/gen_reference.py. Edit the generator. -->"),
            "", "# " + text(zh, en), "", switch, ""]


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
            count = {"+": text("，一个或多个", ", one or more"), "*": text("，零个或多个", ", zero or more"),
                     "?": text("，可省略", ", optional")}.get(action.nargs, "")
            required = action.nargs not in ("?", "*")
            kind = text("位置参数", "Positional") + count
        else:
            required = action.required
            if action.nargs == 0:
                kind = text("开关", "Flag")
            elif action.nargs == "?":
                const = text("空字符串", "an empty string") if action.const == "" else code(action.const)
                kind = text(f"选项，可不带值（不带值时为{const}）", f"Option with optional value (uses {const} if omitted)")
            elif isinstance(action, argparse._AppendAction):
                kind = text("选项，可重复", "Repeatable option")
            else:
                kind = text("选项", "Option")
        if action.choices is not None and list(action.choices) == capability_names:
            values = text("任一能力名称，见[能力参考](capabilities.md)", "Any [capability name](capabilities.en.md)")
        elif action.choices is not None:
            values = text("、", ", ").join(code(choice) for choice in action.choices)
        elif action.type is int:
            values = text("整数", "Integer")
        elif action.type is float:
            values = text("数字", "Number")
        else:
            values = ""
        if action.dest == "config":
            default = text(f"环境变量 {code(CONFIG_ENV)}，未设置时为 {code(action.default)}",
                           f"{code(CONFIG_ENV)} or {code(action.default)} if unset")
        elif action.nargs == 0 or action.default is None:
            default = ""
        else:
            default = code(action.default)
        if action.dest == "json":
            kind += text("，输出 JSON", " for JSON output")
        rows.append((code(name), kind, text("是", "Yes") if required else text("否", "No"), values, default))
    return rows


def render_arguments(parser, capability_names):
    rows = argument_rows(parser, capability_names)
    if not rows:
        return [text("无参数。", "No arguments."), ""]
    lines = [text("| 参数 | 形式 | 必填 | 取值 | 默认值 |", "| Argument | Form | Required | Values | Default |"),
             "| --- | --- | --- | --- | --- |"]
    lines += ["| " + " | ".join(cell(value) for value in row) + " |" for row in rows]
    return lines + [""]


def render_commands(parser, path, capability_names, level):
    lines = []
    for name, command in sorted(subcommands(parser).items()):
        full = [*path, name]
        lines += ["#" * level + " " + code(" ".join(full)), ""]
        lines += [text(COMMAND_DESCRIPTIONS, EN_COMMANDS)[" ".join(full[1:])], ""]
        nested = subcommands(command)
        if nested:
            children = text("、", ", ").join(code(item) for item in sorted(nested))
            lines += [text(f"子命令：{children}。", f"Subcommands include {children}."), ""]
            if argument_rows(command, capability_names):
                lines += render_arguments(command, capability_names)
            lines += render_commands(command, full, capability_names, level + 1)
        else:
            lines += render_arguments(command, capability_names)
    return lines


def render_cli():
    parser = parser_without_environment()
    capability_names = REGISTRY.names()
    lines = header("cli", "CLI 命令参考", "CLI reference")
    lines += [
        text("本页根据 `mediaagent` 的参数解析器生成。默认显示便于阅读的文字或带缩进的 JSON。加全局参数 `--json` 时，"
             "结果和错误各占一行，适合脚本读取。应用错误在标准错误的最后一行返回 JSON。"
             "`private-input` 成功时标准输出为空。参数解析错误以状态码 2 退出，加 `--json` 时返回 `invalid_arguments` 错误，否则显示用法。"
             "用法示例见[命令行入门](../getting-started/first-run-cli.md)和[用户手册](../README.md)。",
             "These tables come from the `mediaagent` argument parser. Normal output is text or indented JSON. "
             "Use `--json` in scripts for one result or error per line. Application errors appear on the last line of stderr. "
             "A successful `private-input` produces no stdout. Argument errors exit with status 2 and show usage or "
             "`invalid_arguments` with `--json`. See [CLI quick start](../getting-started/first-run-cli.en.md) and "
             "the [user guide](../README.en.md) for examples."), "",
        text("## 全局参数", "## Global options"), "",
        text("Compose 部署请在容器内运行 CLI，例如 `docker compose exec mediaagent mediaagent config check`。"
             "宿主机安装的 CLI 会从不同目录解析相对路径，可能打开另一份状态库或媒体库，因此不支持用它直接操作部署中的 `config/config.toml`。",
             "For Compose installations, run the CLI in the container, for example `docker compose exec mediaagent mediaagent config check`. "
             "A host installation resolves relative paths differently and could open another database or library. "
             "Do not point it at the deployed `config/config.toml`."), "",
        text("全局参数写在子命令之前，例如 `mediaagent --config /config/settings/config.toml jobs list`。"
             "`--json` 和 `--confirm-plan-impact TOKEN` 也可以写在命令末尾。",
             "Place global options before the subcommand, as in `mediaagent --config /config/settings/config.toml jobs list`. "
             "`--json` and `--confirm-plan-impact TOKEN` can also come last."), "",
        text("命令行默认依次取 `LC_ALL`、`LC_MESSAGES`、`LANG` 中首个非空值。"
             "用 `mediaagent config set ui.language en` 指定英文，或用 `mediaagent config unset ui.language` 恢复自动选择。"
             "[语言设置](configuration.md#ui)",
             "By default the CLI uses the first nonempty value of `LC_ALL`, `LC_MESSAGES` and `LANG`. "
             "Run `mediaagent config set ui.language en` for English or `mediaagent config unset ui.language` "
             "for automatic selection. [Language settings](configuration.en.md#ui)"), "",
    ]
    lines += render_arguments(parser, capability_names)
    lines += [
        text("## 确认保存对待批准计划的影响", "## Confirm changes affecting pending plans"), "",
        text("如果保存会使待批准的整理计划失效，交互终端会显示受影响的计划数。输入 `y` 继续保存，直接按回车取消。"
             "没有受影响的计划时直接保存。",
             "If a settings change would invalidate pending plans, an interactive terminal displays the count. "
             "Enter `y` to save or press Enter to cancel. Changes affecting no plans save immediately."), "",
        text("使用 `--json`，或标准输入、标准错误中任一项未连接终端时，命令不会询问是否继续保存。"
             "需要确认时，命令以状态码 1 退出，在标准错误中返回 `error.code` 为 `plan_impact` 的 JSON。"
             "核对 `error.count` 后，在原命令中加入 `--confirm-plan-impact TOKEN`，将 `TOKEN` 换成 `error.token` 的值。"
             "配置、保存内容或受影响的计划有变化时，请重新核对。",
             "The CLI skips prompts with `--json` or when stdin or stderr is outside a terminal. "
             "If confirmation is required, the command exits with status 1 and writes `plan_impact` in `error.code` on stderr. "
             "Review `error.count` and repeat the command with `--confirm-plan-impact TOKEN` using `error.token`. "
             "Review again if the configuration, edits or affected plans change."), "",
        text("保存后，用 `jobs pending` 查看待批准任务，用 `jobs show` 核对详情，再用 `jobs replan` 重新生成计划。",
             "After saving, list affected jobs with `jobs pending`, inspect each with `jobs show` and regenerate with `jobs replan`."), "",
        text("## 命令", "## Commands"), "",
    ]
    lines += render_commands(parser, ["mediaagent"], capability_names, 3)
    return "\n".join(lines).rstrip() + "\n"


def type_of(schema):
    kind = schema.get("type", text("任意", "any"))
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
    if language() == "zh":
        rest = localized_schema(rest)
    inline = json.dumps(rest, ensure_ascii=False, sort_keys=True)
    if len(inline) > LONG_SCHEMA:
        return text("结构见下方", "See schema below"), json.dumps(rest, ensure_ascii=False, sort_keys=True, indent=2)
    return code(inline), None


def render_capability(item):
    audiences = text("、", ", ").join(code(name) for name in AUDIENCE_ORDER if name in item.audiences)
    effect = text(EFFECTS, EN_EFFECTS)[item.effect]
    lines = [f"### {code(item.name)}", "",
             text(f"- 副作用：{effect}（{code(item.effect)}）", f"- **Effect** {effect} ({code(item.effect)})"),
             text(f"- 受众：{audiences}", f"- **Available to** {audiences}"),
             text("- 说明：" + CAPABILITY_DESCRIPTIONS[item.name], "- " + EN_CAPABILITIES[item.name])]
    if item.confirmation:
        lines.append(text("- 网页确认：涉及 confirm 层的变更需要最近五分钟内的管理员密码验证。",
                          "- **Web confirmation** Changes at the `confirm` tier require administrator password verification within the past five minutes."))
    lines.append("")
    if not item.properties:
        return lines + [text("无参数。", "No arguments."), ""]
    lines += [text("| 参数 | 类型 | 必填 | 约束 |", "| Parameter | Type | Required | Constraints |"),
              "| --- | --- | --- | --- |"]
    blocks = []
    for name, schema in item.properties.items():
        summary, block = constraints(schema)
        required = text("是", "Yes") if name in item.required else text("否", "No")
        lines.append(f"| {code(name)} | {cell(code(type_of(schema)))} | {required} | {cell(summary)} |")
        if block:
            blocks += [text(f"`{name}` 的结构", f"Schema for `{name}`"), "", "```json", block, "```", ""]
    return lines + [""] + blocks


def render_capabilities():
    items = [REGISTRY.capabilities[name] for name in sorted(REGISTRY.capabilities)]
    assert set(AUDIENCE_ORDER) == AUDIENCES
    notes = text(AUDIENCE_NOTES, EN_AUDIENCE_NOTES)
    effects = text(EFFECTS, EN_EFFECTS)
    lines = header("capabilities", "能力与 MCP 工具参考", "Capabilities and MCP tools")
    lines += [
        text("本页由 `scripts/gen_reference.py` 根据能力注册表生成。每项能力是一个应用服务方法，"
             "参数校验、策略检查和文件操作都在服务内完成。同一能力通过不同接入方式提供给不同的受众。"
             "本地 CLI 可用 `mediaagent call 能力名 --args '{...}'` 按名称选择能力。",
             "Each entry in the capability registry is an application service method. The service checks arguments and policy "
             "and performs file operations. Each interface exposes a specific set of capabilities. "
             "Use `mediaagent call NAME --args '{...}'` from the local CLI."), "",
        text("## 受众", "## Audiences"), "",
        text("| 受众 | 提供给 |", "| Audience | Interface |"), "| --- | --- |",
        *[f"| {code(name)} | {notes[name]} |" for name in AUDIENCE_ORDER], "",
        text("MCP 工具名与能力名相同，参数即下表中的参数。`mediaagent mcp` 提供受众包含 `mcp` 的能力。"
             "`--transport goal-http` 向已认证的 harness 会话提供受众包含 `planner` 或 `goal` 的能力。",
             "MCP tools use the names and parameters listed here. `mediaagent mcp` exposes entries marked `mcp`. "
             "`--transport goal-http` exposes `planner` and `goal` entries to authenticated harness sessions."), "",
        text("`submit_organization` 和 `queue_harness_goal` 需要正在进行的聊天轮次。"
             "`goal_context` 和 `goal_propose_*` 需要有效的目标会话。直接用 CLI 调用这些能力会因缺少上下文而被拒绝。",
             "`submit_organization` and `queue_harness_goal` need a running chat turn. `goal_context` and `goal_propose_*` require "
             "an active goal session. Direct CLI calls lack that context and are denied."), "",
        text("## 副作用", "## Effects"), "",
        text("- 只读（`read`）：只读取状态或外部信息。", "- `read` looks up state or external information."),
        text("- 提议（`propose`）：记录整理方案、提案或任务，等待批准或按配置的策略执行。",
             "- `propose` records a plan, proposal or job for approval or processing under the configured policy."),
        text("- 变更（`mutate`）：改动文件、外部服务或已生效的配置。",
             "- `mutate` changes files, services or active settings."), "",
        text("## 总览", "## Overview"), "",
        text("| 能力 | 副作用 | ", "| Capability | Effect | ") + " | ".join(AUDIENCE_ORDER) + " |",
        "| --- | --- | " + " | ".join("---" for _ in AUDIENCE_ORDER) + " |",
    ]
    for item in items:
        marks = " | ".join("✓" if name in item.audiences else "" for name in AUDIENCE_ORDER)
        lines.append(f"| [{code(item.name)}](#{item.name}) | {effects[item.effect]} | {marks} |")
    lines += ["", text("## 能力", "## Capabilities"), ""]
    for item in items:
        lines += render_capability(item)
    return "\n".join(lines).rstrip() + "\n"


def render_model_test_results(page):
    # The rest of the error-code reference is maintained by hand.
    start = text("<!-- 本表由 scripts/gen_reference.py 生成，请修改生成脚本。 -->",
                 "<!-- Model test results generated by scripts/gen_reference.py -->")
    end = text("<!-- 模型连接测试结果表结束 -->", "<!-- End model test results -->")
    before, section = page.split(start, 1)
    _, after = section.split(end, 1)
    results = {
        "auth_failed": "认证失败。检查本地凭据引用能否读取，再核对密钥和端点的访问权限",
        "model_not_found": "服务报告找不到模型，或接口路径返回 HTTP 404。核对 API 基址和接口路径，再从模型列表确认完整模型 ID",
        "no_tool_call": "模型回复了文字，未调用测试工具。重试一次，仍然如此时换支持工具调用的模型",
        "no_tool_support": "接口拒绝工具参数。核对接口类型，选择支持工具调用的模型或端点",
        "unreachable": "请求未完成或服务返回 HTTP 5xx。检查容器网络、地址、超时和远端服务状态",
        "invalid_response": "响应格式或工具调用不符合预期，也可能是未单独分类的 HTTP 错误。核对协议、状态码、代理和服务日志",
    }
    if language() == "en":
        results = {
            "auth_failed": "Check that the local credential reference is readable and that the key can access this endpoint.",
            "model_not_found": "The model is missing or the API returned HTTP 404. Verify the base URL, route and complete model ID.",
            "no_tool_call": "The model replied with text. Retry once, then choose a model that calls tools.",
            "no_tool_support": "The endpoint rejected tool parameters. Check the protocol and choose a compatible model or endpoint.",
            "unreachable": "The request failed or returned HTTP 5xx. Check networking, the address, timeout and service availability.",
            "invalid_response": "Unexpected response, tool call or unclassified HTTP error. Check the protocol, status, proxy and service log.",
        }
    lines = [start, "", text("| 错误码 | 含义与处理 |", "| Code | Meaning and action |"), "|---|---|"]
    lines.extend(f"| {code(result)} | {meaning} |" for result, meaning in results.items())
    return before + "\n".join(lines) + "\n\n" + end + after


def render():
    pages = {}
    for lang in SUPPORTED:
        with use_language(lang):
            pages[page_path(CLI_PAGE, lang)] = render_cli()
            pages[page_path(CAPABILITY_PAGE, lang)] = render_capabilities()
            error_page = page_path(ERROR_PAGE, lang)
            pages[error_page] = render_model_test_results((ROOT / error_page).read_text(encoding="utf-8"))
    return pages


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="Fail when a generated page differs from the repository")
    args = parser.parse_args(argv)
    stale = []
    pages = render()
    for relative, content in pages.items():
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
