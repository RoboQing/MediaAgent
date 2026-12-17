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
    "services detect-paths": "检测 plex 的媒体库根或 qbittorrent.<实例名> 的路径映射。Plex 按已收录文件的路径和大小核对媒体库根。加 --apply 保存可信且无冲突的建议。替换可疑映射，或用更长的前缀改变已有文件的解析路径，还需 --replace-suspect。",
    "services detect": "检测已配置的服务，并在默认地址查找本地 qBittorrent、TMM 和 Plex。检测不会保存配置。",
    "services adopt-download-folder": "添加 MediaAgent 可见的待整理文件夹。加 --instance 名称 --remote 下载位置可同时保存 qBittorrent 的路径对应关系。先用 services detect-paths qbittorrent.名称 --folders 查看两个程序看到的位置。",
    "services add": "交互输入凭据，验证连接后一次保存。--settings 接受公开字段的 JSON 对象。",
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
    "config show": "按 TOML 键查看生效值、权限、锁定、重启标记和文件状态。省略键可查看全部。",
    "config set": "设置一个键。值使用 TOML 字面量，未加引号的普通单词按字符串处理。CLI 可设置 confirm 层的键，会提示该键敏感。网页修改敏感权限需在当前会话中重新验证管理员密码；凭据引用通过验证并更换凭据来修改。",
    "credentials": "私密录入现有服务的新凭据并验证连接。",
    "credentials set": "用于 qBittorrent 实例、HTTP 模式的 TMM、Plex、TMDB 或资源源。模型凭据使用 model 和后端名称。其他单实例名称为 default。终端隐藏输入，管道按字段顺序每行读取一个值。重复 --field 可只更换指定字段。验证通过后切换引用，历史可撤回。",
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
    "jobs approve": "逐个批准 `NEEDS_APPROVAL` 任务。`NEEDS_INPUT` 项返回 `invalid_state`。按任务顺序为每项传入一个 --plan 整理方案 ID 可绑定所审整理方案。整理方案已更新时，该项返回 plan_changed 和当前整理方案 ID。",
    "jobs cancel": "取消指定任务。",
    "jobs confirm": "直接确认识别结果：把审阅页中尚未确认、已有建议身份的文件按原样提交，与用 `jobs resume --mappings` 重新提交不变的映射相同。--plan 传入 `jobs show` 返回的 review_version，--index 可只确认指定文件（可重复）。",
    "jobs list": "分页列出任务，--status 可筛选状态。",
    "jobs pending": "列出 `NEEDS_APPROVAL` 和 `NEEDS_INPUT` 任务。前者核对后用 `jobs approve` 批准，后者按步骤用 `jobs resume --mappings` 补充映射或修正刮削问题后用 `jobs resume` 重试。",
    "jobs replan": "按当前审批方式为同一任务重新生成整理方案。仅演练生成预览，整理前先审批等待批准，直接整理进入执行队列。对演练任务加 --formal 可为本任务生成待批准的正式方案。全部跳过的任务可用 --restore-index 和 --plan（审阅版本）恢复单个文件。",
    "jobs skip-scrape": "跳过等待中或失败的刮削，继续刷新并核验 Plex。",
    "jobs resume": "继续任务或提交人工映射。用 --plan 指定 `jobs show` 的 review_version，--mappings 提供映射文件。加 --preview 只预览一条映射，去掉后保存。需要批准时，用 --approve 和 --plan 指定新整理方案 ID。",
    "jobs show": "查看任务详情、待核对的文件清单及每行的 source_revision。",
    "jobs status": "查看指定任务的状态、步骤、整理方案 ID 和识别记录。",
    "mcp": "启动普通 MCP 服务或按目标会话鉴权的 MCP 服务。",
    "web": "启动 WebUI 服务。",
    "web reset-password": "在交互终端中重置管理员密码，所有登录会话随即失效。",
    "web hosts": "列出额外登记的访问地址。可加 --json 供脚本读取。",
    "web allow-host": "登记访问地址，域名可带端口，保存后立即生效。",
    "web disallow-host": "移除登记的访问地址。局域网默认地址仍可访问。",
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
    "test_backend": "发送一次最小工具调用，返回固定的 code 和中文 message。",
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
    "discover_subtitles": "在指定源目录查找字幕文件和字幕压缩包。",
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
    "list_downloads": "从新到旧列出种子，并附上已关联的任务 ID 和状态。",
    "list_goals": "从新到旧列出目标、整体状态及待处理事项数。",
    "list_jobs": "分页列出任务及其状态。",
    "list_pending_approvals": "分页列出等待批准或需要补充信息的任务。",
    "list_seasons": "列出指定剧集的季号、名称、集数和播出日期。",
    "list_setup_proposals": "从新到旧列出配置提案及其待批准、已生效或已被取代的状态。服务配置已漂移的提案显示为 NEEDS_RECREATION。",
    "list_sources": "列出已配置的源标识。",
    "mapping_history": "按源和关键词查找以往确认的文件映射。",
    "migrate_links": "为媒体库已有链接生成硬链接或符号链接转换方案。",
    "organize_download_file": "按下载文件序号和核对版本，为剩余的一个视频及配套字幕创建整理任务，返回新任务或已有任务的编号。",
    "notify_download": "处理指定种子的完成通知，返回对应的整理任务。",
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
    "preview_recognition": "用 get_job_status 的 review_version 和一条带来源、文件版本的映射核对 TMDB 身份，预览目标和冲突。确认后通过 resume_task 提交返回的 mapping。",
    "resume_task": "继续任务、补充人工映射或批准整理方案。网页提交映射时，expected_plan_id 须使用打开审阅页时 get_job_status 返回的 review_version。",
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
SCHEMA_DESCRIPTIONS = {
    "Deployment sections require a manual edit and restart.": "部署段须手改配置文件并重启。",
    "Public fields for the chosen integration. For TMM use url and visible_root. The system generates credential references.":
        "所选集成的公开配置字段。TMM 使用 url 和 visible_root，凭据引用由系统生成。",
    "HTTP base URL for qBittorrent, TMM, Plex or TMDB. Omit for the configured or default TMDB endpoint.":
        "qBittorrent、TMM、Plex 或 TMDB 的 HTTP 基础地址。TMDB 留空时使用已配置的地址或默认地址。",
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
            kind += "；配置、会话、审计和用量命令使用该开关输出 JSON"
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
        "本页根据 `mediaagent` 的参数解析器生成。默认显示便于阅读的文字或带缩进的 JSON。加全局参数 `--json` 时，结果和错误各占一行，适合脚本读取。应用错误在标准错误的最后一行返回 JSON。"
        "`private-input` 成功时标准输出为空。参数解析错误以状态码 2 退出；加 `--json` 时返回 `invalid_arguments` 错误，否则显示用法。"
        "各命令的用法说明见[入门](../README.md#入门)和[指南](../README.md#指南)。", "",
        "## 全局参数", "",
        "Compose 部署请在容器内运行 CLI，例如 `docker compose exec mediaagent mediaagent config check`。宿主机安装的 CLI 会从不同目录解析相对路径，可能打开另一份状态库或媒体库，因此不支持用它直接操作部署中的 `config/config.toml`。",
        "",
        "全局参数写在子命令之前，例如 `mediaagent --config /config/settings/config.toml jobs list`。"
        "`--json` 和 `--confirm-plan-impact TOKEN` 也可以写在命令末尾。", "",
    ]
    lines += render_arguments(parser, capability_names)
    lines += [
        "## 确认保存对待批准计划的影响", "",
        "如果保存会使待批准的整理计划失效，交互终端会显示受影响的计划数。输入 `y` 继续保存，直接按回车取消。"
        "没有受影响的计划时直接保存。", "",
        "使用 `--json`，或标准输入、标准错误中任一项未连接终端时，命令不会询问是否继续保存。"
        "需要确认时，命令以状态码 1 退出，"
        "在标准错误中返回 `error.code` 为 `plan_impact` 的 JSON。核对 `error.count` 后，在原命令中加入 "
        "`--confirm-plan-impact TOKEN`，将 `TOKEN` 换成 `error.token` 的值。"
        "配置、保存内容或受影响的计划有变化时，请重新核对。", "",
        "保存后，用 `jobs pending` 查看待批准任务，用 `jobs show` 核对详情，再用 `jobs replan` 重新生成计划。", "",
        "## 命令", "",
    ]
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
    if item.confirmation:
        lines[-1:] = ["- 网页确认：涉及 confirm 层的变更需要最近五分钟内的管理员密码验证。", ""]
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
    items = [REGISTRY.capabilities[name] for name in sorted(REGISTRY.capabilities)]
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
        "- 提议（`propose`）：记录整理方案、提案或任务，等待批准或按配置的策略执行。",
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


def render_model_test_results(page):
    # The rest of the error-code reference is maintained by hand.
    start = "<!-- 本表由 scripts/gen_reference.py 生成，请修改生成脚本。 -->"
    end = "<!-- 模型连接测试结果表结束 -->"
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
    lines = [start, "", "| 错误码 | 含义与处理 |", "|---|---|"]
    lines.extend(f"| {code(result)} | {meaning} |" for result, meaning in results.items())
    return before + "\n".join(lines) + "\n\n" + end + after


def render():
    return {CLI_PAGE: render_cli(), CAPABILITY_PAGE: render_capabilities()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="Fail when a generated page differs from the repository")
    args = parser.parse_args(argv)
    stale = []
    pages = render()
    pages[ERROR_PAGE] = render_model_test_results((ROOT / ERROR_PAGE).read_text(encoding="utf-8"))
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
