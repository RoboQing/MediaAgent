# 自动化与审批

仅使用 CLI 时，保存下载器后常驻服务即可按配置轮询，也可用 `mediaagent sync` 立即同步一次。如果创建首个 Web 管理员时还没有任务，也没有配置自动化选项，保存下载器后可以立即查看下载，定时轮询和手动同步都会等待确认，这期间不会从下载同步自动创建整理任务。在设置引导的「审批方式」步骤选择整理前是否审批并点「保存并完成」后，即可同步。要提前开始轮询，可在「设置 → 自动整理」打开「下载完成后自动整理」并保存，或运行 `mediaagent config set automation.sync_downloads true`。如只需手动同步，请在引导中关闭此开关，点「保存并完成」，之后可用 `mediaagent sync` 同步。等待期间可用 `mediaagent call setup_status` 查看 `download_sync_wait`。

全新部署在引导第 4 步「审批方式」按推荐点「保存并完成」，会保存「整理前先审批」并开启「在媒体库创建链接」。任务会先等你审阅，批准后实际建链。已连接 Plex 时还会预选「通知 Plex 刷新」，已连接 TMM 时会预选「写入海报和影片信息」。可以分别取消勾选。重新检查服务只会更新尚未操作、也没有明确保存过的字段。

选择「直接整理」时，识别结果确定的文件会按规则自动整理。「仅演练」只生成整理方案。展开「高级」可为特定下载单独设置规则，也可以更改扫描和权限。保存时一并应用你的选择。

v0.3.0 已完成引导的部署升级后沿用原同步设置。显式关闭轮询的部署仍由管理员手动同步。

本页说明任务从哪里来、谁来批准、批准后做什么，以及如何让下载完成后自动开始整理。

## 运行模式

`[automation] mode` 决定 MediaAgent 整体能做什么：

| 模式 | 行为 |
|---|---|
| `consult` | 不能创建、取消或继续整理任务，所有写入权限都视为关闭。常驻服务仍会清理到期的暂存附件 |
| `plan`（默认） | 可以创建任务和整理方案。每次写入媒体库都需要人工批准，即使任务的审批方式为 `auto` |
| `managed` | 审批方式为 `auto` 且执行方式为 `apply` 的任务，获得整理方案后自动执行。自动建链时也会按配置补写缺少的种子 NFO；需要覆盖、替换或删除的整理方案，以及存量迁移，仍需人工批准 |
| `autonomous` | 与 `managed` 相同；另外，harness 目标在 `auto` + `apply` 策略下提出的授权下载会被自动批准 |

## 审批方式与执行方式

每个任务有两个相互独立的选项：

- **审批方式** `approval`：`manual`（等待你批准）或 `auto`（整理方案生成后不再等待）。
- **执行方式** `execution`：`apply`（实际建链并继续刮削和入库）或 `dry_run`（只生成和核验整理方案）。

| 组合 | 整理方案生成后 |
|---|---|
| `manual` + `apply` | 状态 `NEEDS_APPROVAL`，批准后立即建链，之后继续刮削、刷新和核验 |
| `manual` + `dry_run` | 直接记为 `DRY_RUN`，不写入 |
| `auto` + `dry_run` | 直接记为 `DRY_RUN`，不写入 |
| `auto` + `apply` | `managed` 或 `autonomous` 模式下自动执行；`plan` 模式下仍等待批准 |

任务的策略按以下优先级确定：

1. 创建任务时显式指定的选项（如 `mediaagent goal --approval auto --execution dry_run`）；
2. 第一条匹配的整理规则；
3. 「高级」中的「默认审批方式」和「默认执行方式」，对应 `[automation]` 中的 `approval` 和 `execution`；
4. 默认值：`managed` 和 `autonomous` 模式下审批方式为 `auto`，其他模式为 `manual`；从 v0.2.0 起，新任务的执行方式默认为 `dry_run`，只演练不建链。v0.1.0 默认 `apply`，演练时请显式设置 `execution = "dry_run"`。要在批准后实际建链，设置 `execution = "apply"`。

已排队的任务沿用保存的策略。没有 `body.task_policy` 的旧任务取生效的 `[automation].execution`，缺省时回退到 `apply`。用 `mediaagent call setup_status` 检查生效配置，批准的自动化变更已写入配置文件。新增或修改生效的 `execution` 可能使旧整理方案或授权下载请求报 `policy_changed`。

