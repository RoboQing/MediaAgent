# 自动化与审批

在「设置 → 自动整理」里，先选**什么时候创建任务**，再选**什么时候写入媒体库**。想让每次下载完成后自动生成方案，自己看过再整理，就打开「下载完成后自动整理」，选「整理前先审批」，点「保存」。

## 什么时候开始整理

| 你想怎么开始 | 在哪里设置 |
|---|---|
| qBittorrent 下载完成后自动开始 | 接好下载器并设好下载目录，打开「下载完成后自动整理」。常驻服务也会检查**以前已完成**的下载。 |
| 自动整理自己放进文件夹的视频 | 展开「高级 → 何时检查文件」，在「每轮检查的下载目录」中选择源目录，或在「定时扫描」中选择源目录和间隔。 |
| 每次自己挑选 | 关闭「下载完成后自动整理」，清空上面两处的扫描列表并保存。如果在 qBittorrent 里另设了完成通知，也要停用它。 |

**想先试一次**，关闭下载自动整理和目录扫描，选「仅演练」。如果这次下载有单独的规则，也要确认只会演练，再点「保存」。到「下载」展开一项已完成的下载，点「创建整理任务（按当前策略）」。已经创建的任务会继续按原来的方式处理。

**自己放文件的源目录**适合接收已经复制好的视频。如果列表中找不到它，先到「设置 → 媒体库 → 下载目录」点「添加文件夹」，选好后点「保存下载目录」。默认等文件最后一次修改满 60 秒，再按所在文件夹分组创建任务。还在下载的目录建议交给 qBittorrent 判断何时完成，避免把暂停写入的文件当作成片。

首次设置时，在第 4 步「审批方式」点「保存并完成」。如果页面提示等待首次设置，可以先查看下载，完成设置后再同步。

## 什么时候写入媒体库

在同一页的「审批方式」中选一项，点「保存」。

| 选项 | 识别完成后会发生什么 |
|---|---|
| 整理前先审批（推荐） | 先列出新文件名和目标路径。等你点「批准」后，才在媒体库创建链接。 |
| 直接整理 | 识别明确、检查通过的文件会自动整理。拿不准是哪部影片时，会请你核对。需要覆盖、替换或删除已有文件时，仍要人工批准。 |
| 仅演练 | 只生成方案。在「整理 → 整理记录」看文件将放到哪里，媒体库保持原样，也不会调用 TMM 或 Plex。 |

要实际整理，请在「高级 → 允许的操作」确认已开启「在媒体库创建链接」。首次设置按推荐保存会开启这项权限。连接了 tinyMediaManager（TMM）或 Plex 时，核对「整理后操作」里的「写入海报和影片信息」和「通知 Plex 刷新」。关闭已连接服务的权限，任务可能在创建链接后停住。

如果页面提示有单独设置的规则，符合规则的下载可能采用其他审批或执行方式。想全部按上面的选择处理，点「让这些规则也按上面的选择」再保存。

## 需要我确认什么

打开「整理 → 待确认」，找到对应任务。点「查看完整任务」核对审批方式和「文件清单」。如果只看到「查看任务」或「审阅方案」，先点进去，弹窗里也有「查看完整任务」。

### 确认识别结果

「确认识别」是告诉 MediaAgent 这个文件是哪部影片、哪一集。「批准」是同意按这一版方案整理文件。**选了「直接整理」时，补齐最后一项识别后，任务就可能自动开始。**

- **识别正确**时，核对片名、年份和季集后点「确认识别」。每项都看过了，也可以点「全部确认」。
- **认错了或没认出来**时，点「修正识别」，搜索片名，选中正确的影片或剧集，核对季集、视频和字幕的目标路径，再点「保存识别结果」。
- **不想整理这个视频**时，点「跳过」，文件会留在下载目录。需要恢复时点「撤销跳过」，重新核对。下载中有正片时，样片和花絮通常会自动跳过。只有样片或花絮时，会请你核对。

### 审阅并批准整理方案

