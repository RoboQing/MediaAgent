# 任务状态与步骤

[English](jobs.en.md) · [用户手册](../README.md)

每一次整理都是一个持久化的任务，保存在状态数据库（`state/mediaagent.sqlite3`）中。任务有一个**状态**（现在能不能往前走）和一个**步骤**（走到了哪里）。常驻服务（`mediaagent serve`，或手动运行 `mediaagent tick`）每一轮取出到期的任务，执行当前步骤，再根据结果更新状态和步骤。

## 步骤

```mermaid
flowchart LR
    download --> download_wait --> plan
    added_wait --> plan
    plan --> apply --> scrape --> refresh --> verify --> done
```

| 步骤 | 做什么 | 需要的权限 |
|---|---|---|
| `download` | 授权下载：核对下载策略、剩余空间和资源候选，把磁力链接提交给 qBittorrent | `submit_downloads` |
| `download_wait` | 未完成时至少等 30 秒，再由后续轮次检查，完成后按文件清单进入 `plan` | `submit_downloads` |
| `added_wait` | 由 `download_added` 规则创建的任务，等待该种子下载完成后进入 `plan` | — |
| `plan` | 识别文件、核验身份、生成整理计划，并去掉与库中已有内容冲突的条目 | — |
| `apply` | 按计划建链、复制或移动文件。移动需要逐次批准 | 对应的 `create_links`、`copy_files` 或 `move_files` |
| `scrape` | 用内置 TMDB 写入资料或请求 TMM，核对 NFO 与作品身份 | `scrape_metadata` |
| `refresh` | 刷新 Plex、Jellyfin 或 Emby 中对应的子库 | `refresh_plex` |
| `verify` | 核对媒体服务器收录的路径和 TMDB 编号 | — |
| `done` | 结束 | — |

选择「不刮削」，或选用 TMM 但未连接时，任务跳过刮削。内置 TMDB 可以独立写入资料。未配置媒体服务器时，任务跳过刷新和收录核验。网页任务详情和 `jobs status` 的 `body.step_notes` 会记录跳过原因，其余步骤照常执行。

已完成的下载通知、扫描和手动整理从 `plan` 开始。刚添加的下载从 `added_wait` 开始，授权下载从 `download` 开始。

首次创建 Web 管理员时，如果既没有任务也没有自动化设置，下载同步会等待确认，期间不会因轮询下载器而创建任务。完成设置引导，或打开「下载完成后自动整理」（CLI：`mediaagent config set automation.sync_downloads true`）即可解除等待。[自动化与审批](../guides/automation-and-approval.md)

## 状态

| 状态 | 含义 |
|---|---|
| `READY` | 可以执行，常驻服务下一轮会处理 |
| `RUNNING` | 正在执行当前步骤。进程中断后，任务会在下一轮重新执行该步骤 |
| `WAITING_EVENT` | 等待外部条件（下载完成、TMM 空闲）或在退避后自动重试，`error` 记录原因 |
| `NEEDS_INPUT` | 需要你提供信息：未决的文件映射、与库中已有内容冲突，或刮削重试后仍无结果 |
| `NEEDS_APPROVAL` | 计划已生成，等待你批准 |
| `DRY_RUN` | 预演完成，计划已核验，没有写入。终态 |
| `COMPLETED` | 全部步骤完成，或合集中的文件都被判定为无需整理。终态 |
| `FAILED` | 重试用尽或遇到无法自动恢复的错误。可以用 `jobs resume` 从当前步骤重试 |
| `CANCELLED` | 已取消。终态 |

```mermaid
stateDiagram-v2
    [*] --> READY: 创建任务
    READY --> RUNNING: 常驻服务取出
    WAITING_EVENT --> RUNNING: 到期
    RUNNING --> READY: 步骤完成，进入下一步
    RUNNING --> WAITING_EVENT: 等待外部条件或暂时性错误
    RUNNING --> NEEDS_INPUT: 映射未决、冲突或刮削无结果
    RUNNING --> NEEDS_APPROVAL: 计划需要批准
    RUNNING --> DRY_RUN: auto + dry_run
    RUNNING --> COMPLETED: 核验通过或无需整理
    RUNNING --> FAILED: 重试用尽或不可恢复
    NEEDS_INPUT --> NEEDS_APPROVAL: jobs resume --mappings
    NEEDS_INPUT --> READY: jobs resume
    NEEDS_APPROVAL --> READY: 批准 apply 任务，建链后进入 scrape
    NEEDS_APPROVAL --> DRY_RUN: 批准 dry_run 任务
    NEEDS_APPROVAL --> NEEDS_INPUT: 批准时发现冲突
    FAILED --> READY: jobs resume
    WAITING_EVENT --> READY: jobs resume
    READY --> CANCELLED: jobs cancel
    WAITING_EVENT --> CANCELLED: jobs cancel
    NEEDS_INPUT --> CANCELLED: jobs cancel
    NEEDS_APPROVAL --> CANCELLED: jobs cancel
    FAILED --> CANCELLED: jobs cancel
    DRY_RUN --> [*]
    COMPLETED --> [*]
    CANCELLED --> [*]
```

