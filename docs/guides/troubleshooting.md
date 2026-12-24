# 故障排查

[English](troubleshooting.en.md) · [用户手册](../README.md)

## 先看哪里

只有一部影片出了问题，打开「整理 → 整理记录」，找到它的「查看完整任务」。先对照**源文件、目标路径和状态**。如果很多任务同时停住，先到「设置 → 健康检查」看硬盘和服务是否在线。

| 你看到的情况 | 先做什么 |
|---|---|
| 我选了自动整理，它还在等我 | 打开「待确认」。还有拿不准的影片时，点「修正识别」。之前只保存了修正时，核对整批去向后点「确认并整理」 |
| 能看见目标路径，播放器里却没有 | 看文件行是否为「仅演练」或「待批准」。只有「已整理」表示已经核实库里的文件。已整理仍看不到时，先[核对播放器路径](paths-and-mounts.md) |
| 改了一集，另一集和字幕也变了 | 对照「本次整理」里的原目标和新去向。两集不能指向同一目标。字幕跟错了，在「配对视频」选择同目录中正确的一集 |
| 下载显示还有两集，当前页只找到一集 | 数量按整条下载计算，字幕不单独计数。翻页检查其他视频。原任务结束后，可以[单独整理剩余的一集](automation-and-approval.md#整理部分文件后继续处理) |
| 另一个任务正在处理文件 | 打开已有任务继续处理。人工审阅会保留这批文件，结束或取消后才能另建任务。取消会保留已经放好的文件 |
| 换版本后提示 `database_version` | 保留整个原目录，按[已有部署怎么试用](../getting-started/deploy.md#已有部署怎么试用)准备空状态目录。媒体库和源文件都不用搬 |

<details>
<summary>需要进一步排查时，查看任务详情和日志</summary>

- `mediaagent jobs show JOB_ID` 显示文件清单和处理建议。
- `mediaagent jobs status JOB_ID` 中的 `status` 和 `step` 说明任务停在哪一步，`error` 给出问题，`decision` 记录[识别过程](../concepts/recognition.md)，`warnings` 记录元数据语言等警告。
- `docker compose logs mediaagent` 显示常驻服务的下载同步和扫描错误。
- `mediaagent call setup_status` 和 `mediaagent storage` 可以核对当前设置和存储。

命令返回的错误包含 `code` 和 `message`，含义见[错误码](../reference/error-codes.md)。

</details>

## 设置无法保存

- **保存后有待批准计划需要重新生成。** 先核对提示中的计划数。点「取消」可保留当前修改。点「继续保存」后，可通过「已保存，查看待处理任务」打开列表。命令行收到 `plan_impact` 时，见[确认保存对待批准计划的影响](../reference/cli.md#确认保存对待批准计划的影响)。

  **重新生成前先核对整理方式。** 希望每次都先看去向，就在「设置 → 自动整理」中选择「人工审阅」并保存，再打开受影响的任务，点「按当前设置重新生成整理方案」。选「自动整理」时，符合条件的新方案可能直接执行。已经手动保存过修正的任务仍会等你确认。
- **配置只读。** 先看「设置 → 系统」中的文件路径、配置权限和加载错误，或运行 `mediaagent config show --json`。旧的只读单文件挂载需要按[部署说明](../getting-started/deploy.md)换成可写目录，统一更新所有共用状态卷的容器。手改语法有误时，先按 `mediaagent config check` 提示的位置修正文件。
- **`configuration_changed`。** 打开「整理 → 整理记录 → 配置变更」或运行 `mediaagent config history`，核对后来的手动修改、服务地址和凭据状态。刷新后重新审阅。如果提示提案需要重新创建，请按当前配置生成新提案。
- **确认重定向。** 复用已有凭据并更改实际端点会返回 `permission_denied` 和确认提示。核对新地址能否接收该凭据，包括 `url_env` 解析出的地址。确认无误后，在网页同意显示的具体地址并验证密码；CLI 在原命令上加 `--confirm-redirect ENDPOINT`。
- **忘记管理员密码。** 在部署目录运行 `docker compose exec web mediaagent web reset-password`，在交互提示中输入新密码。所有会话失效，使用原用户名重新登录。

## 计划或目标发生变化

| 页面提示 | 下一步 |
|---|---|
| `plan_changed` | 先保留当前窗口，对照草稿和最新去向。有人先整理了同一集、改了配对或换过文件时，旧方案会失效。重新打开任务后核对当前清单。命令行用 `mediaagent jobs show JOB_ID` 取得新版本，再[预览整批修改](automation-and-approval.md#命令行与高级设置) |
| `rollback_changed` | 重新预览撤回清单，核对条目和摘要。CLI 单独运行 `rollback PLAN_ID` 也会以此码要求确认 |
| `target_changed` | 目标的内容、文件身份或路径映射与预期不同。保留现有文件，检查其他程序的改动和存储映射，再核对计划 |

## 模型连接测试

`no_tool_call` 表示模型直接回答了测试请求，可以重试或换模型。`no_tool_support` 表示服务拒绝工具参数，请核对预设、端点和模型是否支持工具调用。在「设置 → AI 助手」核对服务地址和模型名称，再点击「测试并使用」。测试通过后，对话即使用选定的后端。

## 存储离线

`mediaagent storage` 中某个根目录为 `online: false`：

- `storage_unavailable`：目录无法访问，或挂载标记文件不存在。确认宿主机上的挂载正常、Compose 中的绑定路径正确，并在该根目录下创建 `[mount_markers]` 指定的标记文件。
- `unsafe_path`：根目录或它的某一级父目录是符号链接或其他重解析点。请直接挂载真实目录。

存储不可用时，相关任务会进入 `WAITING_EVENT` 并持续重试，存储恢复后自动继续。挂载重新连接后，必要时重启容器。

## 无法新建硬链接

首次引导的「媒体库」步骤会按下载源检查硬链接。图中的 `/volume1/downloads` 和 `/volume1/media` 虽然都在 `/volume1` 下，却分别挂载到了容器里。选「硬链接」后出现叉号时，展开「技术详情」查看挂载示例。示例假设下载目录和媒体库都在 `/volume1/data` 下，请先核对自己的目录结构。

![来自不同挂载的下载源和媒体库无法创建硬链接](../images/guide/04-separate-mounts.png)

`hardlink_cross_mount` 的提示会指出下载源和媒体库，以及发现问题的阶段。

- **预检发现挂载 ID 不同。** Docker 会把单独绑定的下载源和媒体库视为两个挂载，即使它们在宿主机的同一块磁盘上。把共同的上级目录整体可写挂载，例如 `/volume1/data:/data`，然后重建相应容器。
- **创建硬链接时返回 `EXDEV`。** 先检查两端是否分别挂载。若已经整体绑定了 `/data`，再检查下载源和媒体库是否跨文件系统。Btrfs 上即使挂载 ID 相同，不同子卷之间也无法创建硬链接。要使用硬链接，请让两端位于同一文件系统、同一 Btrfs 子卷内。也可以改用 `[library] link_mode = "symlink"`，并确保 Plex 和 TMM 都能访问下载源。

运行 `mediaagent config check` 可重新检查根目录的挂载。用 `mediaagent jobs status JOB_ID` 查看等待处理的步骤。

- **`NEEDS_INPUT / plan`**：修正挂载或改用软链接后，用 `mediaagent jobs resume JOB_ID` 重新规划，再审阅计划。
- **`NEEDS_INPUT / apply`**：原计划保留了已执行条目的记录。要继续使用硬链接，请修复挂载并保留原配置和文件路径，然后用 `mediaagent jobs resume JOB_ID` 续跑原计划。要改用软链接，请先在任务历史中预览并撤回原计划，再更改链接方式并恢复任务。CLI 可先用 `mediaagent rollback PLAN_ID` 预览，核对文件后用 `mediaagent rollback PLAN_ID --digest 摘要` 确认。
- **撤回中断**时，用 `mediaagent jobs resume JOB_ID` 继续核验并撤回原计划的剩余链接。若任务停在 `NEEDS_INPUT / rollback`，请核对目标文件，在任务详情中重试或重新预览撤回清单。尚未建成链接的源文件即使已变化，也可以撤回其他已核实的链接。
- **待批准的旧计划**在存储路径变更或成功撤回后，可以用同一命令为原任务的文件重新规划。人工任务需要批准新计划。如果文件仍由另一任务处理，提示会指出该任务。等它执行或撤回后再重试。

单独创建的计划在更改链接方式后也需要重新生成。[路径与挂载](paths-and-mounts.md#硬链接)

## 下载器

下图来自首次引导的「连接服务」。qBittorrent 将文件下载到 `/downloads`，MediaAgent 在 `/volume1/downloads` 找到了匹配的文件。「目前没有下载使用这个位置」说明当前没有任务需要处理。「匹配到的文件夹，尚未采用」说明还没有保存这项选择。核对两个位置指向同一批文件后，点「设为下载目录」。

![下载器报告的位置与 MediaAgent 核对出的路径](../images/guide/06-download-paths.png)

完成引导后，需要调整映射时，按以下步骤操作。

1. 在「设置 → 媒体库」核对「下载目录」。如果缺少本地下载目录，点「添加文件夹」，填入名称并选择目录，点「保存下载目录」。
2. 在「设置 → 下载器」找到对应的 qBittorrent，展开「高级 · 手动路径映射」，点「自动检测路径映射」。
3. 对照示例文件核对两端路径，勾选要采用的映射后点「保存」。[路径检测与手动映射](paths-and-mounts.md)

- `authentication`：qBittorrent 登录失败。检查 `.env` 中的账号密码或凭据文件，以及 qBittorrent Web UI 的访问限制。
- `unmapped_download`：下载器报告的路径无法映射到源目录。若实例有 `qbit.实例名` PathSpace 视图，核对视图和源根目录；否则核对 `mappings` 中的远端前缀。
- `download_changed`：种子还没完成、文件清单或位置发生了变化。完成后会自动重试。
- 同步没有创建任务：若提示等待首次配置，请完成引导，或打开「下载完成后自动整理」。再核对实例的 `mappings` 或 `qbit.实例名` PathSpace 视图，并确认种子已完成且包含视频。若依赖常驻服务自动同步，还要检查 `[automation] sync_downloads` 是否开启。手动运行 `mediaagent sync` 可查看各实例的结果，已有完成事件会复用原任务。

## 任务停住了

| 状态 | 含义与处理 |
|---|---|
| 正在等待 `WAITING_EVENT` | 正在等外部服务或自动重试。临时错误最多尝试 8 次，存储不可用和模型额度不足会继续等待 |
| 需要你确认 `NEEDS_INPUT` | 核对片名、年份和季集，解决冲突或跳过对应文件。卡在刮削步骤时，修复 TMM 后点「重试」 |
| 待审批 `NEEDS_APPROVAL` | 点「审阅方案」，核对视频和字幕。要让文件入库，点「确认并整理」。也可以用 `mediaagent jobs resume JOB_ID --approve --plan PLAN_ID` |
| 失败 `FAILED` | 排除页面提示的原因后点「重试」，或运行 `mediaagent jobs resume JOB_ID` 从失败的步骤继续 |

遇到下面几种错误时，可以这样处理。

- 遇到 `permission_denied` 时，检查是否处于咨询模式。要实际整理，需开启「在媒体库创建链接」。连接 TMM 或 Plex 后，分别核对「写入海报和影片信息」和「通知 Plex 刷新」。
- 遇到 `policy_changed` 时，权限、存储或生效的自动化配置等发生了变化。整理任务请先[核对当前审批方式](#设置无法保存)，再到任务页点「按当前设置重新生成整理方案」。若是已排队的授权下载，相同实例和种子哈希会复用原任务，见[授权下载](authorized-downloads.md#提交)。
- `duplicate_media` 或 `target_conflict`：库中已有同一作品的文件，或多个源文件对应同一目标。任务回到规划步骤等待确认。
- `busy`：另一个操作正在进行，稍后会自动重试。

## 识别

- 规则结果没有被直接采用：见 `decision.rule_hints` 中每个文件的原因，含义见 [识别与核验](../concepts/recognition.md)。
- `decision_budget`：合集超出模型上下文，或模型用完了工具、轮次或时间预算。规划会自动重试一次，仍不成功时等待人工确认。可以调大后端的 `context_chars`、`max_turns` 等限制，或把合集拆小。
- `invalid_decision`：模型没有返回有效结果，处理方式同上。
- `remote_quota`：模型服务额度不足。识别路由先尝试配置的备用后端，仍然额度不足时，任务最早在 30 分钟后重试。聊天直接返回错误，不切换后端。

## TMM 与 Plex

图中的《盗梦空间》已执行整理方案，停在「刮削」。等待时间已到，TMM 仍未生成记录片名、年份等信息的资料文件（NFO）。先读「发生了什么」，再对照「可能的原因」和「解决方法」排查。

![刮削超时后的问题说明、重试和跳过按钮](../images/guide/12-scrape-failure.png)

1. 点「TMM 数据源设置」查看说明。图中的 `/volume1/media/电影` 是 MediaAgent 看到的位置。请在 TMM 中确认数据源包含同一文件夹，路径以 TMM 看到的为准。MediaAgent 默认扫描所有数据源。
2. 如果使用软链接，确认 TMM 和 Plex 能通过链接打开下载目录中的影片。如果只有部分影片缺少资料文件，请在 TMM 中逐一核对这些影片的匹配结果。
3. 修正后点「重试」（`mediaagent jobs resume JOB_ID`）。如果想先刷新和核验 Plex，点「跳过刮削，继续」（`mediaagent jobs skip-scrape JOB_ID`）。任务会标记「未刮削」。

- `tmm_pending`：TMM 正忙或任务刚提交，系统会自动复查。默认等待上限为 10 分钟，可在「设置 → 媒体服务器和刮削」调整「等待刮削的最长时间（分钟）」。
- 遇到 `scrape_failed` 或 `scrape_unresolved` 时，还可以在「设置 → 媒体服务器和刮削」点「测试刮削」。先核对确认框中的扫描范围和写入内容，再点「确认测试刮削」。如果提示文件夹内已有资料文件，测试会跳过该文件夹，保留已有资料。
- `metadata_language` 警告：刮削出的标题语言与 `[library] language` 不一致，调整 TMM 的刮削语言。
- 出现 `plex_pending` 时，Plex 尚未收录全部路径，系统会自动重试。若任务显示「还差一步」，自动核验已暂停。到「设置 → 媒体库」核对 Plex 分区的编号和文件夹路径，确认建议后点「保存媒体库」。检查 Plex 能否读取链接指向的源文件，再回到任务点「重新核验」。使用配置文件时，核对 `[plex] visible_root` 和目标媒体库的 `plex_section`。[路径与挂载](paths-and-mounts.md)

## 其他

- `Private input requires an interactive terminal`：`private-input` 必须在交互终端中运行，不要加 `-T`，也不要用管道输入。
- `missing_dependency`：缺少 7-Zip（读取 `.7z` 字幕包）、ffprobe（检查内嵌字幕轨）或 MCP 依赖。官方镜像已包含这些组件。自行安装时，在项目根目录的 Python 虚拟环境中运行 `python -m pip install ".[mcp,recognition]"` 安装 Python 依赖。另外还需安装系统程序，例如在提供相应软件包的 Debian 系统上执行 `sudo apt-get update` 和 `sudo apt-get install ffmpeg 7zip`。确认运行用户的 `PATH` 中能找到 `ffmpeg`、`ffprobe` 和 `7z` 或 `7zz`。
- **看到 `database_version`**。当前版本无法打开这个状态目录。请保留原目录，用原来的版本查看记录。要试用当前版本，请[使用独立的空状态目录](../getting-started/deploy.md#已有部署怎么试用)。
