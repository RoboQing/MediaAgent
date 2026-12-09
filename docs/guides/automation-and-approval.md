# 自动化与审批

本页说明任务从哪里来、谁来批准、批准后做什么，以及如何让下载完成后自动开始整理。

## 运行模式

`[automation] mode` 决定 MediaAgent 整体能做什么：

| 模式 | 行为 |
|---|---|
| `consult` | 不能创建、取消或继续整理任务，所有写入权限都视为关闭。常驻服务仍会清理到期的暂存附件 |
| `plan`（默认） | 可以创建任务和计划。每次写入媒体库都需要人工批准，即使任务的审批方式为 `auto` |
| `managed` | 审批方式为 `auto` 且执行方式为 `apply` 的任务，获得计划后自动执行。自动建链时也会按配置补写缺少的种子 NFO；需要覆盖、替换或删除的计划，以及存量迁移，仍需人工批准 |
| `autonomous` | 与 `managed` 相同；另外，harness 目标在 `auto` + `apply` 策略下提出的授权下载会被自动批准 |

## 审批方式与执行方式

每个任务有两个相互独立的选项：

- **审批方式** `approval`：`manual`（等待你批准）或 `auto`（计划生成后不再等待）。
- **执行方式** `execution`：`apply`（实际建链并继续刮削和入库）或 `dry_run`（只生成和核验计划，获准后仍是预演）。

| 组合 | 计划生成后 |
|---|---|
| `manual` + `apply` | 状态 `NEEDS_APPROVAL`，批准后立即建链，之后继续刮削、刷新和核验 |
| `manual` + `dry_run` | 状态 `NEEDS_APPROVAL`，批准后重新核验计划，记为 `DRY_RUN`，不写入 |
| `auto` + `dry_run` | 直接记为 `DRY_RUN`，不写入 |
| `auto` + `apply` | `managed` 或 `autonomous` 模式下自动执行；`plan` 模式下仍等待批准 |

任务的策略按以下优先级确定：

1. 创建任务时显式指定的选项（如 `mediaagent goal --approval auto --execution dry_run`）；
2. 第一条匹配的触发规则；
3. `[automation]` 中的 `approval` 和 `execution`；
4. 默认值：`managed` 和 `autonomous` 模式下审批方式为 `auto`，其他模式为 `manual`；从 v0.2.0 起，新任务的执行方式默认为 `dry_run`，只预演不建链。v0.1.0 默认 `apply`，预演时请显式设置 `execution = "dry_run"`。要在批准后实际建链，设置 `execution = "apply"`。

已排队的任务沿用保存的策略。没有 `body.task_policy` 的旧任务取生效的 `[automation].execution`，缺省时回退到 `apply`。用 `mediaagent call setup_status` 检查生效配置，批准的自动化变更已写入配置文件。新增或修改生效的 `execution` 可能使旧计划或授权下载请求报 `policy_changed`。

在 `managed` 或 `autonomous` 模式下，普通目标（`manual` 触发器）或 harness 目标（`goal` 触发器）最终使用 `auto` + `apply` 时，只要审批方式或执行方式有一项不同于该触发器的有效默认策略，就需要 `auto_execute_tasks` 权限。默认已是这组策略时无需覆盖权限。`plan` 模式允许提交这类目标，实际整理仍须人工批准。

> 预演任务不会调用 TMM 或 Plex。获准的预演仍是预演；要实际执行，需要以 `apply` 重新提交，并且执行前会重新检查权限和计划。

## 权限

`[permissions]` 中的每一项都默认关闭。`consult` 模式下全部视为关闭。

| 权限 | 允许 |
|---|---|
| `create_links` | 按整理计划在媒体库中建链，以及回滚这些链接 |
| `migrate_links` | 存量链接转换（见 [链接转换与存量迁移](link-conversion-and-migration.md)） |
| `scrape_metadata` | 调用 TMM 更新和刮削 |
| `refresh_plex` | 刷新 Plex 媒体库 |
| `copy_subtitles` | 执行字幕计划 |
| `submit_downloads` | 向 qBittorrent 提交授权下载 |
| `auto_execute_tasks` | 允许普通或 harness 目标用 `auto` + `apply` 覆盖对应触发器的有效默认策略 |

只需建链时，可开启 `create_links` 并用 `mediaagent apply PLAN_ID` 直接执行整理计划。有文件要整理的 `apply` 任务则在建链后依次刮削、刷新和核验。只开启 `create_links` 时，链接已写入，任务在 `scrape` 以 `permission_denied` 失败。要让任务达到 `COMPLETED`，还需开启 `scrape_metadata`、`refresh_plex`，配置 TMM 和 Plex，并通过 NFO 和 Plex 收录核验。缺少 Plex 时，即使刮削成功也无法完成 `refresh`。

## 任务来源（事件）