任务显示「待审批」时，点「审阅方案」，逐项核对源文件、新文件名、媒体库和目标路径。确认无误后点「批准」。批量处理时，勾选任务，点「批准所选」，核对写入媒体库的任务数，确认后逐项看结果。

如果同一集已有另一个版本，或目标位置已有不同文件，请先核对库里的文件和本次识别结果。生成方案时，MediaAgent 会跳过有冲突的文件，继续整理其余文件。所有视频都有冲突，或写入前检查发现新冲突时，需要先处理冲突。

### 什么时候要看新方案

- **演练后想正式整理时**，先确认有创建链接的权限。仍选「仅演练」时，在任务详情点「按此方案正式整理」。这次任务会单独改为先审批，核对新方案后再点「批准」。
- **改过审批方式、权限或存储位置**，原方案可能失效。想先看一遍，请先选「整理前先审批」并保存，再到任务详情点「按当前设置重新生成整理方案」。选「直接整理」时，新方案可能自动执行。
- **识别结果或方案有变化时**，重新打开任务，核对最新文件清单和去向。源视频被替换过时，之前确认的识别结果和跳过选择也要重新核对。

想更改新作品的去向，可在「设置 → 媒体库」选「添加媒体库」，为同一类型的库选「设为默认」，再点「保存媒体库」。只改一部作品，在任务详情点「放入其他媒体库」，选好后点「确认保存例外」。下次生成方案时生效，已整理的文件留在原位。剧集已有可识别的季目录时，新集仍放进原目录。

## 整理部分文件后继续处理

还没放入媒体库时，直接在原任务里修正识别。已经放入部分视频时，先完成或取消原任务。取消会保留已整理的文件。

1. 打开「下载」，展开这次下载，在剩余视频旁点「单独整理」。
2. 核对文件名、配套字幕和审批方式，点「确认创建任务」。每次处理一个视频和明确属于它的可用字幕。
3. 点「查看任务」跟进。新任务沿用原任务的审批和执行方式，原任务只演练时，新任务也只演练。

已有任务在处理这个视频时，请打开已有任务。「单独整理」只适用于关联下载的任务。

## 文件已经放好了，还需要做什么

MediaAgent 会按配置让 TMM 补齐影片资料，通知 Plex 刷新相关分区，再核对收录路径。没有配置的服务会跳过。

