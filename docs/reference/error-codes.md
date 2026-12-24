# 错误码

[English](error-codes.en.md) · [用户手册](../README.md)

CLI 在执行命令时捕获应用或数据错误，会在标准错误输出 `{"error": {"code": "错误码", "message": "说明"}}` 并以状态码 1 退出；MCP 工具以同样的 `{"error": {...}}` 结构返回。任务失败或等待时，错误码记录在任务的 `error` 字段。各错误码在任务中如何重试，见 [任务状态与步骤](../concepts/jobs.md#自动重试)。

命令行语法错误由 argparse 处理，标准错误显示用法和原因，退出码为 2。使用全局参数 `--json` 时会返回 `invalid_arguments` 和用法提示。`attach-subtitle` 在暂存前向 stderr 输出弃用提示。捕获应用或数据错误时，请解析 stderr 最后一行的 JSON。成功执行 `private-input` 的退出码为 0，标准输出为空。

`message` 是给人看的说明，可能随版本变化；程序请依据 `code` 判断。

## 参数与数据

| 错误码 | 含义 |
|---|---|
| `invalid_arguments` | 参数缺失、类型或取值不对，例如未知的源标识、超出范围的分页参数、非交互终端中运行 `private-input`。保存下载器映射时如提示前缀重复，合并提示的行后再保存 |
| `invalid_data` | 输入的 JSON 或外部数据无法解析 |
| `invalid_path` | 路径不是要求的绝对路径或相对路径，或包含 `..` |
| `invalid_mapping` | 人工或模型给出的映射格式错误，或未通过 TMDB 核验；也用于仍有文件缺少映射。核对任务的逐文件清单，修正或补齐对应行 |
| `invalid_state` | 当前状态不允许该操作，例如继续已结束的任务、在规划步骤之外修改映射。通过 WebUI 写入正在使用的凭据引用也会返回此码（HTTP 409），请通过凭据更换提案生成新引用。首次配置期间同步被拒绝时，完成引导，或打开「下载完成后自动整理」。无法重新生成整理方案时，先处理正在执行或撤回的原任务 |
| `not_found` | 任务、整理方案、提案、能力、源目录或种子不存在。检测路径前先添加对应服务，测试刮削的 `--item` 须为已整理视频的媒体库相对路径 |

## 配置与权限

| 错误码 | 含义 |
|---|---|
| `configuration` | 配置缺失或无效，例如缺少凭据、后端未配置、路径重叠、监听非回环地址却没有 TLS。若提示未知模型预设或缺少 Plex 分区，按所报配置键修正 |
| `configuration_changed` | 设置、提案对应的服务或端点已变化。重新加载并比较配置历史，检测建议需重新检测，提案按需重新生成 |
| `confirmation_required` | 当前网页会话缺少近期的密码确认。在原会话中重新输入管理员密码，再核对并提交 |
| `plan_impact` | 保存这次设置会使待批准的方案失效。核对受影响的方案数后选择是否继续。[确认保存对待批准计划的影响](cli.md#确认保存对待批准计划的影响) |
| `plan_changed` | 整理方案、执行方式或审阅过的源文件已变化。重新打开任务，核对当前执行方式和文件。若某行标为 `source_changed`，重新确认该行并使用新的 `source_revision`。若提示其他任务占用，等原任务执行或撤回后重试 |
| `policy_changed` | 整理方案或下载请求生成后，权限、存储、自动化等配置发生了变化。在任务详情点「按当前设置重新生成整理方案」，或运行 `mediaagent jobs replan JOB_ID`，再核对目标。下载请求按实例和种子哈希去重，原任务的重试条件见[授权下载](../guides/authorized-downloads.md#提交) |
| `storage_changed` | 存储配置与整理方案生成时不同，回滚前请恢复原来的存储配置 |
| `permission_denied` | 缺少所需权限、处于 `consult` 模式，或操作需要人工批准。若整理方案本身或关联任务要求演练，直接执行建链会被拒绝。需要写库时，提交 `apply` 任务并审阅新整理方案 |
| `invalid_password` | 在 WebUI 修改密码时输入的当前密码错误（HTTP 403），会话仍有效 |
| `authentication` | 登录外部服务失败（如 qBittorrent）。Web 返回 HTTP 401 表示需要登录、登录凭据错误或首次设置码错误 |
| `rate_limited` | 同一来源登录或首次设置尝试过频，Web 返回 HTTP 429，请稍后再试 |
| `missing_dependency` | 缺少可选组件：7-Zip、ffprobe 或 MCP 依赖 |
| `database_version` | 状态库格式不兼容。保留原目录，使用原版本查看记录，或为当前版本指定新的空状态目录 |

Web HTTP 层还会返回 `host`、`origin`、`csrf`（403，对应请求头校验失败），`body_too_large`（413，非上传请求体超过 1 MiB），`method_not_allowed`（405）和 `internal_error`（500）。

## 存储与文件

| 错误码 | 含义 |
|---|---|
| `storage_unavailable` | 存储无法访问、挂载标记缺失、剩余空间不足，或文件大小尚未稳定 |
| `file_unavailable` | 下载文件不存在或不可读 |
| `size_changed` | 本地文件大小与下载器清单不符 |
| `unsafe_path` | 路径经过符号链接等重解析点，或解析到授权存储之外 |
| `hardlink_cross_mount` | 预检发现源文件与目标目录的挂载 ID 不同，或实际建链时系统返回 `EXDEV`。将共同的上级目录整体可写挂载，并确认两端位于同一文件系统（Btrfs 还须在同一子卷内），或改用软链接。见[硬链接排障](../guides/troubleshooting.md#无法新建硬链接) |
| `io_error` | 读写文件系统时出错。检查挂载和权限后重试；硬链接跨挂载见 `hardlink_cross_mount` |
| `source_changed` | 源文件或字幕输入在检查后发生了变化。核对替换后的文件，重新审阅映射或跳过决定 |
| `rollback_changed` | 撤回清单与确认摘要不一致，或 CLI 只请求了预览。重新预览并核对，使用本次的摘要确认 |
| `target_changed` | 目标文件与预期不符：链接被改动、回滚目标被改动，或其他服务看到的路径指向了不同内容。保留现有文件，核对目标身份和挂载后重新审阅 |
| `target_conflict` | 多个源对应同一目标，或目标位置已有不同的文件 |
| `duplicate_media` | 媒体库中已有同一部电影或同一集 |
| `temporary_conflict` | 上次中断留下了无法识别的恢复文件，需要人工检查 |
| `verification_failed` | 建链后的校验未通过，核对源文件与目标。测试 TMM 连接时也可能表示超时，检查服务状态后重试 |
| `invalid_media` | 不是受支持的视频，或合集中没有视频 |
| `upload_too_large` | 上传超出单文件或暂存区总字节上限，Web 返回 HTTP 413。v0.1.0 的 `attach-subtitle` 单文件超限时返回 `invalid_subtitle` |
| `empty_collection` | 没有找到任何媒体文件。若旧计划没有可重新核对的源文件，请选择视频重新提交任务 |

## 媒体探测与字幕

| 错误码 | 含义 |
|---|---|
| `probe_failed` | 无法读取媒体容器的元数据 |
| `probe_timeout` | 媒体探测超时 |
| `invalid_subtitle` | 不受支持或内容不符的字幕文件，或超出大小限制 |
| `invalid_archive` | 字幕压缩包损坏、成员过多、重名或处理超时 |

## 外部服务

| 错误码 | 含义 |
|---|---|
| `remote_unavailable` | 服务没有响应。检查容器到服务的连接，读取 Plex 分区超时可稍后重新检测 |
| `remote_error` | 服务返回错误状态、无效 JSON 或过大的响应。Plex 返回无效分区或分页数据时，核对地址和分区。获取模型列表时若提示认证失败，按提示的主机核对密钥和访问权限。资源目录返回非对象，或 `search_resources` 的响应缺少对象列表 `items`（含非对象项也算）时也返回此码 |
| `remote_quota` | 服务返回 HTTP 402，余额或额度不足 |
| `backend_unavailable` | 后端不可用，主要出现在 harness 目标的结果中 |
| `backend_waiting` | 模型后端要求再复核一轮，任务稍后自动继续 |
| `invalid_decision` | 模型或 harness 没有返回有效结果 |
| `decision_budget` | 合集超出模型上下文，或模型用完了工具、轮次或时间预算 |
| `busy` | 另一个同类操作正在进行，等该操作结束再重试 |

### 模型连接测试

`mediaagent models test` 在结果的 `code` 中报告测试结论。`ok` 表示模型已成功调用测试工具。以下结果的退出码为 1。

<!-- 本表由 scripts/gen_reference.py 生成，请修改生成脚本。 -->

| 错误码 | 含义与处理 |
|---|---|
| `auth_failed` | 认证失败。检查本地凭据引用能否读取，再核对密钥和端点的访问权限 |
| `model_not_found` | 服务报告找不到模型，或接口路径返回 HTTP 404。核对 API 基址和接口路径，再从模型列表确认完整模型 ID |
| `no_tool_call` | 模型回复了文字，未调用测试工具。重试一次，仍然如此时换支持工具调用的模型 |
| `no_tool_support` | 接口拒绝工具参数。核对接口类型，选择支持工具调用的模型或端点 |
| `unreachable` | 请求未完成或服务返回 HTTP 5xx。检查容器网络、地址、超时和远端服务状态 |
| `invalid_response` | 响应格式或工具调用不符合预期，也可能是未单独分类的 HTTP 错误。核对协议、状态码、代理和服务日志 |

<!-- 模型连接测试结果表结束 -->

## 下载

| 错误码 | 含义 |
|---|---|
| `file_unavailable` | 下载器所报的文件在本地不可读。检查下载共享挂载和容器用户的读取权限 |
| `qbittorrent_file_missing` | qBittorrent 报告的文件在对应本地目录中未找到。请检查该下载器的路径映射和容器挂载。任务的错误详情会记录可公开的下载器路径 |
| `size_changed` | 映射后的文件大小与下载器不符。确认下载已完成，核对映射并重新检查 |
| `unmapped_download` | 下载器报告的文件不在任何已配置的源目录映射之内。核对该实例的 PathSpace 视图或重新检测路径映射 |
| `download_changed` | 种子尚未完成、文件清单或位置已变化，或授权候选在提交前发生了变化 |
| `download_denied` | 资源未获授权、超出下载策略、磁力链接不符合要求，或已有种子的分类或位置与策略不一致 |
| `download_failed` | qBittorrent 没有接受下载 |
| `download_timeout` | 等待下载完成超时 |
| `invalid_download_data` | 下载器返回的数据格式异常。`sync` 可在结果的 `errors` 中按实例报告；`list_downloads` 收到非列表响应时会直接返回此错误。检测映射时请检查实例地址和 qBittorrent 的种子、文件列表是否可读 |

## 刮削与入库

| 错误码 | 含义 |
|---|---|
| `tmm_busy` | 添加、测试连接或批准 TMM 配置提案时，重试后 TMM 仍忙。等当前刮削结束，再提交表单或批准提案 |
| `tmm_pending` | TMM 正忙或提交的文件夹被其他刮削占用，任务会自动继续 |
| `scrape_failed` | TMM 不可用，或刮削后缺少匹配的 NFO。任务详情出现 `tmm_path` 时，把提交的目录与 TMM 数据源对照，修正 `tmm.visible_root` 或 PathSpace 视图 |
| `scrape_unresolved` | 多次提交后 TMM 仍未生成匹配的元数据，需要人工处理。可用 `mediaagent services test-scrape` 验证路径。部分条目失败时核对其身份和 NFO，修正后用 `mediaagent jobs resume JOB_ID` 继续 |
| `plex_pending` | Plex 尚未收录全部路径，任务会自动重试 |

## 保留

| 错误码 | 含义 |
|---|---|
| `pal_probe_failed`、`pal_revision` | 保留给内部兼容性测试，公开版本不会产生 |