| 事件 | 来源 |
|---|---|
| `download_completed` | `mediaagent notify`，或常驻服务轮询 qBittorrent（`sync_downloads`） |
| `download_added` | 轮询发现新添加的种子（需要有对应的触发规则） |
| `file_changed` | 扫描 `scan_sources` 中的投递目录 |
| `scheduled` | 按 `[[automation.schedules]]` 定时扫描 |
| `manual` | `mediaagent goal`（不带 `--harness`）、聊天、MCP 提交的目标 |
| `goal` | 交给 AI harness 的目标（见 [AI 后端与 harness](ai-backends-and-harness.md)） |

### 下载完成

两种方式可以同时使用：

- **完成通知。** 若 qBittorrent 的“下载完成时运行外部程序”在运行 Compose 的宿主机上执行，可设置为 `docker compose exec -T mediaagent mediaagent notify nas1 %I`。
- **轮询。** `[automation] sync_downloads` 未设置时为 `true`：常驻服务每轮都会列出各 qBittorrent 实例中已完成、含视频且路径可映射的种子，并为它们创建任务；设置了 `category` 的实例只看该分类。同步可以反复运行，文件清单相同的完成事件共享同一个任务，所以轮询也起到补漏的作用。

首次启动常驻服务前建议设 `sync_downloads = false`，用 `notify` 逐个选择种子。需要时也可以手动运行一次同步：`mediaagent sync`。完成事件按实例、种子哈希、添加时间和文件清单去重。重复通知或同步会返回同一个任务 ID，已预演的任务仍为 `DRY_RUN`。对相同文件实跑时，请用非空的文件清单单独创建 `goal organize_and_scrape --files ... --execution apply` 任务，见[第一次整理](../getting-started/first-run.md)。

### 新添加的下载

为 `download_added` 配置触发规则后，轮询发现新添加的种子时会创建一个等待中的任务，同一个种子下载完成后开始规划，超过 168 小时未完成则失败。第一次轮询只建立基线，不会为已有的种子创建任务。

### 投递目录

`scan_sources` 列出需要扫描的源标识，扫描到的文件按目录分组，每组创建一个任务（事件 `file_changed`）。修改时间在 `scan_min_age` 秒（默认 60）以内的文件会等下一轮。扫描源应是稳定的投递位置；正在下载的目录请交给 qBittorrent 的完成状态处理。

也可以按固定间隔扫描某个源（每个源一条，间隔至少 60 秒）：

```toml
[[automation.schedules]]
source = "archive"
every_seconds = 3600
```

手动扫描：`mediaagent scan --source nas1` 只列出文件；加 `--enqueue` 则按同样的规则创建任务。

## 触发规则

```toml
[automation]
mode = "plan"
approval = "manual"
execution = "dry_run"
sync_downloads = false

[[automation.triggers]]
event = "download_completed"
instance = "nas1"
category = "anime"
tags = ["preview"]
approval = "auto"
execution = "dry_run"
```

规则按顺序匹配，第一条匹配的生效。可用的匹配条件有 `instance`（qBittorrent 实例）、`category`、`tags`（种子须包含列出的全部标签）和 `source`（扫描事件的源标识）。未写的条件不参与匹配。规则最多 64 条。

## 整理目的地

```toml
[[destinations]]
name = "Anime series"
source = "nas1"
type = "tv"
path = "anime/Series"

[[destinations]]
name = "Movies"
type = "movie"
path = "Movies"
```

`path` 相对于媒体库根目录，替换默认布局中的 `Movies` 或 `TV` 这一级。可以按 `type`（`movie` 或 `tv`，省略时两种都匹配）、`source` 和 `tmdb_id` 匹配，第一条匹配的生效。新剧集加入库中已有的剧集目录时，不再使用目的地规则。

## 处理待批准和待补充信息的任务

打开「工作台 → 待处理」（`#/workbench/pending`）。整理任务、配置提案、目标提案和失败任务分别列出。进入任务详情，先看执行方式，再逐文件核对识别结果、季集、目标、识别依据与冲突。需要修正时可搜索 TMDB 并提交映射，然后审阅新计划。冲突须先处理。批准绑定本次审阅的计划，其他页面改过计划时需要重新打开审阅。

勾选多个任务时，确认框会列出各任务的执行方式和按 `apply` 执行的任务数。确认后逐项查看结果。预演任务批准后显示已记录批准，状态为 `DRY_RUN`。

`jobs pending` 同时列出 `NEEDS_APPROVAL` 和 `NEEDS_INPUT`。前者可审阅计划并批准；后者先看 `jobs status JOB_ID`，规划阶段用 `jobs resume JOB_ID --mappings mappings.json` 补充映射，刮削阶段修正 TMM 后用 `jobs resume JOB_ID` 重试。

```sh
mediaagent jobs pending
mediaagent show PLAN_ID
mediaagent jobs resume JOB_ID --approve --plan PLAN_ID
mediaagent jobs approve JOB_ID1 JOB_ID2 --plan PLAN_ID1 --plan PLAN_ID2
mediaagent jobs cancel JOB_ID
```

