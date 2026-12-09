# 故障排查

## 先看哪里

- **任务状态：** `mediaagent jobs status JOB_ID`。`status` 和 `step` 说明任务停在哪一步，`error` 给出错误码或需要你确认的问题，`decision` 记录识别过程（见 [识别与核验](../concepts/recognition.md)），`warnings` 记录元数据语言等警告。
- **常驻服务日志：** `docker compose logs mediaagent`。`serve` 每一轮遇到的同步和扫描错误会以 JSON 输出到标准错误。
- **配置概览：** `mediaagent call setup_status`，以及 `mediaagent storage`。

命令执行中的应用错误输出 `{"error": {"code": ..., "message": ...}}`。所有错误码的含义见 [错误码](../reference/error-codes.md)。

## 设置无法保存

- **配置只读。** 先看「设置 → 关于」中的文件路径、配置权限和加载错误，或运行 `mediaagent config show --json`。旧的只读单文件挂载需要按[部署说明](../getting-started/deploy.md)换成可写目录，统一更新所有共用状态卷的容器。手改语法有误时，先按 `mediaagent config check` 提示的位置修正文件。
- **`configuration_changed`。** 查看配置历史，核对之后的手改、服务地址及凭据引用。刷新后重新审阅；提案要求重新创建时，按当前配置生成新提案。
- **确认重定向。** 复用已有凭据并更改实际端点会返回 `permission_denied` 和确认提示。核对新地址能否接收该凭据，包括 `url_env` 解析出的地址。确认无误后，在网页同意显示的具体地址并验证密码；CLI 在原命令上加 `--confirm-redirect ENDPOINT`。
- **忘记管理员密码。** 在部署目录运行 `docker compose exec web mediaagent web reset-password`，在交互提示中输入新密码。所有会话失效，使用原用户名重新登录。

## 计划或目标发生变化

| 页面提示 | 下一步 |
|---|---|
| `plan_changed` | 重新打开任务，核对当前源文件或计划。用 CLI 提交映射时，即使尚无计划，也可用 `mediaagent call get_job_status --args '{"job_id":"JOB_ID","review":true}'` 取得 `review_version`。核对后用 `mediaagent jobs resume JOB_ID --mappings mappings.json --plan REVIEW_VERSION` 提交。生成计划后用 `mediaagent show PLAN_ID` 审阅，再用 `mediaagent jobs resume JOB_ID --approve --plan PLAN_ID` 批准 |
| `rollback_changed` | 重新预览撤回清单，核对条目和摘要。CLI 单独运行 `rollback PLAN_ID` 也会以此码要求确认 |
| `target_changed` | 目标的内容、文件身份或路径映射与预期不同。保留现有文件，检查其他程序的改动和存储映射，再核对计划 |

## 模型连接测试

`no_tool_call` 表示模型直接回答了测试请求，可以重试或换模型。`no_tool_support` 表示服务拒绝工具参数，请核对预设、端点和模型是否支持工具调用。两种情况都应重新通过「设置 → 模型」的连接测试，再将它设为对话后端。

## 存储离线

`mediaagent storage` 中某个根目录为 `online: false`：

- `storage_unavailable`：目录无法访问，或挂载标记文件不存在。确认宿主机上的挂载正常、Compose 中的绑定路径正确，并在该根目录下创建 `[mount_markers]` 指定的标记文件。
- `unsafe_path`：根目录或它的某一级父目录是符号链接或其他重解析点。请直接挂载真实目录。

存储不可用时，相关任务会进入 `WAITING_EVENT` 并持续重试，存储恢复后自动继续。挂载重新连接后，必要时重启容器。

## 下载器

- `authentication`：qBittorrent 登录失败。检查 `.env` 中的账号密码或凭据文件，以及 qBittorrent Web UI 的访问限制。
- `unmapped_download`：下载器报告的路径无法映射到源目录。若实例有 `qbit.实例名` PathSpace 视图，核对视图和源根目录；否则核对 `mappings` 中的远端前缀。
- `download_changed`：种子还没完成、文件清单或位置发生了变化。完成后会自动重试。
- 同步没有创建任务：先核对实例的 `mappings` 或 `qbit.实例名` PathSpace 视图，并确认种子已完成且包含视频。若依赖常驻服务自动同步，还要检查 `[automation] sync_downloads` 是否开启。手动运行 `mediaagent sync` 可查看各实例的结果，已有完成事件会复用原任务。

