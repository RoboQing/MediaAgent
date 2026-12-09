<!-- 本页由 scripts/gen_reference.py 生成，请修改生成脚本。 -->

# CLI 命令参考

本页根据 `mediaagent` 的参数解析器生成。单次查询或操作向标准输出写一个 JSON 值。加全局参数 `--json` 时，结果和错误各占一行，适合脚本读取；不加时结果带缩进。应用错误在标准错误的最后一行返回 JSON。`private-input` 成功时标准输出为空。参数解析错误以状态码 2 退出；加 `--json` 时返回 `invalid_arguments` 错误，否则显示用法。各命令的用法说明见[入门](../README.md#入门)和[指南](../README.md#指南)。

## 全局参数

Compose 部署请在容器内运行 CLI，例如 `docker compose exec mediaagent mediaagent config check`。宿主机安装的 CLI 会从不同目录解析相对路径，可能打开另一份状态库或媒体库，因此不支持用它直接操作部署中的 `config/config.toml`。

全局参数写在子命令之前，例如 `mediaagent --config /config/settings/config.toml jobs list`。`--json` 可以写在任意位置。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--config` | 选项 | 否 |  | 环境变量 `MEDIAAGENT_CONFIG`，未设置时为 `config.toml` |
| `--json` | 开关；配置、会话、审计和用量命令使用该开关输出 JSON | 否 |  |  |

## 命令

### `mediaagent apply`

执行已审阅的整理或链接转换计划。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |

### `mediaagent attach-subtitle`

已弃用，请改用 mediaagent upload。仍可上传支持的字幕文件或压缩包。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `filename` | 位置参数 | 是 |  |  |
| `--stdin` | 开关 | 否 |  |  |

### `mediaagent audit`

按时间倒序查看审计记录，使用 --limit 指定条数。记录只含操作和标识符。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--limit` | 选项 | 否 | 整数 | `100` |

### `mediaagent call`

按能力名称和 JSON 参数调用应用服务。用 `mediaagent call discard_setup --args '{"proposal_id":"提案ID"}'` 放弃待审或需重新创建的提案。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `capability` | 位置参数 | 是 | 任一能力名称，见[能力参考](capabilities.md) |  |
| `--args` | 选项 | 否 |  | `{}` |

### `mediaagent chat`

向配置的聊天模型发送消息，可附文件或继续已有会话。请勿在消息中粘贴凭据。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `message` | 位置参数 | 是 |  |  |
| `--session` | 选项 | 否 |  |  |
| `--turn` | 选项 | 否 |  |  |
| `--files` | 选项 | 否 |  |  |
| `--execution` | 选项 | 否 | `dry_run`、`apply` | `dry_run` |

### `mediaagent check`

分页检查媒体库中的符号链接是否可读。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--limit` | 选项 | 否 | 整数 | `100` |
| `--offset` | 选项 | 否 | 整数 | `0` |

### `mediaagent collect-mounts`

在 Docker 宿主机上收集指定容器的挂载记录。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `storage` | 位置参数 | 是 |  |  |
| `containers` | 位置参数，一个或多个 | 是 |  |  |
| `--docker` | 选项 | 否 |  | `docker` |

### `mediaagent config`

查看或编辑配置，默认以简明文本显示，使用 --json 输出能力结果。

子命令：`check`、`history`、`revert`、`set`、`show`、`unset`。

#### `mediaagent config check`

校验文件，显示错误位置。配置无效时返回非零退出码。

无参数。

#### `mediaagent config history`

按时间倒序查看配置变更，--limit 指定条数，--offset 跳过已读条目。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--limit` | 选项 | 否 | 整数 | `100` |
| `--offset` | 选项 | 否 | 整数 | `0` |

#### `mediaagent config revert`

撤回指定历史记录。相关键已变化时返回 configuration_changed。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `entry_id` | 位置参数 | 是 |  |  |
| `--confirm-redirect` | 选项，可重复 | 否 |  |  |

#### `mediaagent config set`

设置一个键。值使用 TOML 字面量，未加引号的普通单词按字符串处理。CLI 可设置 confirm 层的键，会提示该键敏感。网页修改敏感权限需在当前会话中重新验证管理员密码；凭据引用通过验证并更换凭据来修改。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `key` | 位置参数 | 是 |  |  |
| `value` | 位置参数 | 是 |  |  |
| `--confirm-redirect` | 选项，可重复 | 否 |  |  |

#### `mediaagent config show`

按 TOML 键查看生效值、权限、锁定、重启标记和文件状态。省略键可查看全部。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `key` | 位置参数，可省略 | 否 |  |  |

#### `mediaagent config unset`

从文件中删除指定的键，恢复其默认行为。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `key` | 位置参数 | 是 |  |  |
| `--confirm-redirect` | 选项，可重复 | 否 |  |  |

### `mediaagent credentials`

私密录入现有服务的新凭据并验证连接。

子命令：`set`。

#### `mediaagent credentials set`

用于 qBittorrent 实例、HTTP 模式的 TMM、Plex、TMDB 或资源源。模型凭据使用 model 和后端名称。其他单实例名称为 default。终端隐藏输入，管道按字段顺序每行读取一个值。重复 --field 可只更换指定字段。验证通过后切换引用，历史可撤回。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `kind` | 位置参数 | 是 |  |  |
| `name` | 位置参数 | 是 |  |  |
| `--field` | 选项，可重复 | 否 |  |  |

### `mediaagent discard-upload`

传入暂存附件路径和已核对的身份摘要，移除该附件。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `path` | 位置参数 | 是 |  |  |
| `identity` | 位置参数 | 是 |  |  |

### `mediaagent download-files`

列出下载文件并核对已配置的路径映射和大小。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `instance` | 位置参数 | 是 |  |  |
| `torrent_hash` | 位置参数 | 是 |  |  |
| `--limit` | 选项 | 否 | 整数 | `50` |
| `--offset` | 选项 | 否 | 整数 | `0` |

### `mediaagent goal`

创建整理任务，或通过 `--harness` 把目标交给独立的 harness。普通整理任务省略 `--files` 或传入内容为 `[]` 的文件时，会扫描所有配置的源。要限定范围，把所选视频和字幕的引用保存为非空清单，再运行 `mediaagent goal organize_and_scrape --files /config/state/refs.json --execution dry_run`。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `goal` | 位置参数 | 是 |  |  |
| `--files` | 选项 | 否 |  |  |
| `--harness` | 选项，可不带值（不带值时为空字符串） | 否 |  |  |
| `--approval` | 选项 | 否 | `manual`、`auto` |  |
| `--execution` | 选项 | 否 | `apply`、`dry_run` |  |

### `mediaagent goals`

管理交给 harness 的目标。

子命令：`approve`、`dispatch`、`serve`、`status`。

#### `mediaagent goals approve`

批准指定目标下的一项提案。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `goal_id` | 位置参数 | 是 |  |  |
| `proposal_id` | 位置参数 | 是 |  |  |

#### `mediaagent goals dispatch`

派发指定目标，省略目标 ID 时派发一个排队中的目标。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `goal_id` | 位置参数，可省略 | 否 |  |  |

#### `mediaagent goals serve`

循环派发排队中的目标。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--interval` | 选项 | 否 | 数字 | `10` |

#### `mediaagent goals status`

查看目标状态、子任务和待处理事项。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `goal_id` | 位置参数 | 是 |  |  |

### `mediaagent jobs`

查看和处理整理任务。

子命令：`approve`、`cancel`、`list`、`pending`、`resume`、`status`。

#### `mediaagent jobs approve`

逐个批准 `NEEDS_APPROVAL` 任务。`NEEDS_INPUT` 项返回 `invalid_state`。按任务顺序为每项传入一个 --plan 计划 ID 可绑定所审计划。计划已更新时，该项返回 plan_changed 和当前计划 ID。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--plan` | 选项，可重复 | 否 |  |  |
| `job_ids` | 位置参数，一个或多个 | 是 |  |  |

#### `mediaagent jobs cancel`

取消指定任务。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |

#### `mediaagent jobs list`

分页列出任务，--status 可筛选状态。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--limit` | 选项 | 否 | 整数 | `100` |
| `--offset` | 选项 | 否 | 整数 | `0` |
| `--status` | 选项 | 否 | `READY`、`RUNNING`、`WAITING_EVENT`、`NEEDS_INPUT`、`NEEDS_APPROVAL`、`DRY_RUN`、`COMPLETED`、`FAILED`、`CANCELLED` |  |

#### `mediaagent jobs pending`

列出 `NEEDS_APPROVAL` 和 `NEEDS_INPUT` 任务。前者核对后用 `jobs approve` 批准，后者按步骤用 `jobs resume --mappings` 补充映射或修正刮削问题后用 `jobs resume` 重试。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--limit` | 选项 | 否 | 整数 | `100` |
| `--offset` | 选项 | 否 | 整数 | `0` |

#### `mediaagent jobs resume`

继续任务，可在任务等待输入或执行前审批时提交映射。修改后须单独批准新计划。--approve 可配合 --plan 传入所审计划 ID。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |
| `--mappings` | 选项 | 否 |  |  |
| `--plan` | 选项 | 否 |  |  |
| `--approve` | 开关 | 否 |  |  |

#### `mediaagent jobs status`

查看指定任务的状态、步骤、计划 ID 和识别记录。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |

### `mediaagent list-uploads`

分页列出暂存附件、关联记录和身份摘要。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--limit` | 选项 | 否 | 整数 | `50` |
| `--offset` | 选项 | 否 | 整数 | `0` |

### `mediaagent mcp`

启动普通 MCP 服务或按目标会话鉴权的 MCP 服务。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--transport` | 选项 | 否 | `stdio`、`http`、`goal-http` | `stdio` |

### `mediaagent migrate`

为媒体库中已有的链接生成转换计划。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--to` | 选项 | 否 | `symlink`、`hardlink` | `symlink` |
| `--target` | 选项，可重复 | 否 |  |  |
| `--limit` | 选项 | 否 | 整数 | `100` |

### `mediaagent models`

管理模型预设、后端和连接测试。

子命令：`add`、`list`、`presets`、`test`。

#### `mediaagent models add`

从终端隐藏读取密钥，验证工具调用后一次保存后端及其凭据引用。Ollama 可留空密钥。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `name` | 位置参数 | 是 |  |  |
| `--preset` | 选项 | 是 |  |  |
| `--url` | 选项 | 否 |  |  |
| `--model` | 选项 | 是 |  |  |
| `--request-timeout` | 选项 | 否 | 数字 |  |
| `--deadline` | 选项 | 否 | 数字 |  |
| `--context-chars` | 选项 | 否 | 整数 |  |
| `--max-tokens` | 选项 | 否 | 整数 |  |
| `--max-tool-calls` | 选项 | 否 | 整数 |  |
| `--max-turns` | 选项 | 否 | 整数 |  |

#### `mediaagent models list`

指定后端名称时使用已存密钥。使用 --preset 时按需从终端隐藏读取临时密钥，--url 可覆盖预设地址。智谱返回 not_supported，请在 models add 的 --model 参数中手填模型名称。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `name` | 位置参数，可省略 | 否 |  |  |
| `--preset` | 选项 | 否 |  |  |
| `--url` | 选项 | 否 |  |  |

#### `mediaagent models presets`

列出预设 ID、接口、默认地址和模型列表路径。

无参数。

#### `mediaagent models test`

用已保存的后端或预设与临时密钥测试工具调用。失败时输出诊断并以状态码 1 退出。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `name` | 位置参数，可省略 | 否 |  |  |
| `--preset` | 选项 | 否 |  |  |
| `--url` | 选项 | 否 |  |  |
| `--model` | 选项 | 否 |  |  |

### `mediaagent notify`

按实例和种子哈希处理下载完成通知，返回对应任务。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `instance` | 位置参数 | 是 |  |  |
| `torrent_hash` | 位置参数 | 是 |  |  |

### `mediaagent path-sample`

在文件使用方的环境中读取视频样本，生成路径、大小和内容摘要收据。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `path` | 位置参数 | 是 |  |  |

### `mediaagent plan`

根据源文件清单、文件名规则和可选的人工映射生成整理计划。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `files` | 位置参数 | 是 |  |  |
| `--mappings` | 选项 | 否 |  |  |

### `mediaagent preview-subtitles`

核对字幕计划的目标状态并返回确认摘要。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |

### `mediaagent private-input`

在交互终端中录入凭据，按引用名保存，成功时标准输出为空。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `reference` | 位置参数 | 是 |  |  |

### `mediaagent recognize`

根据源文件清单生成整理计划，用法与 `plan` 相同。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `files` | 位置参数 | 是 |  |  |
| `--mappings` | 选项 | 否 |  |  |

### `mediaagent refresh`

根据计划刷新 Plex 中对应的媒体库分区。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |

### `mediaagent rollback`

撤回指定整理或链接转换计划已执行的改动。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |
| `--digest` | 选项 | 否 |  |  |
| `--yes` | 开关 | 否 |  |  |

### `mediaagent scan`

列出源目录中的媒体文件，可按目录分组创建任务。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--source` | 选项 | 否 |  |  |
| `--enqueue` | 开关 | 否 |  |  |

### `mediaagent scrape`

检查计划中的作品元数据，按需提交 TMM 刮削。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |

### `mediaagent serve`

循环同步下载器、扫描已配置的目录并推进到期任务，可选择只运行一轮。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--interval` | 选项 | 否 | 数字 | `30` |
| `--once` | 开关 | 否 |  |  |

### `mediaagent services`

管理服务连接。

子命令：`add`。

#### `mediaagent services add`

交互输入凭据，验证连接后一次保存。--settings 接受公开字段的 JSON 对象。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `kind` | 位置参数 | 是 | `qbittorrent`、`tmm`、`plex`、`tmdb`、`resource_source` |  |
| `name` | 位置参数 | 是 |  |  |
| `--url` | 选项 | 是 |  |  |
| `--settings` | 选项 | 否 |  | `{}` |

### `mediaagent sessions`

管理聊天会话，默认输出简明文本，使用 --json 输出完整结果。

子命令：`delete`、`list`、`rename`、`show`。

#### `mediaagent sessions delete`

删除指定会话和历史。会话有运行中的轮次时无法删除。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `session` | 位置参数 | 是 |  |  |

#### `mediaagent sessions list`

按最近活动列出会话。可按标题筛选，使用 --limit 和 --offset 分页。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--query` | 选项 | 否 |  | `` |
| `--limit` | 选项 | 否 | 整数 | `50` |
| `--offset` | 选项 | 否 | 整数 | `0` |

#### `mediaagent sessions rename`

更改会话标题，最多 80 个可打印字符。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `session` | 位置参数 | 是 |  |  |
| `title` | 位置参数 | 是 |  |  |

#### `mediaagent sessions show`

查看最近一页消息和正在运行的轮次。使用返回的 --before 游标查看更早的一页。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `session` | 位置参数 | 是 |  |  |
| `--limit` | 选项 | 否 | 整数 | `20` |
| `--before` | 选项 | 否 |  |  |

### `mediaagent show`

显示计划中的文件、目标路径和核对信息。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |

### `mediaagent storage`

检查源目录与媒体库的在线状态和剩余空间。

无参数。

### `mediaagent sync`

同步已配置路径映射或视图的下载器，返回任务 ID 和各实例的错误。

无参数。

### `mediaagent tick`

推进一轮已到期任务。

无参数。

### `mediaagent upload`

从文件或标准输入流式上传附件，返回 uploads 引用，供聊天或 harness 检查。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `filename` | 位置参数 | 是 |  |  |
| `--stdin` | 开关 | 否 |  |  |

### `mediaagent usage`

按 UTC 日期（含两端）查看用量与美元估算费用。默认本月至今。--by model 按提供商和模型分组，--json 返回含未知价格和用量标志的明细、今日与本月汇总。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--since` | 选项 | 否 |  |  |
| `--until` | 选项 | 否 |  |  |
| `--by` | 选项 | 否 | `day`、`model`、`purpose` | `day` |

### `mediaagent validate`

核验计划并检查文件冲突，可选择扫描整个媒体库。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |
| `--full-scan` | 开关 | 否 |  |  |

### `mediaagent verify`

核对 Plex 是否已收录计划中的路径和对应作品。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |

### `mediaagent web`

启动 WebUI 服务；加 `reset-password` 时在交互终端中重置管理员密码，并使所有登录会话失效。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `action` | 位置参数，可省略 | 否 | `reset-password` |  |
