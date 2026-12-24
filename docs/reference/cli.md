<!-- 本页由 scripts/gen_reference.py 生成，请修改生成脚本。 -->

# CLI 命令参考

[English](cli.en.md) · [用户手册](../README.md)

本页根据 `mediaagent` 的参数解析器生成。默认显示便于阅读的文字或带缩进的 JSON。加全局参数 `--json` 时，结果和错误各占一行，适合脚本读取。应用错误在标准错误的最后一行返回 JSON。`private-input` 成功时标准输出为空。参数解析错误以状态码 2 退出，加 `--json` 时返回 `invalid_arguments` 错误，否则显示用法。用法示例见[命令行入门](../getting-started/first-run-cli.md)和[用户手册](../README.md)。

## 全局参数

Compose 部署请在容器内运行 CLI，例如 `docker compose exec mediaagent mediaagent config check`。宿主机安装的 CLI 会从不同目录解析相对路径，可能打开另一份状态库或媒体库，因此不支持用它直接操作部署中的 `config/config.toml`。

全局参数写在子命令之前，例如 `mediaagent --config /config/settings/config.toml jobs list`。`--json` 和 `--confirm-plan-impact TOKEN` 也可以写在命令末尾。

命令行默认依次取 `LC_ALL`、`LC_MESSAGES`、`LANG` 中首个非空值。用 `mediaagent config set ui.language en` 指定英文，或用 `mediaagent config unset ui.language` 恢复自动选择。[语言设置](configuration.md#ui)

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--confirm-plan-impact` | 选项 | 否 |  |  |
| `--config` | 选项 | 否 |  | 环境变量 `MEDIAAGENT_CONFIG`，未设置时为 `config.toml` |
| `--json` | 开关，输出 JSON | 否 |  |  |

## 确认保存对待批准计划的影响

如果保存会使待批准的整理计划失效，交互终端会显示受影响的计划数。输入 `y` 继续保存，直接按回车取消。没有受影响的计划时直接保存。

使用 `--json`，或标准输入、标准错误中任一项未连接终端时，命令不会询问是否继续保存。需要确认时，命令以状态码 1 退出，在标准错误中返回 `error.code` 为 `plan_impact` 的 JSON。核对 `error.count` 后，在原命令中加入 `--confirm-plan-impact TOKEN`，将 `TOKEN` 换成 `error.token` 的值。配置、保存内容或受影响的计划有变化时，请重新核对。

保存后，用 `jobs pending` 查看待批准任务，用 `jobs show` 核对详情，再用 `jobs replan` 重新生成计划。

## 命令

### `mediaagent apply`

执行已审阅的整理或链接转换方案。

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

发送消息或继续会话。用 --topic guide 询问首次设置进度，或用设置页标识提问。开始引导需单独运行输出中的 update_guide_state 命令。--field 聚焦当前页的设置，--propose 允许本轮生成一项待审提案。设置会话不能附文件。请勿在消息中粘贴凭据。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `message` | 位置参数 | 是 |  |  |
| `--session` | 选项 | 否 |  |  |
| `--turn` | 选项 | 否 |  |  |
| `--topic` | 选项 | 否 | `guide`、`storage`、`automation`、`downloader`、`media`、`models`、`account`、`system`、`overview` |  |
| `--field` | 选项 | 否 |  |  |
| `--propose` | 开关 | 否 |  |  |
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

子命令：`check`、`corrections`、`history`、`ignore`、`revert`、`set`、`show`、`unset`。

#### `mediaagent config check`

校验文件，显示错误位置。配置无效时返回非零退出码。

无参数。

#### `mediaagent config corrections`

列出记住的修正。用 `--at N --season S` 修改目标季，或用 `--remove N` 删除，均需加上列表中的 `--revision`。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--remove` | 选项 | 否 | 整数 |  |
| `--at` | 选项 | 否 | 整数 |  |
| `--season` | 选项 | 否 | 整数 |  |
| `--revision` | 选项 | 否 |  |  |

#### `mediaagent config history`

按时间倒序查看设置项、变更前后的值和记录编号。凭据只显示当时的设置状态。--limit 指定条数，--offset 跳过已读条目。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--limit` | 选项 | 否 | 整数 | `100` |
| `--offset` | 选项 | 否 | 整数 | `0` |

#### `mediaagent config ignore`

查看忽略规则。用 `--set suffix --value 花絮` 新增文件名结尾规则，加 `--at N` 替换第 N 条。用 `--remove N` 删除，`--reset` 恢复默认。加 `--preview downloads` 只试用，不保存。保存时加 `--revision REVISION` 可核对试用时的设置版本。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--set` | 选项 | 否 | `sample`、`trailer`、`extras`、`folder`、`suffix` |  |
| `--remove` | 选项 | 否 | 整数 |  |
| `--reset` | 开关 | 否 |  |  |
| `--at` | 选项 | 否 | 整数 |  |
| `--value` | 选项 | 否 |  |  |
| `--source` | 选项 | 否 |  |  |
| `--preview` | 选项 | 否 |  |  |
| `--file` | 选项，可重复 | 否 |  |  |
| `--limit` | 选项 | 否 | 整数 |  |
| `--offset` | 选项 | 否 | 整数 |  |
| `--revision` | 选项 | 否 |  |  |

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

用于 downloader 实例、HTTP 模式的 TMM、媒体服务器 server、TMDB 或资源源。模型凭据使用 model 和后端名称。其他单实例名称为 default。终端隐藏输入，管道按字段顺序每行读取一个值。重复 --field 可只更换指定字段。验证通过后切换引用，历史可撤回。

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

先用 `mediaagent call list_downloads --args '{"instance":"nas"}'` 查找下载，再用 `mediaagent download-files INSTANCE HASH` 分页核对文件和关联任务（最新在前）。每页都显示整次下载中已整理、剩余和需核对的视频数。需核对的视频已计入剩余数。核对剩余视频、配套字幕和原任务的审批方式后，按清单给出的命令同时传入 `--organize INDEX` 和 `--review-version VERSION`，创建单独的整理任务或查看已有任务。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `instance` | 位置参数 | 是 |  |  |
| `torrent_hash` | 位置参数 | 是 |  |  |
| `--limit` | 选项 | 否 | 整数 | `50` |
| `--offset` | 选项 | 否 | 整数 | `0` |
| `--organize` | 选项 | 否 | 整数 |  |
| `--review-version` | 选项 | 否 |  |  |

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

### `mediaagent health`

重新检查下载目录、路径映射和媒体库，列出未解决的问题、检查时间和修复步骤。使用 --json 查看结构化结果。

无参数。

### `mediaagent jobs`

查看和处理整理任务。操作后显示任务状态、文件去向和下一步，批量批准逐项显示结果或错误。加 `--json` 获取原始结果。

子命令：`approve`、`cancel`、`confirm`、`list`、`pending`、`remember`、`replan`、`resume`、`show`、`skip-scrape`、`status`。

#### `mediaagent jobs approve`

逐个批准 `NEEDS_APPROVAL` 任务。移动原件请改用 `jobs resume JOB_ID --approve --plan PLAN_ID`。`NEEDS_INPUT` 项返回 `invalid_state`。按任务顺序为每项传入一个 --plan 整理方案 ID 可绑定所审整理方案。整理方案已更新时，该项返回 plan_changed 和当前整理方案 ID。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--plan` | 选项，可重复 | 否 |  |  |
| `job_ids` | 位置参数，一个或多个 | 是 |  |  |

#### `mediaagent jobs cancel`

取消指定任务。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |

#### `mediaagent jobs confirm`

直接确认识别结果：把审阅页中尚未确认、已有建议身份的文件按原样提交，与用 `jobs resume --mappings` 重新提交不变的映射相同。--plan 传入 `jobs show` 返回的 review_version，--index 可只确认指定文件（可重复）。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |
| `--plan` | 选项 | 否 |  |  |
| `--index` | 选项，可重复 | 否 | 整数 |  |

#### `mediaagent jobs list`

分页列出任务，--status 可筛选状态。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--limit` | 选项 | 否 | 整数 | `100` |
| `--offset` | 选项 | 否 | 整数 | `0` |
| `--status` | 选项 | 否 | `READY`、`RUNNING`、`WAITING_EVENT`、`NEEDS_INPUT`、`NEEDS_APPROVAL`、`DRY_RUN`、`COMPLETED`、`FAILED`、`CANCELLED` |  |

#### `mediaagent jobs pending`

列出 `NEEDS_APPROVAL` 和 `NEEDS_INPUT` 任务。前者核对后用 `jobs resume JOB_ID --approve --plan PLAN_ID` 批准，后者按步骤用 `jobs resume --mappings` 补充映射或修正刮削问题后用 `jobs resume` 重试。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--limit` | 选项 | 否 | 整数 | `100` |
| `--offset` | 选项 | 否 | 整数 | `0` |

#### `mediaagent jobs remember`

用 `--plan` 和 `--mappings` 预览一个视频的修正适用范围。核对后加上返回的 `--token` 为新方案保存修正。当前任务不变。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |
| `--plan` | 选项 | 是 |  |  |
| `--mappings` | 选项 | 是 |  |  |
| `--token` | 选项 | 否 |  |  |

#### `mediaagent jobs replan`

按当前设置为同一任务重新生成方案。只看效果时生成预览。人工审阅或已手动保存过修正的任务等待确认，其余符合条件的任务可自动执行。对演练任务加 --formal 可为本任务生成待批准的正式方案。全部跳过的任务可用 --restore-index 和 --plan（审阅版本）恢复单个文件。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |
| `--restore-index` | 选项 | 否 | 整数 |  |
| `--formal` | 开关 | 否 |  |  |
| `--plan` | 选项 | 否 |  |  |

#### `mediaagent jobs resume`

继续任务或提交人工映射。用 --plan 指定 `jobs show` 的 review_version，--mappings 提供映射文件。加 --preview 预览单条映射，--preview-review 预览整份草稿。用相同的映射和版本，加 --review-token TOKEN 保存预览过的修改。再同时提供 --approve 即可确认并整理。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |
| `--mappings` | 选项 | 否 |  |  |
| `--plan` | 选项 | 否 |  |  |
| `--approve` | 开关 | 否 |  |  |
| `--preview` | 开关 | 否 |  |  |
| `--preview-review` | 开关 | 否 |  |  |
| `--review-token` | 选项 | 否 |  |  |

#### `mediaagent jobs show`

查看任务详情、待核对的文件清单及每行的 source_revision。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |

#### `mediaagent jobs skip-scrape`

跳过等待中或失败的刮削，继续刷新并核验 Plex。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |

#### `mediaagent jobs status`

查看指定任务的状态、步骤、整理方案 ID 和识别记录。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `job_id` | 位置参数 | 是 |  |  |

### `mediaagent library`

管理媒体库。

子命令：`add`、`categories`、`list`、`naming`、`remove`、`rename`、`set-default`、`set-folder`。

#### `mediaagent library add`

按名称、内容类型和文件夹添加媒体库。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `name` | 位置参数 | 是 |  |  |
| `kind` | 位置参数 | 是 | `movie`、`tv` |  |
| `folder` | 位置参数，可省略 | 否 |  | `` |

#### `mediaagent library categories`

查看分类预设和已登记的媒体库。指定作品可试算去向。用 --save 和 --revision 保存规则。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--kind` | 选项 | 否 | `movie`、`tv` |  |
| `--tmdb-id` | 选项 | 否 | 整数 |  |
| `--source` | 选项 | 否 |  |  |
| `--at` | 选项 | 否 | 整数 |  |
| `--remove` | 选项 | 否 | 整数 |  |
| `--library` | 选项 | 否 |  |  |
| `--preset` | 选项 | 否 |  |  |
| `--genres` | 选项 | 否 | 整数 |  |
| `--countries` | 选项 | 否 |  |  |
| `--languages` | 选项 | 否 |  |  |
| `--save` | 开关 | 否 |  |  |
| `--revision` | 选项 | 否 |  |  |

#### `mediaagent library list`

列出媒体库、默认媒体库和例外。

无参数。

#### `mediaagent library naming`

试用电影或剧集的文件名模板，可用任务文件核对去向。用 --reset 恢复默认，保存需加 --save 和 --revision。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `kind` | 位置参数 | 是 | `movie`、`tv` |  |
| `--template` | 选项 | 否 |  |  |
| `--reset` | 开关 | 否 |  |  |
| `--job` | 选项 | 否 |  |  |
| `--index` | 选项 | 否 | 整数 |  |
| `--save` | 开关 | 否 |  |  |
| `--revision` | 选项 | 否 |  |  |

#### `mediaagent library remove`

移除未被引用的媒体库，保留已有文件。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `name` | 位置参数 | 是 |  |  |

#### `mediaagent library rename`

重命名媒体库，并更新对它的引用。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `name` | 位置参数 | 是 |  |  |
| `value` | 位置参数 | 是 |  |  |

#### `mediaagent library set-default`

设为该内容类型的默认媒体库。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `name` | 位置参数 | 是 |  |  |

#### `mediaagent library set-folder`

更改未来整理使用的文件夹。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `name` | 位置参数 | 是 |  |  |
| `value` | 位置参数 | 是 |  |  |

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

### `mediaagent metadata`

预览已整理视频的 NFO 和海报。加 --item 媒体库相对路径和 --digest 预览摘要，仅试写这一部。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--item` | 选项 | 否 |  |  |
| `--digest` | 选项 | 否 |  |  |

### `mediaagent migrate`

为媒体库中已有的链接生成转换方案。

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

### `mediaagent overview`

查看待处理的任务、提案、存储问题和最近三个已核实的整理结果。

无参数。

### `mediaagent path-sample`

在文件使用方的环境中读取视频样本，生成路径、大小和内容摘要收据。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `path` | 位置参数 | 是 |  |  |

### `mediaagent placement-options`

检查源目录与媒体库可用的整理方式。--root 填源目录名，--path 可填其中一个文件的相对路径。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--root` | 选项 | 否 |  |  |
| `--path` | 选项 | 否 |  |  |

### `mediaagent plan`

根据源文件清单、文件名规则和可选的人工映射生成整理方案。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `files` | 位置参数 | 是 |  |  |
| `--mappings` | 选项 | 否 |  |  |

### `mediaagent plugins`

查看、试用和管理插件。

子命令：`disable`、`enable`、`install`、`list`、`preview`、`remove`、`update`。

#### `mediaagent plugins disable`

按标识停用插件，保留已安装的内容。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plugin_id` | 位置参数 | 是 |  |  |
| `--revision` | 选项 | 是 |  |  |

#### `mediaagent plugins enable`

按标识启用插件。启用新的资源目录会替换当前目录。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plugin_id` | 位置参数 | 是 |  |  |
| `--revision` | 选项 | 是 |  |  |

#### `mediaagent plugins install`

使用预览的摘要和设置版本安装插件。安装后需单独启用。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `manifest` | 位置参数 | 是 |  |  |
| `--digest` | 选项 | 是 |  |  |
| `--revision` | 选项 | 是 |  |  |

#### `mediaagent plugins list`

列出插件、启用状态及当前设置版本。

无参数。

#### `mediaagent plugins preview`

在本地检查 JSON 插件。返回操作、内容摘要 digest 和设置版本 revision。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `manifest` | 位置参数 | 是 |  |  |

#### `mediaagent plugins remove`

移除自定义插件，保留已有任务。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plugin_id` | 位置参数 | 是 |  |  |
| `--revision` | 选项 | 是 |  |  |

#### `mediaagent plugins update`

核对文件并更新插件，更新后需重新启用。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `manifest` | 位置参数 | 是 |  |  |
| `--digest` | 选项 | 是 |  |  |
| `--revision` | 选项 | 是 |  |  |

### `mediaagent preview-subtitles`

核对字幕整理方案的目标状态并返回确认摘要。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |

### `mediaagent private-input`

用 `mediaagent private-input --proposal PROPOSAL_ID password` 为待审批提案录入或更正密码。其他字段按提案提示填写。终端必须支持隐藏输入。录入后仍需批准并测试，测试通过后才启用。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--proposal` | 选项 | 否 |  |  |
| `FIELD_OR_REFERENCE` | 位置参数 | 是 |  |  |

### `mediaagent recognize`

根据源文件清单生成整理方案，用法与 `plan` 相同。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `files` | 位置参数 | 是 |  |  |
| `--mappings` | 选项 | 否 |  |  |

### `mediaagent refresh`

根据整理方案刷新 Plex 中对应的媒体库分区。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |

### `mediaagent rename`

在媒体库内原地改名。每个 --file 后填媒体库相对路径和新文件名。先预览，再用相同清单和 --digest 执行。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--file` | 选项，可重复 | 是 |  |  |
| `--digest` | 选项 | 否 |  |  |

### `mediaagent rollback`

撤回指定整理或链接转换方案已执行的改动。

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

检查整理方案中的作品元数据，按需提交 TMM 刮削。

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

子命令：`add`、`adopt-download-folder`、`confirm-tmm-path`、`detect`、`detect-paths`、`test-scrape`。

#### `mediaagent services add`

选择下载器（qbittorrent、transmission、deluge）或媒体服务器（plex、jellyfin、emby）。交互输入凭据，通过连接验证后保存。免登录的 Transmission 或 qBittorrent 可加 --anonymous。--settings 接受公开字段的 JSON 对象。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `kind` | 位置参数 | 是 | `qbittorrent`、`transmission`、`deluge`、`tmm`、`plex`、`jellyfin`、`emby`、`tmdb`、`resource_source` |  |
| `--anonymous` | 开关 | 否 |  |  |
| `name` | 位置参数 | 是 |  |  |
| `--url` | 选项 | 是 |  |  |
| `--settings` | 选项 | 否 |  | `{}` |

#### `mediaagent services adopt-download-folder`

添加 MediaAgent 可见的待整理文件夹。加 --instance 名称 --remote 下载位置可同时保存 qBittorrent 的路径对应关系。先用 services detect-paths qbittorrent.名称 --folders 查看两个程序看到的位置。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `path` | 位置参数 | 是 |  |  |
| `--instance` | 选项 | 否 |  |  |
| `--remote` | 选项 | 否 |  |  |

#### `mediaagent services confirm-tmm-path`

验证已保存的 TMM 路径，或通过 --movie、--tv 指定数据源。--clear 恢复扫描所有数据源。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--movie` | 选项 | 否 |  |  |
| `--tv` | 选项 | 否 |  |  |
| `--clear` | 开关 | 否 |  |  |

#### `mediaagent services detect`

检测已配置的服务，并在默认地址查找本地下载器、TMM 和媒体服务器。检测不会保存配置。

无参数。

#### `mediaagent services detect-paths`

用 server 检测媒体库目录，或用 downloader.实例名 检测路径映射。媒体服务器按已收录文件的路径和大小核对媒体库根。加 --apply 保存可信且无冲突的建议。替换可疑映射，或用更长的前缀改变已有文件的解析路径，还需 --replace-suspect。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--sections` | 开关 | 否 |  |  |
| `--select` | 选项 | 否 |  |  |
| `--revision` | 选项 | 否 |  |  |
| `--folders` | 开关 | 否 |  |  |
| `target` | 位置参数 | 是 |  |  |
| `--apply` | 开关 | 否 |  |  |
| `--accept-suggestion` | 开关 | 否 |  |  |
| `--replace-suspect` | 开关 | 否 |  |  |

#### `mediaagent services test-scrape`

测试 TMM 能否刮削已整理的视频。--item 接受媒体库相对路径。未生成资料文件（NFO）或服务不可用时以状态码 1 退出。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `--item` | 选项 | 否 |  |  |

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

显示整理方案中的文件、目标路径和核对信息。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |

### `mediaagent storage`

检查源目录与媒体库的在线状态和剩余空间。

子命令：`browse`。

#### `mediaagent storage browse`

列出可选文件夹，或预览指定文件夹中的子目录和视频。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `path` | 位置参数，可省略 | 否 |  |  |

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

核验整理方案并检查文件冲突，可选择扫描整个媒体库。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |
| `--full-scan` | 开关 | 否 |  |  |

### `mediaagent verify`

核对 Plex 是否已收录整理方案中的路径和对应作品。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `plan_id` | 位置参数 | 是 |  |  |

### `mediaagent web`

启动 WebUI 服务。

子命令：`allow-host`、`disallow-host`、`hosts`、`reset-password`。

#### `mediaagent web allow-host`

登记访问地址，域名可带端口，保存后立即生效。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `HOST[:PORT]` | 位置参数 | 是 |  |  |

#### `mediaagent web disallow-host`

移除登记的访问地址。局域网默认地址仍可访问。

| 参数 | 形式 | 必填 | 取值 | 默认值 |
| --- | --- | --- | --- | --- |
| `HOST[:PORT]` | 位置参数 | 是 |  |  |

#### `mediaagent web hosts`

列出额外登记的访问地址。可加 --json 供脚本读取。

无参数。

#### `mediaagent web reset-password`

在交互终端中重置管理员密码，所有登录会话随即失效。

无参数。