## 任务停住了

| 状态 | 含义与处理 |
|---|---|
| `WAITING_EVENT` | 在等待外部条件或自动重试，`error` 为原因。暂时性错误最多尝试 8 次，间隔从 2 秒起逐次翻倍；存储不可用和模型额度不足会一直等待 |
| `NEEDS_INPUT` | 需要你确认。先查看 `error` 或 `decision`。规划缺少映射时，用 `jobs resume JOB_ID --mappings mappings.json` 补充。若进入 `NEEDS_APPROVAL`，再按下一行核对并批准。库中已有冲突时先核对冲突项。刮削步骤中修正 TMM 后用 `jobs resume JOB_ID` 重新提交 |
| `NEEDS_APPROVAL` | 用 `mediaagent show PLAN_ID` 审阅计划，核对任务的 `body.task_policy.execution` 后，再用 `jobs resume JOB_ID --approve` 批准 |
| `FAILED` | 重试用尽或遇到无法自动恢复的错误。排除原因后，`jobs resume JOB_ID` 从失败的步骤重新开始 |

常见原因：

- `permission_denied`：缺少对应的权限，或处于 `consult` 模式。完整流程需要 `create_links`、`scrape_metadata` 和 `refresh_plex`。
- `policy_changed`：权限、存储或生效的自动化配置等发生了变化。建链计划须按当前配置重新生成。若是已排队的授权下载，相同实例和种子哈希会复用原任务，见[授权下载](authorized-downloads.md#提交)。
- `duplicate_media` 或 `target_conflict`：库中已有同一作品的文件，或多个源文件对应同一目标。任务回到规划步骤等待确认。
- `busy`：另一个操作正在进行，稍后会自动重试。

## 识别

- 规则结果没有被直接采用：见 `decision.rule_hints` 中每个文件的原因，含义见 [识别与核验](../concepts/recognition.md)。
- `decision_budget`：合集超出模型上下文，或模型用完了工具、轮次或时间预算。规划会自动重试一次，仍不成功时等待人工确认。可以调大后端的 `context_chars`、`max_turns` 等限制，或把合集拆小。
- `invalid_decision`：模型没有返回有效结果，处理方式同上。
- `remote_quota`：模型服务额度不足。识别路由先尝试配置的备用后端，仍然额度不足时，任务最早在 30 分钟后重试。聊天直接返回错误，不切换后端。

## TMM 与 Plex

- `tmm_pending`：TMM 正忙或刚提交，任务最早在 15 秒后再次检查。实际检查时间还取决于 `serve --interval`、当前轮次的耗时和队列长度。
- `scrape_failed` 或 `scrape_unresolved`：重试后 TMM 仍未生成匹配的 NFO。检查 TMM 能否看到媒体库（`[tmm] visible_root`）、TMM 的刮削语言是否与 `setup_status` 的 `metadata_language` 一致，修正后 `jobs resume JOB_ID`。
- `metadata_language` 警告：刮削出的标题语言与 `[library] language` 不一致，调整 TMM 的刮削语言。
- `plex_pending`：Plex 尚未收录全部路径，会自动重试。持续失败时检查 `[plex] visible_root` 和 `sections`，以及 Plex 是否能读到链接指向的源文件（见 [路径与挂载](paths-and-mounts.md)）。

## 其他

- `Private input requires an interactive terminal`：`private-input` 必须在交互终端中运行，不要加 `-T`，也不要用管道输入。
- `missing_dependency`：缺少 7-Zip（读取 `.7z` 字幕包）、ffprobe（检查内嵌字幕轨）或 MCP 依赖。官方镜像已包含这些组件。自行安装时，在项目根目录的 Python 虚拟环境中运行 `python -m pip install ".[mcp,recognition]"` 安装 Python 依赖。另外还需安装系统程序，例如在提供相应软件包的 Debian 系统上执行 `sudo apt-get update` 和 `sudo apt-get install ffmpeg 7zip`。确认运行用户的 `PATH` 中能找到 `ffmpeg`、`ffprobe` 和 `7z` 或 `7zz`。
- `database_version`：状态数据库由更新版本的 MediaAgent 创建。请使用相同或更新的版本，不要降级。
