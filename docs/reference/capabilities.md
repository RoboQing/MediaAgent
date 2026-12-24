<!-- 本页由 scripts/gen_reference.py 生成，请修改生成脚本。 -->

# 能力与 MCP 工具参考

[English](capabilities.en.md) · [用户手册](../README.md)

本页由 `scripts/gen_reference.py` 根据能力注册表生成。每项能力是一个应用服务方法，参数校验、策略检查和文件操作都在服务内完成。同一能力通过不同接入方式提供给不同的受众。本地 CLI 可用 `mediaagent call 能力名 --args '{...}'` 按名称选择能力。

## 受众

| 受众 | 提供给 |
| --- | --- |
| `operator` | 本地 CLI（`mediaagent call`），可调用标记为 operator 的能力 |
| `web` | WebUI |
| `mcp` | 普通 MCP 客户端（`mediaagent mcp`，stdio 或 http） |
| `chat` | 聊天助手（`mediaagent chat`） |
| `planner` | 识别后端，以及目标 MCP（`mediaagent mcp --transport goal-http`） |
| `goal` | 绑定到已认证 harness 会话的目标 MCP（`mediaagent mcp --transport goal-http`） |

MCP 工具名与能力名相同，参数即下表中的参数。`mediaagent mcp` 提供受众包含 `mcp` 的能力。`--transport goal-http` 向已认证的 harness 会话提供受众包含 `planner` 或 `goal` 的能力。

`submit_organization` 和 `queue_harness_goal` 需要正在进行的聊天轮次。`goal_context` 和 `goal_propose_*` 需要有效的目标会话。直接用 CLI 调用这些能力会因缺少上下文而被拒绝。

## 副作用

- 只读（`read`）：只读取状态或外部信息。
- 提议（`propose`）：记录整理方案、提案或任务，等待批准或按配置的策略执行。
- 变更（`mutate`）：改动文件、外部服务或已生效的配置。

## 总览