在 `managed` 或 `autonomous` 模式下，普通目标（`manual` 触发器）或 harness 目标（`goal` 触发器）最终使用 `auto` + `apply` 时，只要审批方式或执行方式有一项不同于该触发器的有效默认策略，就需要 `auto_execute_tasks` 权限。默认已是这组策略时无需覆盖权限。`plan` 模式允许提交这类目标，实际整理仍须人工批准。

> 演练任务不会调用 TMM 或 Plex。要实际执行，在任务详情点「按此方案正式整理」，核对新的整理方案后批准。执行前会重新检查权限和整理方案。

## 权限

在「设置 → 自动整理 → 高级 → 允许的操作」中查看权限。「开启前需确认」分组包含「更改已有文件的链接方式」「添加新的下载任务」和「目标任务可单独选择直接整理」。

`[permissions]` 中的每一项都默认关闭。`consult` 模式下全部视为关闭。

| 权限 | 允许 |
|---|---|
| `create_links` | 按整理方案在媒体库中建链，以及回滚这些链接 |
| `migrate_links` | 存量链接转换（见 [链接转换与存量迁移](link-conversion-and-migration.md)） |
| `scrape_metadata` | 调用 TMM 更新和刮削 |
| `refresh_plex` | 刷新 Plex 媒体库 |
| `copy_subtitles` | 执行字幕整理方案 |
| `submit_downloads` | 向 qBittorrent 提交授权下载 |
| `auto_execute_tasks` | 允许普通或 harness 目标用 `auto` + `apply` 覆盖对应触发器的有效默认策略 |

只需建链时，可开启 `create_links` 并用 `mediaagent apply PLAN_ID` 直接执行整理方案。有文件要整理的 `apply` 任务则在建链后依次刮削、刷新和核验。任务会跳过未配置的 TMM 或 Plex。已连接 TMM 时需要勾选「写入海报和影片信息」，已连接 Plex 时需要勾选「通知 Plex 刷新」。缺少相应权限时，文件链接可能已经创建，任务会在调用该服务时报告 `permission_denied`。配置媒体库后还可勾选「复制补充字幕到媒体库」，以便执行已确认的字幕整理方案。

## 任务来源（事件）

| 事件 | 来源 |
|---|---|
| `download_completed` | `mediaagent notify`，或常驻服务轮询 qBittorrent（`sync_downloads`） |
| `download_added` | 轮询发现新添加的种子（需要有对应的整理规则） |
| `file_changed` | 扫描 `scan_sources` 中的投递目录 |
| `scheduled` | 按 `[[automation.schedules]]` 定时扫描 |
| `manual` | `mediaagent goal`（不带 `--harness`）、聊天、MCP 提交的目标 |
| `goal` | 交给 AI harness 的目标（见 [AI 后端与 harness](ai-backends-and-harness.md)） |

### 下载完成

两种方式可以同时使用：

- **完成通知。** 若 qBittorrent 的“下载完成时运行外部程序”在运行 Compose 的宿主机上执行，可设置为 `docker compose exec -T mediaagent mediaagent notify nas1 %I`。
- **轮询。** `[automation] sync_downloads` 未设置时为 `true`：常驻服务每轮都会列出各 qBittorrent 实例中已完成、含视频且路径可映射的种子，并为它们创建任务；设置了 `category` 的实例只看该分类。同步可以反复运行，文件清单相同的完成事件共享同一个任务，所以轮询也起到补漏的作用。