生成方案后，尚未核实的视频会留在源目录。允许部分整理时，方案用 `notes.needs_review` 列出未决文件，已核实的部分可以继续。自动查重时，同一视频和它的字幕一起跳过。手动选中的目标发生冲突时，会停下来让你核对。

| 处理结果 | 任务接下来在哪里 |
|---|---|
| 全部跳过 | `COMPLETED`，可以重新打开一个跳过的视频 |
| 需要补充识别、复核有分歧或存在未解决的冲突 | `NEEDS_INPUT`，等待修正 |
| 只看效果，已完成演练 | `DRY_RUN`，结束并释放源文件 |
| 人工审阅，或已手动保存过修正 | `NEEDS_APPROVAL`，等待你确认整理 |
| 自动整理，允许自动执行且检查通过 | `READY`，下一轮执行 `apply` |

预览时可以一起修改多个视频和字幕。提交时重新核对任务、源文件、权限和目标。网页上的「确认并整理」对应[命令行整批预览和提交](../guides/automation-and-approval.md#命令行与高级设置)。

自动执行的 `apply` 新建链接，也会按配置补写缺少的作品种子 NFO。遇到需要覆盖、替换或删除的操作，任务回到 `NEEDS_APPROVAL`；遇到冲突，任务回到 `plan` 步骤的 `NEEDS_INPUT`。

设置变化导致待批准整理方案过期时，无法再批准旧方案。在网页任务详情点「按当前设置重新生成整理方案」，或用 `mediaagent jobs replan JOB_ID`，再核对新计划。部分执行、正在撤回或被其他任务占用的计划，要先处理原任务。

批准预演任务只会记录 `DRY_RUN`。直接执行 `mediaagent apply PLAN_ID` 时，只要有一个关联任务的生效执行方式是 `dry_run`，就会拒绝建链。需要实跑时，提交执行方式为 `apply` 的任务并审阅新计划。

## 自动重试

下表中的间隔是最短等待时间。任务到期后由常驻服务取出，实际开始时间还取决于轮询间隔、当前轮次的耗时和队列长度。

| 错误 | 处理 |
|---|---|
| `verify` 步骤的可重试错误（含 `plex_pending`） | 最多尝试 8 次，然后停在 `NEEDS_INPUT`（还差一步）。点「重新核验」或运行 `mediaagent jobs resume JOB_ID` 后继续 |
| `remote_unavailable`、`remote_error`、`backend_waiting`、`download_changed`、`scrape_failed`、`configuration_changed`、`busy`、`io_error` | 进入 `WAITING_EVENT`，间隔从 2 秒起逐次翻倍；最多尝试 8 次（即重试 7 次，最长间隔约 2 分钟），仍失败则任务失败 |
| `storage_unavailable` | 同样退避（间隔最长约 4 分钟），但不限次数，存储恢复后继续 |
| `remote_quota` | 最早在 30 分钟后重试，不限次数，也不计入重试次数 |
| `plan` 步骤的 `decision_budget`、`invalid_decision` | 重试一次，仍失败则 `NEEDS_INPUT` |
| `plan` 步骤的 `invalid_mapping` | `NEEDS_INPUT` |
| `apply` 步骤的 `duplicate_media`、`target_conflict` | 回到 `plan` 步骤，`NEEDS_INPUT` |
| `hardlink_cross_mount` | 等待人工处理。按任务步骤修正挂载、续跑或撤回部分执行的计划。[无法新建硬链接](../guides/troubleshooting.md#无法新建硬链接) |
| `apply` 步骤的 `permission_denied` | `NEEDS_APPROVAL`，等待人工批准 |
| `scrape` 步骤的 `scrape_failed`（重试用尽）、`scrape_unresolved` | `NEEDS_INPUT`，修正后 `jobs resume` 会重新提交 TMM |
| 其他错误 | `FAILED` |

## 操作任务

| 命令 | 作用 |
|---|---|
| `mediaagent jobs list` | 列出任务（`--limit`、`--offset` 分页） |
| `mediaagent jobs pending` | 列出 `NEEDS_APPROVAL` 和 `NEEDS_INPUT` 两类待处理任务 |
| `mediaagent jobs status JOB_ID` | 查看任务详情、识别过程和警告 |
| `mediaagent jobs show JOB_ID` | 查看待复核文件、逐行版本和计划是否过期 |
| `mediaagent jobs resume JOB_ID --approve --plan PLAN_ID` | 批准等待批准的任务 |
| `mediaagent jobs resume JOB_ID --plan REVIEW_VERSION --mappings FILE --preview-review` | 预览整批修正，取得预览版本 |
| `mediaagent jobs resume JOB_ID --plan REVIEW_VERSION --mappings FILE --review-token TOKEN` | 保存核对过的修正。需要同时整理时，加 `--approve` |
| `mediaagent jobs resume JOB_ID` | 让 `NEEDS_INPUT`、`WAITING_EVENT` 或 `FAILED` 的任务从当前步骤重新执行 |
| `mediaagent jobs approve JOB_ID...` | 批量批准普通待审任务。移动请逐个使用上面的 `jobs resume` 命令。`NEEDS_INPUT` 项返回 `invalid_state` |
| `mediaagent jobs cancel JOB_ID` | 取消任务（已完成或已预演的任务不能取消） |

`consult` 模式下不能创建、取消或继续任务。
