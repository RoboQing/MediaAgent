<!-- 本页由 scripts/gen_reference.py 生成，请修改生成脚本。 -->

# 能力与 MCP 工具参考

本页由 `scripts/gen_reference.py` 根据能力注册表生成。每项能力是一个应用服务方法，参数校验、策略检查和文件操作都在服务内完成；同一能力通过不同接入方式提供给不同的受众。本地 CLI 可用 `mediaagent call 能力名 --args '{...}'` 按名称选择能力。

## 受众

| 受众 | 提供给 |
| --- | --- |
| `operator` | 本地 CLI（`mediaagent call`），所有能力都包含 |
| `web` | WebUI，等于 operator 去掉内部调度和目标会话专用能力 |
| `mcp` | 普通 MCP 客户端（`mediaagent mcp`，stdio 或 http） |
| `chat` | 聊天助手（`mediaagent chat`） |
| `planner` | 识别后端，以及目标 MCP（`mediaagent mcp --transport goal-http`） |
| `goal` | 绑定到已认证 harness 会话的目标 MCP（`mediaagent mcp --transport goal-http`） |

MCP 工具名与能力名相同，参数即下表中的参数。`mediaagent mcp` 提供受众包含 `mcp` 的能力；`--transport goal-http` 向已认证的 harness 会话提供受众包含 `planner` 或 `goal` 的能力。

`submit_organization` 和 `queue_harness_goal` 需要正在进行的聊天轮次。`goal_context` 和 `goal_propose_*` 需要有效的目标会话。直接用 CLI 调用这些能力会因缺少上下文而被拒绝。

## 副作用

- 只读（`read`）：只读取状态或外部信息。
- 提议（`propose`）：记录计划、提案或任务，等待批准或按配置的策略执行。
- 变更（`mutate`）：改动文件、外部服务或已生效的配置。

## 总览