| 能力 | 副作用 | operator | web | mcp | chat | planner | goal |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [`adopt_download_folder`](#adopt_download_folder) | 变更 | ✓ | ✓ |  |  |  |  |
| [`apply_plan`](#apply_plan) | 变更 | ✓ | ✓ |  |  |  |  |
| [`apply_renames`](#apply_renames) | 变更 | ✓ | ✓ |  |  |  |  |
| [`apply_subtitle_plan`](#apply_subtitle_plan) | 变更 | ✓ | ✓ |  |  |  |  |
| [`approve_goal_proposal`](#approve_goal_proposal) | 变更 | ✓ | ✓ |  |  |  |  |
| [`approve_jobs`](#approve_jobs) | 变更 | ✓ | ✓ |  |  |  |  |
| [`approve_setup`](#approve_setup) | 变更 | ✓ | ✓ |  |  |  |  |
| [`browse_storage`](#browse_storage) | 只读 | ✓ | ✓ |  |  |  |  |
| [`cancel_task`](#cancel_task) | 变更 | ✓ | ✓ | ✓ |  |  |  |
| [`change_correction`](#change_correction) | 变更 | ✓ | ✓ |  |  |  |  |
| [`change_library`](#change_library) | 变更 | ✓ | ✓ |  |  |  |  |
| [`change_plugin`](#change_plugin) | 变更 | ✓ | ✓ |  |  |  |  |
| [`chat`](#chat) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`check_links`](#check_links) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`compare_episode_titles`](#compare_episode_titles) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`confirm_recognition`](#confirm_recognition) | 变更 | ✓ | ✓ |  |  |  |  |
| [`confirm_tmm_path`](#confirm_tmm_path) | 变更 | ✓ | ✓ |  |  |  |  |
| [`create_harness_goal`](#create_harness_goal) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`create_plan`](#create_plan) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`delete_chat_session`](#delete_chat_session) | 变更 | ✓ | ✓ |  |  |  |  |
| [`detect_plex_paths`](#detect_plex_paths) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`detect_qbit_mappings`](#detect_qbit_mappings) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`detect_services`](#detect_services) | 只读 | ✓ | ✓ |  |  |  |  |
| [`discard_setup`](#discard_setup) | 变更 | ✓ | ✓ |  |  |  |  |
| [`discard_upload`](#discard_upload) | 变更 | ✓ | ✓ |  |  |  |  |
| [`discover_subtitles`](#discover_subtitles) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`dispatch_harness_goal`](#dispatch_harness_goal) | 变更 | ✓ |  |  |  |  |  |
| [`find_missing_episodes`](#find_missing_episodes) | 只读 | ✓ | ✓ | ✓ |  |  | ✓ |
| [`get_chat_session`](#get_chat_session) | 只读 | ✓ | ✓ |  |  |  |  |
| [`get_chat_turn`](#get_chat_turn) | 只读 | ✓ | ✓ |  |  |  |  |
| [`get_episode_group`](#get_episode_group) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`get_episode_groups`](#get_episode_groups) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`get_episodes`](#get_episodes) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`get_guide_state`](#get_guide_state) | 只读 | ✓ | ✓ |  |  |  |  |
| [`get_harness_goal`](#get_harness_goal) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`get_job_status`](#get_job_status) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`get_plan`](#get_plan) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`get_setup_proposal`](#get_setup_proposal) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`goal_context`](#goal_context) | 只读 | ✓ |  |  |  |  | ✓ |
| [`goal_propose_conversion`](#goal_propose_conversion) | 提议 | ✓ |  |  |  |  | ✓ |
| [`goal_propose_download`](#goal_propose_download) | 提议 | ✓ |  |  |  |  | ✓ |
| [`goal_propose_organization`](#goal_propose_organization) | 提议 | ✓ |  |  |  |  | ✓ |
| [`goal_propose_subtitles`](#goal_propose_subtitles) | 提议 | ✓ |  |  |  |  | ✓ |
| [`harness_status`](#harness_status) | 只读 | ✓ | ✓ |  |  |  |  |
| [`health_report`](#health_report) | 只读 | ✓ | ✓ |  |  |  |  |
| [`inspect_collection`](#inspect_collection) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`inspect_download`](#inspect_download) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`inspect_download_files`](#inspect_download_files) | 只读 | ✓ | ✓ |  |  |  |  |
| [`inspect_library_folders`](#inspect_library_folders) | 只读 | ✓ | ✓ |  |  |  |  |
| [`inspect_movie`](#inspect_movie) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`inspect_paths`](#inspect_paths) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`inspect_qbit_paths`](#inspect_qbit_paths) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`inspect_series`](#inspect_series) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`inspect_subtitle_inputs`](#inspect_subtitle_inputs) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`inspect_tmm_source`](#inspect_tmm_source) | 只读 | ✓ | ✓ |  |  |  |  |
| [`inspect_uploads`](#inspect_uploads) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`library_search`](#library_search) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`list_audit`](#list_audit) | 只读 | ✓ | ✓ |  |  |  |  |
| [`list_backend_models`](#list_backend_models) | 只读 | ✓ | ✓ |  |  |  |  |
| [`list_chat_sessions`](#list_chat_sessions) | 只读 | ✓ | ✓ |  |  |  |  |
| [`list_downloads`](#list_downloads) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`list_goals`](#list_goals) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`list_jobs`](#list_jobs) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`list_libraries`](#list_libraries) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`list_pending_approvals`](#list_pending_approvals) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`list_pending_items`](#list_pending_items) | 只读 | ✓ | ✓ |  |  |  |  |
| [`list_plex_sections`](#list_plex_sections) | 只读 | ✓ | ✓ |  |  |  |  |
| [`list_plugins`](#list_plugins) | 只读 | ✓ | ✓ |  |  |  |  |
| [`list_seasons`](#list_seasons) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`list_setup_proposals`](#list_setup_proposals) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`list_sources`](#list_sources) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`list_uploads`](#list_uploads) | 只读 | ✓ | ✓ |  |  |  |  |
| [`mapping_history`](#mapping_history) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`migrate_links`](#migrate_links) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`model_presets`](#model_presets) | 只读 | ✓ | ✓ |  |  |  |  |
| [`model_prices`](#model_prices) | 只读 | ✓ | ✓ |  |  |  |  |
| [`notify_download`](#notify_download) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`organize_download_file`](#organize_download_file) | 提议 | ✓ | ✓ |  |  |  |  |
| [`placement_options`](#placement_options) | 只读 | ✓ | ✓ |  |  |  |  |
| [`preview_category`](#preview_category) | 只读 | ✓ | ✓ |  |  |  |  |
| [`preview_correction`](#preview_correction) | 只读 | ✓ | ✓ |  |  |  |  |
| [`preview_ignore_rules`](#preview_ignore_rules) | 只读 | ✓ | ✓ |  |  |  |  |
| [`preview_metadata`](#preview_metadata) | 只读 | ✓ | ✓ |  |  |  |  |
| [`preview_naming`](#preview_naming) | 只读 | ✓ | ✓ |  |  |  |  |
| [`preview_plugin`](#preview_plugin) | 只读 | ✓ | ✓ |  |  |  |  |
| [`preview_recognition`](#preview_recognition) | 只读 | ✓ | ✓ |  |  |  |  |
| [`preview_renames`](#preview_renames) | 只读 | ✓ | ✓ |  |  |  |  |
| [`preview_review`](#preview_review) | 只读 | ✓ | ✓ |  |  |  |  |
| [`preview_rollback`](#preview_rollback) | 只读 | ✓ | ✓ |  |  |  |  |
| [`preview_subtitle_plan`](#preview_subtitle_plan) | 只读 | ✓ | ✓ |  |  |  |  |
| [`probe_source_media`](#probe_source_media) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`probe_subtitle_tracks`](#probe_subtitle_tracks) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`propose_credential_rotation`](#propose_credential_rotation) | 提议 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`propose_service`](#propose_service) | 提议 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`propose_subtitles`](#propose_subtitles) | 提议 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`qbit_mapping_keys`](#qbit_mapping_keys) | 只读 | ✓ | ✓ |  |  |  |  |
| [`queue_harness_goal`](#queue_harness_goal) | 提议 | ✓ | ✓ |  | ✓ |  |  |
| [`refresh_library`](#refresh_library) | 变更 | ✓ | ✓ |  |  |  |  |
| [`refresh_model_prices`](#refresh_model_prices) | 变更 | ✓ | ✓ |  |  |  |  |
| [`rename_chat_session`](#rename_chat_session) | 变更 | ✓ | ✓ |  |  |  |  |
| [`replan_job`](#replan_job) | 变更 | ✓ | ✓ |  |  |  |  |
| [`resume_task`](#resume_task) | 变更 | ✓ | ✓ |  |  |  |  |
| [`rollback`](#rollback) | 变更 | ✓ | ✓ |  |  |  |  |
| [`rollback_setup`](#rollback_setup) | 变更 | ✓ | ✓ |  |  |  |  |
| [`run_worker_once`](#run_worker_once) | 变更 | ✓ |  |  |  |  |  |
| [`save_correction`](#save_correction) | 变更 | ✓ | ✓ |  |  |  |  |
| [`save_plex_libraries`](#save_plex_libraries) | 变更 | ✓ | ✓ |  |  |  |  |
| [`scan`](#scan) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`scrape_media`](#scrape_media) | 变更 | ✓ | ✓ |  |  |  |  |
| [`scrape_test_status`](#scrape_test_status) | 只读 | ✓ | ✓ |  |  |  |  |
| [`search_metadata`](#search_metadata) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`search_resources`](#search_resources) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`settings_check`](#settings_check) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`settings_history`](#settings_history) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`settings_revert`](#settings_revert) | 变更 | ✓ | ✓ |  |  |  |  |
| [`settings_show`](#settings_show) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`settings_update`](#settings_update) | 变更 | ✓ | ✓ |  |  |  |  |
| [`setup_status`](#setup_status) | 只读 | ✓ | ✓ | ✓ | ✓ |  |  |
| [`skip_scrape`](#skip_scrape) | 变更 | ✓ | ✓ |  |  |  |  |
| [`start_chat`](#start_chat) | 提议 | ✓ | ✓ |  |  |  |  |
| [`storage_status`](#storage_status) | 只读 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| [`submit_downloads`](#submit_downloads) | 变更 | ✓ | ✓ |  |  |  |  |
| [`submit_goal`](#submit_goal) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`submit_organization`](#submit_organization) | 提议 | ✓ | ✓ |  | ✓ |  |  |
| [`subtitle_inventory`](#subtitle_inventory) | 只读 | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| [`suggest_mounts`](#suggest_mounts) | 只读 | ✓ | ✓ |  | ✓ |  |  |
| [`sync`](#sync) | 提议 | ✓ | ✓ | ✓ |  |  |  |
| [`task_list_versions`](#task_list_versions) | 只读 | ✓ | ✓ |  |  |  |  |
| [`test_backend`](#test_backend) | 只读 | ✓ | ✓ |  |  |  |  |
| [`test_builtin_scrape`](#test_builtin_scrape) | 变更 | ✓ | ✓ |  |  |  |  |
| [`test_service`](#test_service) | 只读 | ✓ | ✓ |  |  |  |  |
| [`test_tmm_scrape`](#test_tmm_scrape) | 变更 | ✓ | ✓ |  |  |  |  |
| [`tick`](#tick) | 变更 | ✓ |  |  |  |  |  |
| [`update_guide_state`](#update_guide_state) | 变更 | ✓ | ✓ |  |  |  |  |
| [`usage_summary`](#usage_summary) | 只读 | ✓ | ✓ |  |  |  |  |
| [`validate_plan`](#validate_plan) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`verify_library`](#verify_library) | 只读 | ✓ | ✓ | ✓ |  |  |  |
| [`verify_path_sample`](#verify_path_sample) | 变更 | ✓ | ✓ |  |  |  |  |
| [`web_overview`](#web_overview) | 只读 | ✓ | ✓ |  |  |  |  |
| [`web_shell_status`](#web_shell_status) | 只读 | ✓ | ✓ |  |  |  |  |
| [`work_summary`](#work_summary) | 只读 | ✓ | ✓ |  |  |  |  |
| [`worker_busy`](#worker_busy) | 只读 | ✓ | ✓ |  |  |  |  |

## 能力

### `adopt_download_folder`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：保存下载目录，可同时保存对应的 qBittorrent 路径。
- 网页确认：涉及 confirm 层的变更需要最近五分钟内的管理员密码验证。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `path` | `string` | 是 |  |
| `instance` | `string` | 否 |  |
| `remote` | `string` | 否 |  |
| `expected_revision` | `string` | 否 |  |

### `apply_plan`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：执行指定的整理或链接转换方案。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |

### `apply_renames`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：按核对过的清单和摘要执行改名。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | `{"maxItems": 100, "minItems": 1}` |
| `expected_digest` | `string` | 是 |  |

### `apply_subtitle_plan`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：执行字幕整理方案，把已核对的字幕复制到目标视频旁。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |
| `expected_digest` | `string` | 否 |  |

### `approve_goal_proposal`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：批准指定目标下的一项字幕、链接转换或下载提案。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `goal_id` | `string` | 是 |  |
| `proposal_id` | `string` | 是 |  |
| `expected_digest` | `string` | 否 |  |

### `approve_jobs`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：逐个批准等待审批的任务，分别返回任务或错误。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_ids` | `array<string>` | 是 | `{"minItems": 1}` |
| `expected_plan_ids` | `object` | 否 |  |
| `expected_executions` | `object` | 否 |  |

### `approve_setup`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：批准并测试指定的配置提案，测试通过后保存。
- 网页确认：涉及 confirm 层的变更需要最近五分钟内的管理员密码验证。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `proposal_id` | `string` | 是 |  |

### `browse_storage`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：列出可选文件夹，或预览指定文件夹中的子目录和视频。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `path` | `string` | 否 |  |

### `cancel_task`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`、`mcp`
- 说明：取消指定任务。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_id` | `string` | 是 |  |

### `change_correction`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：提交原规则和设置版本，修改目标季或移除指定修正。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `rule` | `object` | 是 |  |
| `expected_revision` | `string` | 是 |  |
| `season` | `integer` | 否 | `{"maximum": 99, "minimum": 0}` |
| `remove` | `boolean` | 否 |  |

### `change_library`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：管理媒体库及默认去向。
- 网页确认：涉及 confirm 层的变更需要最近五分钟内的管理员密码验证。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `action` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `value` | `string` | 否 |  |
| `kind` | `string` | 否 |  |
| `folder` | `string` | 否 |  |

### `change_plugin`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：安装、更新、启停或移除插件。安装和更新时核对预览摘要。
- 网页确认：涉及 confirm 层的变更需要最近五分钟内的管理员密码验证。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `action` | `string` | 是 |  |
| `expected_revision` | `string` | 是 |  |
| `plugin_id` | `string` | 是 |  |
| `manifest` | `object` | 否 |  |
| `expected_digest` | `string` | 否 |  |

### `chat`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`
- 说明：返回回复和本轮工具调用记录。仅 Web 和本机管理员可指定 topic（guide 或设置页标识）和可选的设置键 field。设置会话固定主题，只有 propose 为 true 时才允许生成一项提案。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `message` | `string` | 是 |  |
| `session` | `string` | 否 |  |
| `turn` | `string` | 否 |  |
| `files` | `array<object>` | 否 | 结构见下方 |
| `execution` | `string` | 否 | `{"enum": ["dry_run", "apply"]}` |
| `topic` | `string` | 否 |  |
| `field` | `string` | 否 |  |
| `propose` | `boolean` | 否 |  |

`files` 的结构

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
- 说明：分页检查符号链接，并对照已执行的整理方案报告失效或发生变化的链接。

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

### `confirm_recognition`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：按原样确认文件的建议识别结果，与提交不变的映射相同。expected_plan_id 须使用 get_job_status 返回的 review_version；indices 省略时确认全部可确认的文件（见 confirmable）。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_id` | `string` | 是 |  |
| `expected_plan_id` | `string` | 否 |  |
| `indices` | `array<integer>` | 否 | `{"items": {"minimum": 0, "type": "integer"}, "maxItems": 2000, "minItems": 1}` |

### `confirm_tmm_path`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：检查 TMM 写入的资料文件（NFO）后启用文件夹刮削，或恢复扫描所有数据源。
- 网页确认：涉及 confirm 层的变更需要最近五分钟内的管理员密码验证。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `movie` | `string` | 否 |  |
| `tv` | `string` | 否 |  |
| `clear` | `boolean` | 否 |  |
| `expected_revision` | `string` | 否 |  |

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

`files` 的结构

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
- 说明：根据源文件引用和可选的人工映射生成整理方案。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | 结构见下方 |
| `mappings` | `array<object>` | 否 |  |

`files` 的结构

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

### `delete_chat_session`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：删除会话的轮次、历史和标题；运行中无法删除。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `session` | `string` | 是 |  |

### `detect_plex_paths`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：读取各媒体库所选 Plex 分区中已收录文件的路径和大小，在本地媒体库中核对最长的相对路径。所有匹配文件指向同一前缀时，返回 Plex 媒体库根和匹配文件数。前缀冲突时列出各自的示例。检测只读，每次整理任务仍会核对本次文件的收录情况。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `sections` | `object` | 否 |  |
| `endpoint` | `string` | 否 |  |

### `detect_qbit_mappings`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：按已完成种子的文件路径和大小检测下载源映射。至少匹配 3 个各不小于 1 MiB 的非样片视频才标为可信。结果包含匹配总数、计入置信度的视频数和无法核对的下载源。网页和本地 CLI 还会显示文件示例。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `instance` | `string` | 是 |  |
| `setup` | `boolean` | 否 |  |

### `detect_services`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：并行检查服务连接并识别固定地址上的本地服务。

无参数。

### `discard_setup`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：放弃待审或需重新创建的配置提案。已放弃（DISCARDED）的提案不能再批准。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `proposal_id` | `string` | 是 |  |

### `discard_upload`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：在暂存目录中核对文件身份并移除指定附件。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `path` | `string` | 是 |  |
| `identity` | `string` | 是 |  |

### `discover_subtitles`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`goal`
- 说明：在源目录查找字幕和压缩包。传入媒体库内的视频相对路径 `video` 可筛选该视频的候选，省略时浏览目录中的全部字幕。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `source` | `string` | 是 |  |
| `directory` | `string` | 否 |  |
| `limit` | `integer` | 否 |  |
| `offset` | `integer` | 否 |  |
| `video` | `string` | 否 |  |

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

### `get_chat_session`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：按页读取最近的会话轮次和关联条目，并返回运行中的轮次。使用 next_before 作为 before 加载更早记录。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `session` | `string` | 是 |  |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `before` | `string` | 否 |  |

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

### `get_guide_state`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：读取管理员的首次使用引导进度。

无参数。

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
| `review` | `boolean` | 否 |  |

### `get_plan`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`
- 说明：读取指定整理方案的内容和状态，可核对字幕目标是否存在或冲突。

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
- 说明：为当前目标提出指定条目的链接转换方案。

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

`files` 的结构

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
- 说明：为当前目标生成待批准的字幕整理方案。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | 结构见下方 |
| `mappings` | `array<object>` | 是 | 结构见下方 |

`files` 的结构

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

`mappings` 的结构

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

### `harness_status`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：检查已配置执行引擎的 HTTP 可达性，不派发任务。

无参数。

### `health_report`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：读取最近一次检查发现的未解决问题和修复步骤。传入 refresh=true 可重新检查。检查不完整时保留上次发现的问题。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `refresh` | `boolean` | 否 |  |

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

### `inspect_download_files`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：分页列出下载文件。`summary` 统计整次下载选中的视频，`placed` 为已核实放置的视频数，`remaining` 为剩余数，其中 `needs_review` 为需核对数。视频的 `work_row` 显示整理结果和下一步。修正识别时使用 `work_row.job_id` 和 `work_row.index`。单独整理时核对配套字幕和原任务的审批与执行方式，提交文件的 `index` 和 `selection.review_version`。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `instance` | `string` | 是 |  |
| `torrent_hash` | `string` | 是 |  |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |

### `inspect_library_folders`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：检查目录中的作品数量、建议类型和链接条件。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `path` | `string` | 是 |  |
| `links_only` | `boolean` | 否 |  |
| `language` | `string` | 否 |  |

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

`files` 的结构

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

### `inspect_tmm_source`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：根据已配置的媒体库核对 TMM 数据源并推导媒体库根目录。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `path` | `string` | 是 |  |
| `tv_path` | `string` | 否 |  |

### `inspect_uploads`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`goal`
- 说明：按内容识别附件类型，列出压缩包成员，或返回最多 2 KiB 的不可信文本预览。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | 结构见下方 |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |

`files` 的结构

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

### `list_audit`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：分页查看审计日志，凭据引用和调用参数值不显示。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |

### `list_backend_models`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：用已保存的凭据获取模型 ID 和显示名称。智谱返回 not_supported，可手填模型名称。OpenRouter 还返回每百万 token 的美元单价以及工具支持状态。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `name` | `string` | 是 |  |

### `list_chat_sessions`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：按最近活动时间列出会话，可按标题搜索。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |
| `query` | `string` | 否 |  |

### `list_downloads`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：从新到旧列出种子、关联任务 ID 和状态。可显示的保存路径见 `save_path`，映射到的下载源见 `source`。传入 `source` 或 `save_path`（路径片段）可筛选当前页。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `instance` | `string` | 是 |  |
| `state` | `string` | 否 | 结构见下方 |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |
| `source` | `string` | 否 |  |
| `save_path` | `string` | 否 |  |

`state` 的结构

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
| `status` | `string` | 否 | 结构见下方 |

`status` 的结构

```json
{
  "enum": [
    "READY",
    "RUNNING",
    "WAITING_EVENT",
    "NEEDS_INPUT",
    "NEEDS_APPROVAL",
    "DRY_RUN",
    "COMPLETED",
    "FAILED",
    "CANCELLED"
  ]
}
```

### `list_libraries`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：列出媒体库、默认媒体库和例外。

无参数。

### `list_pending_approvals`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`
- 说明：分页列出等待批准或需要补充信息的任务。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `limit` | `integer` | 否 |  |
| `offset` | `integer` | 否 |  |

### `list_pending_items`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：按待处理类别分页返回行摘要和总数。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `group` | `string` | 是 | `{"enum": ["failed", "jobs", "proposals", "decisions"]}` |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |

### `list_plex_sections`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：读取 Plex 分区的编号、名称、类型与目录。

无参数。

### `list_plugins`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：列出插件、内容和启用状态。

无参数。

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
- 说明：从新到旧列出配置提案及其待批准、已生效或已被取代的状态。服务配置已漂移的提案显示为 NEEDS_RECREATION。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `status` | `string` | 否 | 结构见下方 |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |

`status` 的结构

```json
{
  "enum": [
    "NEEDS_APPROVAL",
    "APPLIED",
    "SUPERSEDED",
    "NEEDS_RECREATION",
    "DISCARDED"
  ]
}
```

### `list_sources`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`goal`
- 说明：列出已配置的源标识。

无参数。

### `list_uploads`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：分页列出暂存附件、大小、暂存时长、关联的对话轮次和字幕整理方案，以及上传限制。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |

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
- 说明：为媒体库已有链接生成硬链接或符号链接转换方案。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `limit` | `integer` | 否 |  |
| `to` | `string` | 否 | `{"enum": ["symlink", "hardlink"]}` |
| `targets` | `array<string>` | 否 | `{"maxItems": 2000}` |

### `model_presets`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：列出模型预设的标识、显示名称、接口、默认地址和模型列表路径。

无参数。

### `model_prices`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：读取 OpenRouter 单价缓存、刷新状态和配置的覆盖值。价格单位为美元／百万 token。

无参数。

### `notify_download`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`mcp`
- 说明：处理指定种子的完成通知，返回对应的整理任务。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `instance` | `string` | 是 |  |
| `torrent_hash` | `string` | 是 |  |

### `organize_download_file`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`
- 说明：按下载文件序号和核对版本，为剩余的一个视频及配套字幕创建整理任务，返回新任务或已有任务的编号。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `instance` | `string` | 是 |  |
| `torrent_hash` | `string` | 是 |  |
| `index` | `integer` | 是 | `{"minimum": 0}` |
| `review_version` | `string` | 是 |  |

### `placement_options`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：核对链接、复制与移动的存储条件和授权。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `root` | `string` | 否 |  |
| `path` | `string` | 否 |  |

### `preview_category`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：列出分类预设和候选媒体库，可用草稿规则和 TMDB 作品试算命中条件及目标库。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `kind` | `string` | 否 |  |
| `tmdb_id` | `integer` | 否 |  |
| `source` | `string` | 否 |  |
| `rules` | `array<object>` | 否 |  |

### `preview_correction`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：向 TMDB 核对作品及季集，列出候选来源和文件名模式、同批视频的识别变化以及保存所需的 token。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_id` | `string` | 是 |  |
| `expected_plan_id` | `string` | 是 |  |
| `mapping` | `object` | 是 |  |

### `preview_ignore_rules`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：不传参数时列出当前规则、默认规则和设置版本。指定源目录后用当前或草稿规则检查视频，也可用 paths 限定文件。返回命中片段和原因，命中项排在前面。不会创建任务或保存设置。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `source` | `string` | 否 |  |
| `rules` | `array<object>` | 否 | `{"maxItems": 64}` |
| `paths` | `array<string>` | 否 | `{"maxItems": 100, "minItems": 1}` |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |
| `expected_revision` | `string` | 否 |  |

### `preview_metadata`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：预览内置写入的资料和海报。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `item` | `string` | 否 |  |

### `preview_naming`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：预览电影或剧集视频与字幕的文件名。默认使用示例，也可核对任务中的文件和可能的冲突。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `kind` | `string` | 是 | `{"enum": ["movie", "tv"]}` |
| `template` | `string` | 否 |  |
| `job_id` | `string` | 否 |  |
| `index` | `integer` | 否 | `{"minimum": 0}` |

### `preview_plugin`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：检查插件内容及版本，返回预览摘要和设置版本。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `manifest` | `object` | 是 |  |

### `preview_recognition`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：用 get_job_status 的 review_version 和一条带来源、文件版本的映射核对 TMDB 身份，预览目标和冲突。确认后通过 resume_task 提交返回的 mapping。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_id` | `string` | 是 |  |
| `expected_plan_id` | `string` | 是 |  |
| `mapping` | `object` | 是 |  |

### `preview_renames`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：预览同一目录内改名的文件清单。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | `{"maxItems": 100, "minItems": 1}` |

### `preview_review`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：预览整份审阅草稿中的视频、配套字幕、跳过项和冲突。确认并整理时提交相同的 mappings 和返回的 review_token。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_id` | `string` | 是 |  |
| `expected_plan_id` | `string` | 是 |  |
| `mappings` | `array<object>` | 是 | `{"maxItems": 2000, "minItems": 1}` |

### `preview_rollback`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：返回待撤回文件的路径、操作类型和身份标记，以及绑定该整理方案和有序清单的摘要 digest。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |
| `job_id` | `string` | 否 |  |

### `preview_subtitle_plan`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：检查字幕整理方案的每个目标，返回写入状态、确认摘要及关联的目标提案。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |

### `probe_source_media`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`、`planner`
- 说明：读取最多四个指定源视频的时长、章节和轨道信息。对于难以辨认的动画，可以对单个视频设置 `include_anidb=true`，用文件哈希查询 AniDB 发行版和分集标题，再核对 TMDB 编号。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `source` | `string` | 是 |  |
| `paths` | `array<string>` | 是 | `{"maxItems": 4, "minItems": 1}` |
| `include_anidb` | `boolean` | 否 |  |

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
- 说明：提议更换已有服务的凭据。管理员私下录入并批准后，系统测试连接，通过后保存。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `kind` | `string` | 是 | `{"enum": ["qbittorrent", "tmm", "plex", "tmdb"]}` |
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

`kind` 的结构

```json
{
  "description": "部署段须手改配置文件并重启。",
  "enum": [
    "qbittorrent",
    "tmm",
    "plex",
    "tmdb",
    "storage",
    "mounts",
    "automation",
    "destinations",
    "libraries",
    "permissions"
  ]
}
```

`settings` 的结构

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
    "defaults": {
      "properties": {
        "movie": {
          "type": "string"
        },
        "tv": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "exceptions": {
      "items": {
        "type": "object"
      },
      "type": "array"
    },
    "execution": {
      "type": "string"
    },
    "libraries": {
      "items": {
        "additionalProperties": false,
        "properties": {
          "folder": {
            "type": "string"
          },
          "name": {
            "type": "string"
          },
          "plex_section": {
            "pattern": "^(?:[1-9][0-9]{0,17}|[0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})$",
            "type": "string"
          },
          "type": {
            "enum": [
              "movie",
              "tv"
            ]
          }
        },
        "required": [
          "name",
          "folder",
          "type"
        ],
        "type": "object"
      },
      "type": "array"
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
          },
          "subfolder": {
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
      "description": "qBittorrent、TMM、Plex 或 TMDB 的 HTTP 基础地址。TMDB 留空时使用已配置的地址或默认地址。",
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
- 说明：根据字幕来源、目标视频和语言生成复制整理方案。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 是 | 结构见下方 |
| `mappings` | `array<object>` | 是 | 结构见下方 |

`files` 的结构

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

`mappings` 的结构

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

### `qbit_mapping_keys`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：按下载器的路径规则核对映射草稿，用于在网页中合并等价的远程路径。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `remotes` | `array<string>` | 是 | `{"maxItems": 32}` |

### `queue_harness_goal`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`、`chat`
- 说明：将当前聊天目标按本轮执行策略交给 harness。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `files` | `array<object>` | 否 | 结构见下方 |
| `backend` | `string` | 否 |  |

`files` 的结构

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
- 说明：刷新整理方案中涉及的 Plex 媒体库分区。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |

### `refresh_model_prices`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：检查并刷新价格缓存。每 24 小时最多尝试一次，关闭联网计价时跳过。

无参数。

### `rename_chat_session`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：修改会话标题。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `session` | `string` | 是 |  |
| `title` | `string` | 是 |  |

### `replan_job`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：按当前策略重新生成同一任务的整理方案。网页须提交正在核对的整理方案 ID。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_id` | `string` | 是 |  |
| `expected_plan_id` | `string` | 否 |  |
| `restore_index` | `integer` | 否 |  |
| `expected_source` | `string` | 否 |  |
| `current_settings` | `boolean` | 否 |  |
| `formal` | `boolean` | 否 |  |

### `resume_task`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：继续任务、保存识别修正或批准整理方案。expected_plan_id 使用审阅时的 review_version。要一次确认并整理，请提交 preview_review 核对过的 mappings、review_token、approve=true 和 expected_execution=apply。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_id` | `string` | 是 |  |
| `mappings` | `array<object>` | 否 |  |
| `approve` | `boolean` | 否 |  |
| `expected_plan_id` | `string` | 否 |  |
| `expected_execution` | `string` | 否 |  |
| `review_token` | `string` | 否 |  |

### `rollback`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：撤回已执行的整理或转换。网页确认时须将此次预览返回的 digest 传入 expected_digest；收到 rollback_changed 后须重新预览。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |
| `expected_digest` | `string` | 否 |  |
| `job_id` | `string` | 否 |  |

### `rollback_setup`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：撤回指定配置提案的变更。
- 网页确认：涉及 confirm 层的变更需要最近五分钟内的管理员密码验证。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `proposal_id` | `string` | 是 |  |

### `run_worker_once`

- 副作用：变更（`mutate`）
- 受众：`operator`
- 说明：运行一轮同步、扫描及到期任务处理，汇总结果和错误。

无参数。

### `save_correction`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：复核任务、源文件、TMDB 资料和设置版本后保存长期修正。不会修改或批准当前任务。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_id` | `string` | 是 |  |
| `expected_plan_id` | `string` | 是 |  |
| `mapping` | `object` | 是 |  |
| `token` | `string` | 是 |  |

### `save_plex_libraries`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：按 MediaAgent 媒体库名称提交 Plex 分区编号，连同核对后的媒体库根目录一起保存。接受建议路径时，请提交检测报告中的 reviewed_sections，并将建议路径作为 reviewed_path。
- 网页确认：涉及 confirm 层的变更需要最近五分钟内的管理员密码验证。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `sections` | `object` | 是 |  |
| `expected_revision` | `string` | 是 |  |
| `reviewed_path` | `string` | 否 |  |
| `accept_suggestion` | `boolean` | 否 |  |
| `apply_detected` | `boolean` | 否 |  |
| `reviewed_sections` | `object` | 否 |  |
| `endpoint` | `string` | 否 |  |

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

### `scrape_test_status`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：查看最近一次测试刮削的排队状态或结果。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `item` | `string` | 否 |  |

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

### `settings_check`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：校验当前文件并显示错误位置。

无参数。

### `settings_history`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：按时间倒序查看设置变更及旧版审计记录。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `limit` | `integer` | 否 | `{"maximum": 100, "minimum": 1}` |
| `offset` | `integer` | 否 | `{"minimum": 0}` |
| `prefixes` | `array<string>` | 否 |  |

### `settings_revert`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：当前值仍符合历史记录时，恢复该记录修改前的值。
- 网页确认：涉及 confirm 层的变更需要最近五分钟内的管理员密码验证。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `entry_id` | `string` | 是 |  |
| `confirm_redirect` | `object` | 否 |  |
| `expected_revision` | `string` | 否 |  |

### `settings_show`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：查看配置项和文件状态，凭据只显示状态与更新时间。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `key` | `string` | 否 |  |

### `settings_update`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：验证后原子保存指定键，unset 可删除该键。key 为 storage 时，value 是来源、媒体库路径和标记的键值对象。key 为 automation 时，value 是自动化设置和权限的键值对象，须提交 expected_revision。
- 网页确认：涉及 confirm 层的变更需要最近五分钟内的管理员密码验证。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `key` | `string` | 是 |  |
| `value` | `任意` | 否 |  |
| `unset` | `boolean` | 否 |  |
| `confirm_redirect` | `object` | 否 |  |
| `expected_revision` | `string` | 否 |  |
| `plex_endpoint` | `string` | 否 |  |

### `setup_status`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`、`chat`
- 说明：查看存储、集成、凭据就绪状态及生效策略。管理员可传入 guide=true 读取四步就绪状态 guide_ready 和首个未完成步骤 guide_step（1 至 4，全部完成时为空）。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `guide` | `boolean` | 否 |  |
| `scrape_test` | `boolean` | 否 |  |

### `skip_scrape`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：记录跳过刮削的决定，并从媒体库刷新继续执行。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `job_id` | `string` | 是 |  |
| `expected_plan_id` | `string` | 否 |  |

### `start_chat`

- 副作用：提议（`propose`）
- 受众：`operator`、`web`
- 说明：在后台开始聊天轮次，立即返回会话和轮次标识，供查询进度。设置主题和提案权限与 chat 相同。重试时传入相同的 session、turn 和输入可查询原轮次。同一会话已有轮次运行或后台工作线程已满时返回 busy。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `message` | `string` | 是 |  |
| `session` | `string` | 否 |  |
| `files` | `array<object>` | 否 | 结构见下方 |
| `execution` | `string` | 否 | `{"enum": ["dry_run", "apply", "follow"]}` |
| `turn` | `string` | 否 |  |
| `topic` | `string` | 否 |  |
| `field` | `string` | 否 |  |
| `propose` | `boolean` | 否 |  |

`files` 的结构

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

`files` 的结构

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

`files` 的结构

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

### `task_list_versions`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：检查任务列表和相关记录的更新版本。

无参数。

### `test_backend`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：发送一次最小工具调用，返回固定的 code 和当前语言的 message。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `name` | `string` | 是 |  |

### `test_builtin_scrape`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：按预览摘要试写一部已整理影片的资料。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `item` | `string` | 是 |  |
| `expected_digest` | `string` | 是 |  |

### `test_service`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：使用已保存的地址和凭据验证服务连接。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `kind` | `string` | 是 |  |
| `name` | `string` | 否 |  |

### `test_tmm_scrape`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：选择一个已整理的视频，让 TMM 刮削其文件夹并核对匹配的资料文件。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `item` | `string` | 否 |  |

### `tick`

- 副作用：变更（`mutate`）
- 受众：`operator`
- 说明：执行到期任务的当前步骤。

无参数。

### `update_guide_state`

- 副作用：变更（`mutate`）
- 受众：`operator`、`web`
- 说明：保存首次使用引导进度。命令行首次以 initialize=true 启动引导时，尚无自动化配置和任务的新安装会暂缓下载同步。核对服务时须回传 serviceVersion，完成引导时须回传 serviceVersion 和 automationVersion。传入 automation 键值对象和核对过的 settings_revision 可同时保存自动化设置。使用当前策略完成时传入空对象。配置变更后须重新核对。「稍后继续」须提交页面读取的进度修订号，进度已变更时保留最新记录。初始化仅在没有记录时导入进度，返回当前记录与是否首次创建。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `values` | `object` | 是 |  |
| `initialize` | `boolean` | 否 |  |
| `expected_versions` | `object` | 否 |  |
| `expected_revision` | `integer` | 否 |  |
| `automation` | `object` | 否 |  |
| `settings_revision` | `string` | 否 |  |

### `usage_summary`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：按 UTC 日期（含两端）、模型或用途统计调用、token 和费用。另返回今日及本月汇总。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `since` | `string` | 否 |  |
| `until` | `string` | 否 |  |
| `group_by` | `string` | 否 | `{"enum": ["day", "model", "purpose"]}` |
| `price_key` | `string` | 否 |  |

### `validate_plan`

- 副作用：只读（`read`）
- 受众：`operator`、`web`、`mcp`
- 说明：核验指定整理方案的源、目标和已有媒体冲突。

| 参数 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `plan_id` | `string` | 是 |  |
| `full_scan` | `boolean` | 否 |  |
| `preview` | `boolean` | 否 |  |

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

### `web_shell_status`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：读取待处理数量、聊天可用性、引导进度所需的配置状态和配置文件状态。

无参数。

### `work_summary`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：按待确认页顺序汇总任务、提案和未解决的存储问题，按任务创建顺序返回最近三个已核实的整理结果。

无参数。

### `worker_busy`

- 副作用：只读（`read`）
- 受众：`operator`、`web`
- 说明：查看后台是否正在处理任务。

无参数。