首次启动常驻服务前建议设 `sync_downloads = false`，用 `notify` 逐个选择种子。需要时也可以手动运行一次同步：`mediaagent sync`。完成事件按实例、种子哈希、添加时间和文件清单去重。重复通知或同步会返回同一个任务 ID，已演练的任务仍为 `DRY_RUN`。对相同文件实跑时，可用 `mediaagent jobs replan JOB_ID --formal` 重新生成待审批的整理方案，见[命令行首次整理中的 qBittorrent 实跑步骤](../getting-started/first-run-cli.md#如果预演来自-qbittorrent)。

### 新添加的下载

为 `download_added` 配置整理规则后，轮询发现新添加的种子时会创建一个等待中的任务，同一个种子下载完成后开始规划，超过 168 小时未完成则失败。第一次轮询只建立基线，不会为已有的种子创建任务。

### 投递目录

在「每轮检查的下载目录」（`scan_sources`）中选择下载源。扫描到的文件按目录分组，每组创建一个任务（事件 `file_changed`）。「扫描前等待文件稳定（秒）」（`scan_min_age`）默认为 60。文件距上次修改不足指定秒数时，会等到下一轮再检查。请选择稳定的投递目录。正在下载的目录请交给 qBittorrent 的完成状态处理。

也可以用「定时扫描」按固定间隔检查某个源（每个源一条，间隔至少 60 秒）：

```toml
[[automation.schedules]]
source = "archive"
every_seconds = 3600
```

手动扫描：`mediaagent scan --source nas1` 只列出文件；加 `--enqueue` 则按同样的规则创建任务。

## 按事件和来源设置整理规则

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

多条规则同时匹配时，按第一条处理。可用的匹配条件有 `instance`（qBittorrent 实例）、`category`、`tags`（种子须包含列出的全部标签）和 `source`（扫描事件的源标识）。未写的条件不参与匹配。规则最多 64 条。

## 选择媒体库

在「设置 → 媒体库」中选择「添加媒体库」，依次核对内容类型、名称和文件夹，再保存。为同一类型添加多个库后，使用卡片上的「设为默认」选择新作品的去向。命名预览展示所选默认库下的影片路径和季集路径。

任务详情和「改为其他影片」中可以为单部作品选择「放入其他媒体库」。确认后，新的整理方案采用这条例外。已生成的整理方案需要重新生成并核对。剧集已有可识别的目录时，新集仍加入原季目录。来源例外与作品例外按配置顺序匹配。移除例外后，新作品按默认库整理。

整理成功后，MediaAgent 按 Plex 看到的文件夹匹配分区，仅刷新此次整理涉及的分区。路径尚未核对时，可在连接服务页使用已有文件核对路径，或接受按文件夹名称推测的建议路径。

## 处理待批准和待补充信息的任务

打开「整理」（`#/workbench/pending`）。整理任务、配置提案、目标提案和失败任务分别列出。进入任务详情，先看执行方式，再逐文件核对识别结果、季集、目标、识别依据与冲突。需要修正时可搜索 TMDB 并提交映射，然后审阅新整理方案。冲突须先处理。批准绑定本次审阅的整理方案，其他页面改过整理方案时需要重新打开审阅。

权限、存储或整理策略变化后，受影响的待批准整理方案会过期，无法批准。在任务详情点「按当前设置重新生成整理方案」，或运行 `mediaagent jobs replan JOB_ID`。重新核对目标和执行方式后再批准。重生成会按当前生效的审批和执行方式规划。源视频被替换后，旧的人工映射和跳过决定需要重新核对。

勾选多个任务时，确认框会列出各任务的执行方式和按 `apply` 执行的任务数。确认后逐项查看结果。演练任务完成后直接记为 `DRY_RUN`。若整理方案关联的任一任务当前为演练，直接运行 `mediaagent apply PLAN_ID` 会被拒绝。要实际建链，请先生成正式整理方案，再审阅并批准。

`jobs pending` 同时列出 `NEEDS_APPROVAL` 和 `NEEDS_INPUT`。前者可审阅整理方案并批准；后者先看 `jobs status JOB_ID`，规划阶段用 `jobs resume JOB_ID --mappings mappings.json` 补充映射，刮削阶段修正 TMM 后用 `jobs resume JOB_ID` 重试。

```sh
mediaagent jobs pending
mediaagent show PLAN_ID
mediaagent jobs resume JOB_ID --approve --plan PLAN_ID
mediaagent jobs approve JOB_ID1 JOB_ID2 --plan PLAN_ID1 --plan PLAN_ID2
mediaagent jobs cancel JOB_ID
```

`jobs approve` 逐个批准多个任务；不处于 `NEEDS_APPROVAL` 的任务会在结果中单独报错，不影响其他任务。已完成或已演练的任务不能取消。

批准一个 `apply` 任务后，MediaAgent 立即建链，常驻服务随后提交 TMM 更新和刮削、核对 NFO、刷新 Plex 并检查收录路径。

### 整理部分文件后继续处理

还没有放置文件时，在原任务中修正识别即可。选择「整理前先审批」时，核对更新后的方案并点「批准」。

如果一次下载只整理了部分视频，先完成或取消原任务。到「下载」打开这次下载，在剩余视频旁点「单独整理」。核对文件名、配套字幕和审批方式后，点「确认创建任务」，等待识别结果。如需核对，点「修正识别」并确认目标路径后保存。如需审批，点「查看任务」审阅方案并批准。整理进度会在下载详情中自动更新。每次只处理一个视频和明确属于它的可用字幕。已有任务在处理该视频时，直接打开已有任务。

在命令行先查看清单，再复制对应视频下方的完整命令。文件序号由下载器提供，可能不连续。清单发生变化时，请重新查看并核对。

```sh
mediaagent download-files INSTANCE HASH
mediaagent download-files INSTANCE HASH --organize INDEX --review-version VERSION
mediaagent jobs show JOB_ID
```

新任务沿用原任务的审批和执行方式。需要修正识别时，用新任务的 `review_version` 运行 `mediaagent jobs resume JOB_ID --mappings mappings.json --plan REVIEW_VERSION`。核对整理方案后，用 `mediaagent jobs approve JOB_ID --plan PLAN_ID` 批准。原任务为「仅演练」时，新任务也只演练。要正式整理，运行 `mediaagent jobs replan JOB_ID --formal` 并核对新方案。

如果任务没有关联下载，已放置部分文件后，请先核对剩余视频的片名、集数和字幕归属，再用文件管理器将确认未整理的文件复制到对应的媒体库文件夹。

如果 Plex 多次核验后仍未报告分区文件夹或收录文件，任务显示「还差一步」，自动核验到此暂停。确认 Plex 扫描完成后，点「重新核验」或运行 `mediaagent jobs resume JOB_ID`。

### 撤回前核对预览

在「首页 → 进行中和历史 → 任务」列表中，点击对应行的「撤回整理方案」。核对清单中的链接和 NFO 后再确认。CLI 用以下两步绑定同一份预览。若清单变化，请重新预览。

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

用 `mediaagent notify INSTANCE HASH` 选择一个尚未演练的已完成种子，审核整理方案后批准。初次评估时，让 NAS 源目录和媒体库保持只读挂载，确认整理方案无误后再开放媒体库写入。

## 执行前的再次检查

整理方案在执行锁内重新核验后才写入：

- 整理方案路径上已有指向同一源文件的链接时，视为已完成（幂等）。
- 同一源文件已在别的路径建链、整理方案内集数重叠，或库中已能按 TMDB 元数据或库内命名识别出同一视频时，查重会标出冲突条目。
- 已匹配的剧集里存在无法识别的本地剧集文件时，也要先复核再添加新文件。
- 同一部电影或同一集的不同压制版本视为冲突。

检查依据媒体库文件系统和本地 sidecar（如 NFO），所以旧文件能否匹配，取决于它们是否有可识别的标题、编号或元数据。规划时若剔除冲突后还有可整理的视频，冲突的版本和路径记在整理方案的 `skipped` 中，其余视频继续。剔除后没有视频可整理，或批准时重新核验发现冲突，则需要人工处理。旧库中有无法归属到作品的非常规目录时，可以对指定整理方案运行 `mediaagent validate PLAN_ID --full-scan` 扫描整个媒体库。

在 `managed` 或 `autonomous` 模式下自动执行时，任何需要覆盖、替换或删除现有文件的操作都会中止并等待人工批准。

## TMM 刮削

TMM 的 HTTP 集成按媒体类型各发送一次请求：按路径更新整理方案中的剧集或电影目录，并刮削新发现的条目。按路径更新需要 TMM 5.2.13 或更高版本；推荐使用 v5.3.5 或更高版本。HTTP 请求入队后，由持久任务轮询 TMM 状态，完成前暂停后续步骤。

- **种子 NFO。** 自动或手动执行整理方案时，`[library] seed_nfo` 决定是否为 TMM 写入标题、年份和已核实的 TMDB 编号。省略此项时，有非空的 `[tmm]` 配置就开启，否则关闭。电影目录中既无 `movie.nfo` 又无视频同名 NFO 时才创建 `movie.nfo`。剧集根目录缺少 `tvshow.nfo` 时才创建它。建链阶段保留已有 NFO。种子 NFO 不算作刮削结果，回滚只删除本整理方案写入且内容未变的种子 NFO。
- **重试。** 元数据仍缺失时，MediaAgent 最多再提交两次，每次让 TMM 重新读取 NFO 并按路径刮削。仍然失败时，任务以 `NEEDS_INPUT` 停在刮削步骤，人工修正后用 `mediaagent jobs resume JOB_ID` 继续（会重新提交 TMM）。
- **语言。** 设置 `[library] language`，让目标命名、TMDB 查询和 TMM 的刮削语言一致。`setup_status` 的 `metadata_language` 给出应在 TMM 中设置的刮削语言。刮削后的标题与该语言不一致时，任务状态记录 `metadata_language` 警告。
- **路径。** TMM 看到的媒体库位置与 MediaAgent 不同时，把 `[tmm] visible_root` 设为 TMM 使用的绝对路径，例如它的 UNC 共享根路径。按路径扫描请使用 HTTP。
- **命令行方式。** 不配置 `url` 而配置 `executable` 时，MediaAgent 调用 TMM 命令行，对配置的数据源执行更新并刮削新条目。

Plex 步骤检查条目路径和 TMDB GUID。实际播放、转码和观看进度需要在试点验收中人工检查。TMM 和 Plex 的配置请依据各自文档和实际版本：[TMM 命令行](https://www.tinymediamanager.org/docs/commandline) · [Plex 媒体迁移](https://support.plex.tv/articles/201154537-move-media-content-to-a-new-location/)。

## 识别核验

文件名规则只提出候选身份，哪些候选需要模型复核由 `[recognition] verify` 控制，详见 [识别与核验](../concepts/recognition.md)。


在文件清单中点「跳过」，该视频会留在下载目录。下载中有可保留的正片时，样片和花絮默认跳过，配套字幕随所属视频处理。如果只剩样片或花絮，任务会要求人工核对。点「撤销跳过」可将视频放回待复核清单，再确认映射。CLI 的 `jobs resume --mappings` 接受 `{"index": 0, "ignore": true}` 和 `{"index": 0, "ignore": false}`，索引从 0 开始。用 `jobs show 任务号` 查看 `review_version`，通过 `--plan` 提交这个版本。若 `review_files` 中某行标为 `source_changed`，请核对替换后的文件，并将该行的 `source_revision` 复制到对应映射中。

### 预览并保存一项识别修正

先查看任务，再按片名搜索。核对年份和 TMDB 编号，跳过标有 `excluded` 或缺少有效编号的结果。

```sh
mediaagent jobs show JOB_ID
mediaagent call search_metadata --args '{"title":"沙丘","kind":"movie"}'
```

将下面的示例保存为 `mapping.json`。数组中只放一条映射。在 `jobs show` 输出的 `work_rows` 中找到要修正的视频。复制该行的 `index` 和 `source_revision`，把 `root` 和 `path` 填入 `source`。将搜索结果的 `id` 填入 `tmdb_id`。同一部电影默认保留已核对的版本名，也可用 `edition` 指定。剧集请用 `"type":"tv"`，并填写季号和一集或连续两集，例如 `"season":0,"episodes":[1,2]`。

```json
[{"index":0,"source":{"root":"downloads","path":"Dune.mkv"},"source_revision":"SOURCE_REVISION","type":"movie","tmdb_id":438631}]
```

用任务的 `review_version` 代替 `REVIEW_VERSION`。预览不会保存或建链。核对影片、字幕目标和冲突后，去掉 `--preview` 保存。若文件或版本已变化，请重新查看任务并更新映射。

```sh
mediaagent jobs resume JOB_ID --plan REVIEW_VERSION --mappings mapping.json --preview
mediaagent jobs resume JOB_ID --plan REVIEW_VERSION --mappings mapping.json
mediaagent jobs show JOB_ID
```

仅当新方案需要批准时，核对目标后用新方案的 `plan` 值批准。

```sh
mediaagent jobs approve JOB_ID --plan NEW_PLAN_ID
```
