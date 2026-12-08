<!-- 本页由 scripts/gen_reference.py 生成，请修改生成脚本。 -->

# CLI 命令参考

本页根据 `mediaagent` 的参数解析器生成。单次查询或操作通常输出 JSON。`private-input` 成功时标准输出为空。参数解析错误显示用法并以状态码 2 退出。各命令的用法说明见[入门](../README.md#入门)和[指南](../README.md#指南)。

## 全局参数

全局参数写在子命令之前，例如 `mediaagent --config /config/config.toml jobs list`。`--json` 可以写在任意位置。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--config` | 选项 | 否 |  | 环境变量 `MEDIAAGENT_CONFIG`，未设置时为 `config.toml` |
| `--json` | 开关；单次查询或操作默认输出 JSON | 否 |  |  |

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

### `mediaagent call`

按能力名称和 JSON 参数调用应用服务。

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

逐个批准 `NEEDS_APPROVAL` 任务。`NEEDS_INPUT` 项返回 `invalid_state`。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_ids` | 位置参数，一个或多个 | 是 |  |  |

#### `mediaagent jobs cancel`

取消指定任务。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |

#### `mediaagent jobs list`

分页列出任务。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--limit` | 选项 | 否 | 整数 | `100` |
| `--offset` | 选项 | 否 | 整数 | `0` |

#### `mediaagent jobs pending`

列出 `NEEDS_APPROVAL` 和 `NEEDS_INPUT` 任务。前者核对后用 `jobs approve` 批准，后者按步骤用 `jobs resume --mappings` 补充映射或修正刮削问题后用 `jobs resume` 重试。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--limit` | 选项 | 否 | 整数 | `100` |
| `--offset` | 选项 | 否 | 整数 | `0` |

#### `mediaagent jobs resume`

继续任务，可在规划阶段提交人工映射，或批准已生成的计划。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |
| `--mappings` | 选项 | 否 |  |  |
| `--approve` | 开关 | 否 |  |  |

#### `mediaagent jobs status`

查看指定任务的状态、步骤、计划 ID 和识别记录。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |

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