- **TMM 没有写入资料时**，核对 TMM 的数据源是否包含媒体库文件夹，再点「重试」。如果页面提供「跳过刮削，继续」，也可以先刷新媒体库并核验收录。
- **Plex 核验显示「还差一步」时**，核对 Plex 看到的路径，等它扫描完成后点「重新核验」。详见[故障排查](troubleshooting.md#tmm-与-plex)。
- **想撤回整理时**，到「整理 → 整理记录 → 任务」，点对应任务的「撤回整理方案」。核对将移除的链接和资料文件（NFO）后，点「确认撤回」。清单变化时请重新预览。

## 命令行与高级设置

<details>
<summary>选择下载、扫描目录和查看任务</summary>

下列命令按需选用。把 `INSTANCE`、`HASH`、`JOB_ID` 和 `PLAN_ID` 换成实际的下载器实例名、种子哈希、任务编号和方案编号。

| 目的 | 命令 |
|---|---|
| 只处理一项已完成的下载 | `mediaagent notify INSTANCE HASH` |
| 立即同步一次下载器 | `mediaagent sync` |
| 列出下载源中的文件 | `mediaagent scan --source nas1` |
| 扫描并创建任务 | `mediaagent scan --source nas1 --enqueue` |
| 查看待审批和待补充信息的任务 | `mediaagent jobs pending` |
| 查看任务状态或完整清单 | `mediaagent jobs status JOB_ID` 或 `mediaagent jobs show JOB_ID` |
| 查看方案或扫描整个媒体库查重 | `mediaagent show PLAN_ID` 或 `mediaagent validate PLAN_ID --full-scan` |

仅用命令行时，常驻服务默认轮询 qBittorrent。设置 `automation.sync_downloads = false` 可关闭轮询，仍能使用 `sync` 和 `notify`。若 Web 首次设置尚待确认，运行 `mediaagent call setup_status` 查看 `download_sync_wait`。完成引导，或运行 `mediaagent config set automation.sync_downloads true` 开启轮询。

若 qBittorrent 在运行 Compose 的宿主机上执行完成通知，可将下载完成时运行的外部程序设为 `docker compose exec -T mediaagent mediaagent notify nas1 %I`。轮询和通知可同时使用。同一实例、种子哈希、添加时间和文件清单对应同一个任务。重复同步不会把演练改成正式整理。

单独整理剩余视频时，先运行 `mediaagent download-files INSTANCE HASH`，再复制视频下方带 `--organize` 和 `--review-version` 的完整命令。下载器提供的编号可能不连续。清单有变化时，请重新查看。

</details>

<details>
<summary>确认、修正或跳过一项识别</summary>

运行 `mediaagent jobs show JOB_ID`，从 `work_rows` 找到视频，记下该行的 `index` 和任务的 `review_version`。如果候选正确，可直接确认这一项。

```sh
mediaagent jobs confirm JOB_ID --plan REVIEW_VERSION --index 0
```

需要修正时，先搜索影片，核对年份，选用有有效编号且未标记 `excluded` 的结果。

```sh
mediaagent call search_metadata --args '{"title":"沙丘","kind":"movie"}'
```

将以下示例保存为 `mapping.json`。从文件行复制 `index`、`source_revision`、`root` 和 `path`，把搜索结果的 `id` 填入 `tmdb_id`。电影可用 `edition` 指定版本。剧集使用 `"type":"tv"`，并填写季号和一集或连续两集，如 `"season":0,"episodes":[1,2]`。

```json
[{"index":0,"source":{"root":"downloads","path":"Dune.mkv"},"source_revision":"SOURCE_REVISION","type":"movie","tmdb_id":438631}]
```

预览只接受一条映射。核对影片、字幕目标和冲突后，去掉 `--preview` 保存，再查看新方案。

```sh
mediaagent jobs resume JOB_ID --plan REVIEW_VERSION --mappings mapping.json --preview
mediaagent jobs resume JOB_ID --plan REVIEW_VERSION --mappings mapping.json
mediaagent jobs show JOB_ID
```

跳过用 `[{"index":0,"ignore":true}]`，撤销跳过用 `[{"index":0,"ignore":false}]`。文件序号从 0 开始。若文件标记为 `source_changed`，重新核对后把最新的 `source_revision` 也填入对应条目。识别规则见[识别与核验](../concepts/recognition.md)。

</details>

<details>
<summary>重新生成、批准、重试与撤回</summary>

| 目的 | 命令 |
|---|---|
| 用当前设置重新生成 | `mediaagent jobs replan JOB_ID` |
| 把演练转成待审批的正式方案 | `mediaagent jobs replan JOB_ID --formal` |
| 批准已核对的方案 | `mediaagent jobs approve JOB_ID --plan PLAN_ID` 或 `mediaagent jobs resume JOB_ID --approve --plan PLAN_ID` |
| 按任务顺序批量批准 | `mediaagent jobs approve JOB_ID1 JOB_ID2 --plan PLAN_ID1 --plan PLAN_ID2` |
| 修复问题后重试或重新核验 | `mediaagent jobs resume JOB_ID` |
| 取消任务 | `mediaagent jobs cancel JOB_ID` |

批准时使用最新方案的 `plan` 值。批量批准会逐项返回结果。已完成或已演练的任务不能取消。仅需执行独立的建链方案时，可运行 `mediaagent apply PLAN_ID`。若关联任务仍为演练，不能直接执行该方案。

撤回前先预览，核对后将返回的 `digest` 填到第二条命令中。

```sh
mediaagent call preview_rollback --args '{"plan_id":"PLAN_ID"}'
mediaagent rollback PLAN_ID --digest DIGEST
```

</details>

<details>
<summary>运行模式、整理规则和权限</summary>

下面的示例关闭下载轮询，手动选择的下载先审批再建链。匹配指定分类和标签的下载只演练。另一个下载源 `archive` 每小时扫描一次。

```toml
[automation]
mode = "plan"
approval = "manual"
execution = "apply"
sync_downloads = false

[[automation.triggers]]
event = "download_completed"
instance = "nas1"
category = "anime"
tags = ["preview"]
execution = "dry_run"

[[automation.schedules]]
source = "archive"
every_seconds = 3600

[permissions]
create_links = true
```

每个选项优先使用创建任务时指定的值，其次取第一条匹配的整理规则，再取 `[automation]` 默认值。已排队的任务会保留创建时的选择。未配置时，`execution` 默认 `dry_run`。设为 `apply` 才会实际执行。`approval` 可设为 `manual` 或 `auto`。

| `mode` | 行为 |
|---|---|
| `consult` | 只查询，不能创建、继续或取消整理任务。 |
| `plan`（默认） | 默认人工审批。即使设为 `auto`，写入媒体库前仍需批准。 |
| `managed` | 默认自动审批。`auto` 配合 `apply` 可直接整理。 |
| `autonomous` | 在 `managed` 基础上，如果 [AI 目标](ai-backends-and-harness.md)使用 `auto` 和 `apply`，还可自动批准它提出的授权下载。 |

`[[automation.triggers]]` 最多 64 条。可以按 `instance`、`category`、`tags` 筛选下载，标签须全部匹配。用 `source` 筛选扫描来源。未写的条件不参与匹配。

| `event` | 何时生效 |
|---|---|
| `download_completed` | 完成通知、同步或从下载详情创建任务。下载器设置了分类时，同步只看该分类。 |
| `download_added` | 配有匹配规则时，同步发现新种子就创建等待任务。首次只记录起点，之后等下载完成再规划，超过 168 小时未完成则失败。 |
| `file_changed` | 扫描 `scan_sources` 里的目录或手动扫描并创建任务。`scan_min_age` 默认 60 秒。 |
| `scheduled` | 按 `[[automation.schedules]]` 定时扫描。每个源限一条，间隔至少 60 秒。 |
| `manual` | 普通目标、对话或 MCP 提交的任务。 |
| `goal` | 交给 AI 助手执行的目标，如 `mediaagent goal "整理影片" --harness`。 |

`[permissions]` 中的权限默认关闭。`create_links` 允许建链与撤回，`copy_subtitles` 允许复制补充字幕，`scrape_metadata` 和 `refresh_plex` 分别允许调用 TMM 和刷新 Plex。`migrate_links` 用于[转换已有链接](link-conversion-and-migration.md)，`submit_downloads` 用于添加[授权下载](authorized-downloads.md)。

在 `managed` 和 `autonomous` 下，如果普通目标或 AI 目标单独指定了直接整理，且不同于匹配规则和默认设置，需要 `auto_execute_tasks` 权限。完整选项见[配置参考](../reference/configuration.md)。

</details>

<details>
<summary>TMM 资料文件和路径</summary>

`library.seed_nfo` 未设置时，配置了 TMM 就会在建链时补写片名、年份和已核实的 TMDB 编号。电影目录同时缺少 `movie.nfo` 和视频同名 NFO 时才创建 `movie.nfo`。剧集根目录缺少 `tvshow.nfo` 时才创建它。撤回只移除本方案补写且内容未变的 NFO。

TMM 通过 HTTP 更新资料时，默认扫描所有数据源。要只更新本次整理的目录，请先[验证 TMM 数据源路径](paths-and-mounts.md#验证-tmm-刮削路径)。资料仍缺失时，MediaAgent 最多再提交两次。若只配置 `tmm.executable`，则通过命令行更新数据源并刮削新条目。

`library.language` 控制命名和 TMDB 查询语言，可用 `mediaagent call setup_status` 查看 `metadata_language`，在 TMM 里选择对应的刮削语言。

</details>