`jobs approve` 逐个批准多个任务；不处于 `NEEDS_APPROVAL` 的任务会在结果中单独报错，不影响其他任务。已完成或已预演的任务不能取消。

批准一个 `apply` 任务后，MediaAgent 立即建链，常驻服务随后提交 TMM 更新和刮削、核对 NFO、刷新 Plex 并检查收录路径。

### 撤回前核对预览

在「工作台 → 进行中和历史 → 任务」列表中，点击对应行的「撤回整理计划」。核对清单中的链接和 NFO 后再确认。CLI 用以下两步绑定同一份预览。若清单变化，请重新预览。

```sh
mediaagent call preview_rollback --args '{"plan_id":"PLAN_ID"}'
mediaagent rollback PLAN_ID --digest DIGEST
```

## 首次实际试用

建议的设置：

```toml
[automation]
approval = "manual"
execution = "apply"
sync_downloads = false

[permissions]
create_links = true
scrape_metadata = true
refresh_plex = true
```

用 `mediaagent notify INSTANCE HASH` 选择一个尚未预演的已完成种子，审核计划后批准。初次评估时，让 NAS 源目录和媒体库保持只读挂载，确认计划无误后再开放媒体库写入。

## 执行前的再次检查

计划在执行锁内重新核验后才写入：

- 计划路径上已有指向同一源文件的链接时，视为已完成（幂等）。
- 同一源文件已在别的路径建链、计划内集数重叠，或库中已能按 TMDB 元数据或库内命名识别出同一视频时，查重会标出冲突条目。
- 已匹配的剧集里存在无法识别的本地剧集文件时，也要先复核再添加新文件。
- 同一部电影或同一集的不同压制版本视为冲突。

检查依据媒体库文件系统和本地 sidecar（如 NFO），所以旧文件能否匹配，取决于它们是否有可识别的标题、编号或元数据。规划时若剔除冲突后还有可整理的视频，冲突的版本和路径记在计划的 `skipped` 中，其余视频继续。剔除后没有视频可整理，或批准时重新核验发现冲突，则需要人工处理。旧库中有无法归属到作品的非常规目录时，可以对指定计划运行 `mediaagent validate PLAN_ID --full-scan` 扫描整个媒体库。

在 `managed` 或 `autonomous` 模式下自动执行时，任何需要覆盖、替换或删除现有文件的操作都会中止并等待人工批准。

## TMM 刮削

TMM 的 HTTP 集成按媒体类型各发送一次请求：按路径更新计划中的剧集或电影目录，并刮削新发现的条目。按路径更新需要 TMM 5.2.13 或更高版本；推荐使用 v5.3.5 或更高版本。HTTP 请求入队后，由持久任务轮询 TMM 状态，完成前暂停后续步骤。

- **种子 NFO。** 自动或手动执行整理计划时，`[library] seed_nfo` 决定是否为 TMM 写入标题、年份和已核实的 TMDB ID。省略此项时，有非空的 `[tmm]` 配置就开启，否则关闭。电影目录中既无 `movie.nfo` 又无视频同名 NFO 时才创建 `movie.nfo`。剧集根目录缺少 `tvshow.nfo` 时才创建它。建链阶段保留已有 NFO。种子 NFO 不算作刮削结果，回滚只删除本计划写入且内容未变的种子 NFO。
- **重试。** 元数据仍缺失时，MediaAgent 最多再提交两次，每次让 TMM 重新读取 NFO 并按路径刮削。仍然失败时，任务以 `NEEDS_INPUT` 停在刮削步骤，人工修正后用 `mediaagent jobs resume JOB_ID` 继续（会重新提交 TMM）。
- **语言。** 设置 `[library] language`，让目标命名、TMDB 查询和 TMM 的刮削语言一致。`setup_status` 的 `metadata_language` 给出应在 TMM 中设置的刮削语言。刮削后的标题与该语言不一致时，任务状态记录 `metadata_language` 警告。
- **路径。** TMM 看到的媒体库位置与 MediaAgent 不同时，把 `[tmm] visible_root` 设为 TMM 使用的绝对路径，例如它的 UNC 共享根路径。按路径扫描请使用 HTTP。
- **命令行方式。** 不配置 `url` 而配置 `executable` 时，MediaAgent 调用 TMM 命令行，对配置的数据源执行更新并刮削新条目。

Plex 步骤检查条目路径和 TMDB GUID。实际播放、转码和观看进度需要在试点验收中人工检查。TMM 和 Plex 的配置请依据各自文档和实际版本：[TMM 命令行](https://www.tinymediamanager.org/docs/commandline) · [Plex 媒体迁移](https://support.plex.tv/articles/201154537-move-media-content-to-a-new-location/)。

## 识别核验

文件名规则只提出候选身份，哪些候选需要模型复核由 `[recognition] verify` 控制，详见 [识别与核验](../concepts/recognition.md)。