| 能力 | 副作用 | operator | web | mcp | chat | planner | goal |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [`apply_plan`](#apply_plan) | 变更 | ✓ | ✓ |  |  |  |  |
| [`apply_subtitle_plan`](#apply_subtitle_plan) | 变更 | ✓ | ✓ |  |  |  |  |
| [`approve_goal_proposal`](#approve_goal_proposal) | 变更 | ✓ | ✓ |  |  |  |  |
| [`approve_jobs`](#approve_jobs) | 变更 | ✓ | ✓ |  |  |  |  |
| [`approve_setup`](#approve_setup) | 变更 | ✓ | ✓ |  |  |  |  |
| [`cancel_task`](#cancel_task) | 变更 | ✓ | ✓ | ✓ |  |  |  |
| [`chat`](#chat) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`check_links`](#check_links) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`compare_episode_titles`](#compare_episode_titles) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`create_harness_goal`](#create_harness_goal) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`create_plan`](#create_plan) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`discover_subtitles`](#discover_subtitles) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`dispatch_harness_goal`](#dispatch_harness_goal) | 变更 | ✓ |  |  |  |  |  |
| [`find_missing_episodes`](#find_missing_episodes) | 只读 | ✓ | ✓ | ✓ |  |  | ✓ |
| [`get_chat_turn`](#get_chat_turn) | 只读 | ✓ | ✓ |  |  |  |  |
| [`get_episode_group`](#get_episode_group) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`get_episode_groups`](#get_episode_groups) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`get_episodes`](#get_episodes) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`get_harness_goal`](#get_harness_goal) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`get_job_status`](#get_job_status) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`get_plan`](#get_plan) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`get_setup_proposal`](#get_setup_proposal) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`goal_context`](#goal_context) | 只读 | ✓ |  |  |  |  | ✓ |
| [`goal_propose_conversion`](#goal_propose_conversion) | 提议 | ✓ |  |  |  |  | ✓ |
| [`goal_propose_download`](#goal_propose_download) | 提议 | ✓ |  |  |  |  | ✓ |
| [`goal_propose_organization`](#goal_propose_organization) | 提议 | ✓ |  |  |  |  | ✓ |
| [`goal_propose_subtitles`](#goal_propose_subtitles) | 提议 | ✓ |  |  |  |  | ✓ |
| [`inspect_collection`](#inspect_collection) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`inspect_download`](#inspect_download) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`inspect_movie`](#inspect_movie) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`inspect_paths`](#inspect_paths) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`inspect_qbit_paths`](#inspect_qbit_paths) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`inspect_series`](#inspect_series) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`inspect_subtitle_inputs`](#inspect_subtitle_inputs) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`inspect_uploads`](#inspect_uploads) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`library_search`](#library_search) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`list_downloads`](#list_downloads) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`list_goals`](#list_goals) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`list_jobs`](#list_jobs) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`list_pending_approvals`](#list_pending_approvals) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`list_seasons`](#list_seasons) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`list_setup_proposals`](#list_setup_proposals) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`list_sources`](#list_sources) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`mapping_history`](#mapping_history) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`migrate_links`](#migrate_links) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`notify_download`](#notify_download) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`probe_source_media`](#probe_source_media) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`probe_subtitle_tracks`](#probe_subtitle_tracks) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`propose_credential_rotation`](#propose_credential_rotation) | 提议 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`propose_service`](#propose_service) | 提议 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`propose_subtitles`](#propose_subtitles) | 提议 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`queue_harness_goal`](#queue_harness_goal) | 提议 | ✓ | ✓ |  | ✓ |  |  |
| [`refresh_library`](#refresh_library) | 变更 | ✓ | ✓ |  |  |  |  |
| [`resume_task`](#resume_task) | 变更 | ✓ | ✓ |  |  |  |  |
| [`rollback`](#rollback) | 变更 | ✓ | ✓ |  |  |  |  |
| [`rollback_setup`](#rollback_setup) | 变更 | ✓ | ✓ |  |  |  |  |
| [`run_worker_once`](#run_worker_once) | 变更 | ✓ |  |  |  |  |  |
| [`scan`](#scan) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`scrape_media`](#scrape_media) | 变更 | ✓ | ✓ |  |  |  |  |
| [`search_metadata`](#search_metadata) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`search_resources`](#search_resources) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`setup_status`](#setup_status) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`start_chat`](#start_chat) | 提议 | ✓ | ✓ |  |  |  |  |
| [`storage_status`](#storage_status) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`submit_downloads`](#submit_downloads) | 变更 | ✓ | ✓ |  |  |  |  |
| [`submit_goal`](#submit_goal) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`submit_organization`](#submit_organization) | 提议 | ✓ | ✓ |  | ✓ |  |  |
| [`subtitle_inventory`](#subtitle_inventory) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`suggest_mounts`](#suggest_mounts) | 只读 | ✓ | ✓ |  | ✓ |  |  |
| [`sync`](#sync) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`tick`](#tick) | 变更 | ✓ |  |  |  |  |  |
| [`validate_plan`](#validate_plan) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`verify_library`](#verify_library) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`verify_path_sample`](#verify_path_sample) | 变更 | ✓ | ✓ |  |  |  |  |
| [`web_overview`](#web_overview) | 只读 | ✓ | ✓ |  |  |  |  |

## 能力

### `apply_plan`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：执行指定的整理或链接转换计划。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |

### `apply_subtitle_plan`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：执行字幕计划，把已核对的字幕复制到目标视频旁。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |

### `approve_goal_proposal`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：批准指定目标下的一项字幕、链接转换或下载提案。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `goal_id` | `string` | 是 |  |
| `proposal_id` | `string` | 是 |  |

### `approve_jobs`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：逐个批准等待审批的任务，分别返回任务或错误。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_ids` | `array<string>` | 是 | `{"minItems": 1}` |

### `approve_setup`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：验证并启用指定的配置提案。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `proposal_id` | `string` | 是 |  |

### `cancel_task`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`、`mcp`
- 说明：取消指定任务。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_id` | `string` | 是 |  |

### `chat`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`
- 说明：发送聊天消息，返回回复和本轮工具调用记录。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `message` | `string` | 是 |  |
| `session` | `string` | 否 |  |
| `turn` | `string` | 否 |  |
| `files` | `array<object>` | 否 | 结构见下方 |
| `execution` | `string` | 否 | `{"enum": ["dry_run", "apply"]}` |

`files` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "path": {
        "type": "string"
      },
      "root": {
        "type": "string"
      }
    },
    "required": [
      "root",
      "path"
    ],
    "type": "object"
  }
}
```

### `check_links`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`
- 说明：分页列出媒体库符号链接及其可读状态。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `limit` | `integer` | 否 |  |
| `offset` | `integer` | 否 |  |

### `compare_episode_titles`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：按集 ID 对照 TMDB 两种语言记录中的标题、日期和编号。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `tmdb_id` | `integer` | 是 | `{"minimum": 1}` |
| `season` | `integer` | 是 |  |
| `alternate_language` | `string` | 否 |  |
| `limit` | `integer` | 否 | `{"maximum": 50, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |

### `create_harness_goal`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`
- 说明：创建交给独立 harness 的目标，并记录其执行策略。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `objective` | `string` | 是 |  |
| `backend` | `string` | 否 |  |
| `files` | `array<object>` | 否 | 结构见下方 |
| `approval` | `string` | 否 | `{"enum": ["auto", "manual"]}` |
| `execution` | `string` | 否 | `{"enum": ["apply", "dry_run"]}` |

`files` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "path": {
        "type": "string"
      },
      "root": {
        "type": "string"
      }
    },
    "required": [
      "root",
      "path"
    ],
    "type": "object"
  }
}
```

### `create_plan`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`
- 说明：根据源文件引用和可选的人工映射生成整理计划。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | 结构见下方 |
| `mappings` | `array<object>` | 否 |  |

`files` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "path": {
        "type": "string"
      },
      "root": {
        "type": "string"
      }
    },
    "required": [
      "root",
      "path"
    ],
    "type": "object"
  }
}
```

### `discover_subtitles`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`goal`
- 说明：在指定源目录查找字幕文件和字幕压缩包。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `source` | `string` | 是 |  |
| `directory` | `string` | 否 |  |
| `limit` | `integer` | 否 |  |
| `offset` | `integer` | 否 |  |

### `dispatch_harness_goal`

- 副作用：变更（`mutate`）
- 受众：`operator`
- 说明：向配置的 runner 派发一个排队中的目标。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `goal_id` | `string` | 否 |  |

### `find_missing_episodes`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`goal`
- 说明：对照已拥有的集数，列出指定季已播出但缺少的集。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `tmdb_id` | `integer` | 是 |  |
| `season` | `integer` | 是 |  |
| `present` | `array<integer>` | 是 |  |

### `get_chat_turn`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：读取聊天轮次的状态、工具步骤摘要和最终回复。摘要只包含工具名、状态和可公开的对象标识。传入已读事件序号 after 可只取后续事件；较早的事件已截断时会返回 events_truncated。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `session` | `string` | 是 |  |
| `turn` | `string` | 是 |  |
| `after` | `integer` | 否 | `{"minimum": 0}` |

### `get_episode_group`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：查看某个 TMDB 剧集分组的顺序与季集编号。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `group_id` | `string` | 是 |  |

### `get_episode_groups`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：列出一部剧在 TMDB 中登记的替代分组或播出顺序。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `tmdb_id` | `integer` | 是 | `{"minimum": 1}` |

### `get_episodes`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：分页读取指定季的 TMDB 剧集记录。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `tmdb_id` | `integer` | 是 |  |
| `season` | `integer` | 是 |  |
| `limit` | `integer` | 否 |  |
| `offset` | `integer` | 否 |  |

### `get_harness_goal`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：查看目标、子任务进度和待处理事项。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `goal_id` | `string` | 是 |  |

### `get_job_status`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：查看任务状态、步骤、识别依据和警告。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_id` | `string` | 是 |  |

### `get_plan`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`
- 说明：读取指定计划的内容和状态。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |

### `get_setup_proposal`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`goal`
- 说明：查看指定配置提案及拟议变更。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `proposal_id` | `string` | 是 |  |

### `goal_context`

- 副作用：只读（`read`）
- 受众：`operator`、`goal`
- 说明：读取当前目标、允许整理的文件及执行策略。

无参数。

### `goal_propose_conversion`

- 副作用：提议（`propose`）
- 受众：`operator`、`goal`
- 说明：为当前目标提出指定条目的链接转换计划。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `targets` | `array<string>` | 是 |  |
| `to` | `string` | 是 | `{"enum": ["hardlink", "symlink"]}` |

### `goal_propose_download`

- 副作用：提议（`propose`）
- 受众：`operator`、`goal`
- 说明：按资源 ID 为当前目标提出授权下载申请并检查策略。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `resource_id` | `string` | 是 |  |

### `goal_propose_organization`

- 副作用：提议（`propose`）
- 受众：`operator`、`goal`
- 说明：为当前目标中的文件创建整理任务。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | 结构见下方 |

`files` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "path": {
        "type": "string"
      },
      "root": {
        "type": "string"
      }
    },
    "required": [
      "root",
      "path"
    ],
    "type": "object"
  }
}
```

### `goal_propose_subtitles`

- 副作用：提议（`propose`）
- 受众：`operator`、`goal`
- 说明：为当前目标生成待批准的字幕计划。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | 结构见下方 |
| `mappings` | `array<object>` | 是 | 结构见下方 |

`files` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "path": {
        "type": "string"
      },
      "root": {
        "type": "string"
      }
    },
    "required": [
      "root",
      "path"
    ],
    "type": "object"
  }
}
```

`mappings` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "input": {
        "type": "integer"
      },
      "language": {
        "type": "string"
      },
      "member": {
        "type": "string"
      },
      "video": {
        "type": "string"
      }
    },
    "required": [
      "input",
      "member",
      "video",
      "language"
    ],
    "type": "object"
  }
}
```

### `inspect_collection`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`goal`
- 说明：分页查看一个源目录中的文件及其文件名解析结果。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `source` | `string` | 是 |  |
| `directory` | `string` | 否 |  |
| `limit` | `integer` | 否 |  |
| `offset` | `integer` | 否 |  |

### `inspect_download`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：检查指定种子是否可归档，读取完成事件及文件清单。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `instance` | `string` | 是 |  |
| `torrent_hash` | `string` | 是 |  |

### `inspect_movie`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：读取候选电影的原名、上映日期和片长，用于核对片源。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `tmdb_id` | `integer` | 是 | `{"minimum": 1}` |

### `inspect_paths`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：查看挂载证据推导出的候选路径与建链条件。

无参数。

### `inspect_qbit_paths`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：用种子文件清单抽查候选路径，返回匹配的样本数。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `instance` | `string` | 是 |  |
| `torrent_hash` | `string` | 是 |  |

### `inspect_series`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：查看候选剧集的标题、季集资料和相关媒体库路径。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `tmdb_id` | `integer` | 是 | `{"minimum": 1}` |
| `seasons` | `array<integer>` | 是 | `{"items": {"minimum": 0, "type": "integer"}, "maxItems": 4, "minItems": 1}` |

### `inspect_subtitle_inputs`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`goal`
- 说明：检查字幕输入，列出字幕文件或压缩包成员。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | 结构见下方 |
| `limit` | `integer` | 否 |  |
| `offset` | `integer` | 否 |  |

`files` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "path": {
        "type": "string"
      },
      "root": {
        "type": "string"
      }
    },
    "required": [
      "root",
      "path"
    ],
    "type": "object"
  }
}
```

### `inspect_uploads`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`goal`
- 说明：按内容识别附件类型，列出压缩包成员，或返回最多 2 KiB 的不可信文本预览。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | 结构见下方 |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |

`files` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "path": {
        "type": "string"
      },
      "root": {
        "type": "string"
      }
    },
    "required": [
      "root",
      "path"
    ],
    "type": "object"
  }
}
```

### `library_search`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：按路径关键词分页查找媒体库文件。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `query` | `string` | 否 |  |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |

### `list_downloads`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：从新到旧列出种子，并附上已关联的任务 ID 和状态。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `instance` | `string` | 是 |  |
| `state` | `string` | 否 | 结构见下方 |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |

`state` 的结构：

```json
{
  "enum": [
    "active",
    "all",
    "completed",
    "downloading",
    "errored",
    "inactive",
    "paused",
    "seeding",
    "stalled",
    "stopped"
  ]
}
```

### `list_goals`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`
- 说明：从新到旧列出目标、整体状态及待处理事项数。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |

### `list_jobs`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`
- 说明：分页列出任务及其状态。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `limit` | `integer` | 否 |  |
| `offset` | `integer` | 否 |  |

### `list_pending_approvals`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`
- 说明：分页列出等待批准或需要补充信息的任务。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `limit` | `integer` | 否 |  |
| `offset` | `integer` | 否 |  |

### `list_seasons`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：列出指定剧集的季号、名称、集数和播出日期。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `tmdb_id` | `integer` | 是 | `{"minimum": 1}` |

### `list_setup_proposals`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`
- 说明：从新到旧列出配置提案及其待批准、已生效或已被取代的状态。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `status` | `string` | 否 | `{"enum": ["NEEDS_APPROVAL", "APPLIED", "SUPERSEDED"]}` |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |

### `list_sources`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`goal`
- 说明：列出已配置的源标识。

无参数。

### `mapping_history`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：按源和关键词查找以往确认的文件映射。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `source` | `string` | 是 |  |
| `query` | `string` | 是 |  |
| `limit` | `integer` | 否 | `{"maximum": 25, "minimum": 1}` |

### `migrate_links`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`
- 说明：为媒体库已有链接生成硬链接或符号链接转换计划。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `limit` | `integer` | 否 |  |
| `to` | `string` | 否 | `{"enum": ["symlink", "hardlink"]}` |
| `targets` | `array<string>` | 否 | `{"maxItems": 2000}` |

### `notify_download`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`
- 说明：处理指定种子的完成通知，返回对应的整理任务。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `instance` | `string` | 是 |  |
| `torrent_hash` | `string` | 是 |  |

### `probe_source_media`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：读取最多四个指定源视频的时长、章节和轨道信息。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `source` | `string` | 是 |  |
| `paths` | `array<string>` | 是 | `{"maxItems": 4, "minItems": 1}` |

### `probe_subtitle_tracks`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：检查媒体库视频的内嵌字幕轨。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `video` | `string` | 是 |  |

### `propose_credential_rotation`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：为已有集成生成使用新凭据引用的提案，供管理员录入、验证和批准。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `kind` | `string` | 是 | `{"enum": ["qbittorrent", "tmm", "plex"]}` |
| `name` | `string` | 是 |  |

### `propose_service`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：提出一项配置变更，供管理员核对和批准。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `kind` | `string` | 是 | 结构见下方 |
| `name` | `string` | 是 |  |
| `settings` | `object` | 是 | 结构见下方 |

`kind` 的结构：

```json
{
  "enum": [
    "qbittorrent",
    "tmm",
    "plex",
    "storage",
    "mounts",
    "automation",
    "destinations",
    "permissions"
  ]
}
```

`settings` 的结构：

```json
{
  "additionalProperties": false,
  "description": "所选集成的公开配置字段。TMM 使用 url 和 visible_root，凭据引用由系统生成。",
  "properties": {
    "approval": {
      "type": "string"
    },
    "auto_execute_tasks": {
      "type": "boolean"
    },
    "category": {
      "type": "string"
    },
    "copy_subtitles": {
      "type": "boolean"
    },
    "create_links": {
      "type": "boolean"
    },
    "execution": {
      "type": "string"
    },
    "library": {
      "type": "string"
    },
    "mappings": {
      "items": {
        "additionalProperties": false,
        "properties": {
          "remote": {
            "type": "string"
          },
          "source": {
            "type": "string"
          }
        },
        "required": [
          "remote",
          "source"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "mode": {
      "type": "string"
    },
    "mounts": {
      "items": {
        "properties": {
          "physical": {
            "type": "string"
          },
          "service": {
            "type": "string"
          },
          "storage": {
            "type": "string"
          },
          "visible": {
            "type": "string"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "refresh_plex": {
      "type": "boolean"
    },
    "rules": {
      "items": {
        "properties": {
          "name": {
            "type": "string"
          },
          "path": {
            "type": "string"
          },
          "source": {
            "type": "string"
          },
          "tmdb_id": {
            "type": "integer"
          },
          "type": {
            "type": "string"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "scan_sources": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "scrape_metadata": {
      "type": "boolean"
    },
    "sections": {
      "properties": {
        "movie": {
          "type": "integer"
        },
        "tv": {
          "type": "integer"
        }
      },
      "type": "object"
    },
    "sources": {
      "additionalProperties": {
        "type": "string"
      },
      "type": "object"
    },
    "sync_downloads": {
      "type": "boolean"
    },
    "triggers": {
      "items": {
        "properties": {
          "approval": {
            "type": "string"
          },
          "category": {
            "type": "string"
          },
          "event": {
            "type": "string"
          },
          "execution": {
            "type": "string"
          },
          "instance": {
            "type": "string"
          },
          "source": {
            "type": "string"
          },
          "tags": {
            "items": {
              "type": "string"
            },
            "type": "array"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "url": {
      "description": "qBittorrent、TMM 或 Plex 的 HTTP 基础地址",
      "type": "string"
    },
    "visible_root": {
      "description": "TMM 或 Plex 看到的绝对路径或 UNC 路径",
      "type": "string"
    }
  }
}
```

### `propose_subtitles`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：根据字幕来源、目标视频和语言生成复制计划。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | 结构见下方 |
| `mappings` | `array<object>` | 是 | 结构见下方 |

`files` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "path": {
        "type": "string"
      },
      "root": {
        "type": "string"
      }
    },
    "required": [
      "root",
      "path"
    ],
    "type": "object"
  }
}
```

`mappings` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "input": {
        "type": "integer"
      },
      "language": {
        "type": "string"
      },
      "member": {
        "type": "string"
      },
      "video": {
        "type": "string"
      }
    },
    "required": [
      "input",
      "member",
      "video",
      "language"
    ],
    "type": "object"
  }
}
```

### `queue_harness_goal`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`chat`
- 说明：将当前聊天目标按本轮执行策略交给 harness。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 否 | 结构见下方 |
| `backend` | `string` | 否 |  |

`files` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "path": {
        "type": "string"
      },
      "root": {
        "type": "string"
      }
    },
    "required": [
      "root",
      "path"
    ],
    "type": "object"
  }
}
```

### `refresh_library`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：刷新计划中涉及的 Plex 媒体库分区。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |

### `resume_task`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：继续任务，可补充人工映射或批准计划。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_id` | `string` | 是 |  |
| `mappings` | `array<object>` | 否 |  |
| `approve` | `boolean` | 否 |  |

### `rollback`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：回滚指定整理或链接转换计划所作的改动。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |

### `rollback_setup`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：撤回指定配置提案的变更。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `proposal_id` | `string` | 是 |  |

### `run_worker_once`

- 副作用：变更（`mutate`）
- 受众：`operator`
- 说明：运行一轮同步、扫描及到期任务处理，汇总结果和错误。

无参数。

### `scan`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`
- 说明：扫描源目录，列出媒体文件或按目录创建任务。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `source` | `string` | 否 |  |
| `enqueue` | `boolean` | 否 |  |

### `scrape_media`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：核对作品元数据，按需提交 TMM 更新和刮削。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |

### `search_metadata`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：按标题、类型和可选年份搜索 TMDB。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `title` | `string` | 是 |  |
| `kind` | `string` | 否 | `{"enum": ["movie", "tv"]}` |
| `year` | `integer` | 否 |  |

### `search_resources`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`
- 说明：向配置的资源服务查询候选资源。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `query` | `string` | 是 |  |
| `limit` | `integer` | 否 |  |

### `setup_status`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：查看存储、集成、凭据就绪状态及生效策略。

无参数。

### `start_chat`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`
- 说明：在后台开始聊天轮次，立即返回会话和轮次标识，供查询进度。重试时传入相同的 session、turn 和输入可查询原轮次。同一会话已有轮次运行或后台工作线程已满时返回 busy。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `message` | `string` | 是 |  |
| `session` | `string` | 否 |  |
| `files` | `array<object>` | 否 | 结构见下方 |
| `execution` | `string` | 否 | `{"enum": ["dry_run", "apply"]}` |
| `turn` | `string` | 否 |  |

`files` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "path": {
        "type": "string"
      },
      "root": {
        "type": "string"
      }
    },
    "required": [
      "root",
      "path"
    ],
    "type": "object"
  }
}
```

### `storage_status`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：检查各存储根目录的状态（在线、离线或未配置）和剩余空间。

无参数。

### `submit_downloads`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：核验授权资源与下载策略并创建下载任务。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `resource_id` | `string` | 是 |  |

### `submit_goal`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`
- 说明：根据目标和可选的源文件清单创建整理任务。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `goal` | `string` | 是 |  |
| `files` | `array<object>` | 否 | 结构见下方 |
| `approval` | `string` | 否 | `{"enum": ["manual", "auto"]}` |
| `execution` | `string` | 否 | `{"enum": ["apply", "dry_run"]}` |

`files` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "path": {
        "type": "string"
      },
      "root": {
        "type": "string"
      }
    },
    "required": [
      "root",
      "path"
    ],
    "type": "object"
  }
}
```

### `submit_organization`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`chat`
- 说明：使用当前聊天轮次的执行策略为指定文件创建整理任务。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | 结构见下方 |

`files` 的结构：

```json
{
  "items": {
    "additionalProperties": false,
    "properties": {
      "path": {
        "type": "string"
      },
      "root": {
        "type": "string"
      }
    },
    "required": [
      "root",
      "path"
    ],
    "type": "object"
  }
}
```

### `subtitle_inventory`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`goal`
- 说明：分页列出所有视频的外置字幕和缺少的语言，筛选 `missing_external` 非空项可找出缺字幕的视频。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `directory` | `string` | 否 |  |
| `languages` | `array<string>` | 否 |  |
| `limit` | `integer` | 否 |  |
| `offset` | `integer` | 否 |  |

### `suggest_mounts`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`chat`
- 说明：为存储根目录建议 Compose 挂载及下载器、TMM、Plex 的样本核对步骤。

无参数。

### `sync`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`
- 说明：轮询下载器，按下载事件创建或复用任务。

无参数。

### `tick`

- 副作用：变更（`mutate`）
- 受众：`operator`
- 说明：执行到期任务的当前步骤。

无参数。

### `validate_plan`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`
- 说明：核验指定计划的源、目标和已有媒体冲突。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |
| `full_scan` | `boolean` | 否 |  |

### `verify_library`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`
- 说明：核对 Plex 中的收录路径与 TMDB 身份。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |

### `verify_path_sample`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：核对消费端路径收据与本地样本，并记录匹配证据。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `root` | `string` | 是 |  |
| `file` | `string` | 是 |  |
| `consumer` | `string` | 是 |  |
| `receipt` | `object` | 是 |  |

### `web_overview`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：汇总自动化策略、聊天模型可用性、集成、任务和存储状态。

无参数。
