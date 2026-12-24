# 自动化与审批

[English](automation-and-approval.en.md) · [用户手册](../README.md)

想让每次下载完成后自动排好文件，自己看过再放进媒体库？在「设置 → 自动整理」打开「下载完成后自动整理」，选「人工审阅」，点「保存」。

这两个选择互不影响。前一个决定什么时候从**源目录**接手文件，后一个决定什么时候写入**媒体库目录**。你也可以亲自挑一部影片，让 MediaAgent 自动整理。

## 什么时候开始整理

| 你想怎么开始 | 在哪里设置 |
|---|---|
| qBittorrent 下载完成后自动开始 | 接好下载器并设好下载目录，打开「下载完成后自动整理」。常驻服务也会检查**以前已完成**的下载。 |
| 自动整理自己放进文件夹的视频 | 展开「高级 → 何时检查文件」，在「每轮检查的下载目录」中选择源目录，或在「定时扫描」中选择源目录和间隔。 |
| 每次自己挑选 | 关闭「下载完成后自动整理」，清空上面两处的扫描列表并保存。如果在 qBittorrent 里另设了完成通知，也要停用它。 |

**想先试一次**，关闭下载自动整理和目录扫描，展开「高级」选「只看效果」。如果这次下载有单独的规则，也要确认只会演练，再点「保存」。到「下载」展开一项已完成的下载，点「创建整理任务（按当前策略）」。已经创建的任务会继续按原来的方式处理。

**自己放文件的源目录**适合接收已经复制好的视频。如果列表中找不到它，先到「设置 → 媒体库 → 下载目录」点「添加文件夹」，选好后点「保存下载目录」。默认等文件最后一次修改满 60 秒，再按所在文件夹分组创建任务。还在下载的目录建议交给 qBittorrent 判断何时完成，避免把暂停写入的文件当作成片。

首次设置时，在第 4 步「审批方式」点「保存并完成」。如果页面提示等待首次设置，可以先查看下载，完成设置后再同步。

## 什么时候写入媒体库

日常使用，在「审批方式」里选一项，点「保存」。

| 你想怎么做 | 选择 | 接下来会发生什么 |
|---|---|---|
| 每批都看一遍 | 人工审阅 | MediaAgent 列出原文件、新文件名、字幕和目的地。等你点「确认并整理」才会写入 |
| 只处理例外 | 自动整理 | 检查通过的文件自动入库。遇到拿不准的片名、季集或冲突时，会把需要你判断的文件留下 |

**「只看效果」和「人工审阅」有什么区别？** 比如你想试试一套剧的命名。选「只看效果」，演练完成后任务就结束了，结果留在「整理记录」里，文件可以重新选择。媒体库不会改变，也不会调用 TMM 或 Plex。首次设置时可以直接选，以后在「高级」里选。

选「人工审阅」则会留下待办。这批源文件继续归这个任务处理，你可以明天再回来改。要放弃这次整理，打开原任务点「取消任务」。

要实际整理，请在「高级 → 允许的操作」开启所选方式对应的权限。链接用「在媒体库创建链接」，复制用「将视频和字幕复制到媒体库」，移动还要单独批准。使用内置 TMDB 或 TMM 写资料时，开启「写入海报和影片信息」。连接了 Plex、Jellyfin 或 Emby 时，也请核对刷新权限。

如果页面提示有单独设置的规则，符合规则的下载可能采用其他审批或执行方式。想全部按上面的选择处理，点「让这些规则也按上面的选择」再保存。

## 只把正片放进媒体库

假设源目录里有 `Dune.2021.mkv`、`Dune.trailer.mkv` 和 `Dune.trailer.zh.srt`。默认只整理正片。预告片和它的字幕都留在源目录，任务里能看到跳过的原因。下载和做种照常进行。

**这次想保留预告片？** 在待审任务的文件清单里，找到预告片那一行，点「撤销跳过」。配对字幕会一起回来。按提示核对片名和去向，再确认整理。下次下载仍用原来的规则。整批视频都命中规则时，MediaAgent 会先请你核对。

**以后想自己选哪些文件跳过？** 打开「设置 → 自动整理 → 忽略规则」。

1. 样片、预告片和花絮目录可以分别关闭。内置规则会保留带 `S00E01` 这类季集编号的视频，避免漏掉特别篇。
2. 想跳过 `采访` 文件夹里的视频，点「添加忽略规则」，按文件夹名称匹配，填入 `采访`。只想跳过 `Dune.采访.mkv` 这类文件时，改按文件名结尾匹配，填 `.采访`。可以限定只对一个源目录生效。
3. 选择要试用的源目录，点「试用规则」，先检查会跳过哪些视频。试用不会创建任务。满意后点「保存」，放弃修改点「取消」。想回到最初的三项规则，点「恢复默认」再保存。

保存后，新生成的方案会用新规则。已经审过的方案保持原样。想让旧任务也采用新规则，可以重新生成方案，核对后再整理。

## 动画想单独放一个库

假设你希望电影放在「电影」，动画电影放在「动画电影」，动画剧集继续放在「剧集」。只需设置一条电影规则。

1. 到「设置 → 媒体库」添加「动画电影」，选**电影**类型并保存。在 Plex、Emby 或 Jellyfin 里添加这个文件夹时也选电影类型。
2. 在「媒体库分类规则」点「添加分类规则」，预设选「动画」，目标选「动画电影」。同类型才会匹配，所以这条规则不会接管剧集。
3. 选一部熟悉的作品，填入它的 TMDB 编号，点「试算分类」。看目标库和命中理由，合适再点「保存分类规则」。

也有纪录片、儿童、综艺和华语预设。想把日本动画单独放一个库，可以选动画，再将国家或地区填为 `JP`。填了两种条件就要两种都满足。同一栏用逗号列出几个值时，符合一个即可。

**一部片同时是动画和儿童片怎么办？** 用「上移」「下移」把偏好的规则放前面。只有第一条匹配规则生效。既有剧集会接着放进原来的剧集目录，本次指定的媒体库和已经保存的选库例外优先于分类。没有规则命中时会使用同类型的默认库。

## 想让文件名带上画质

到「设置 → 媒体库 → 文件命名模板」。先用「内置示例」试一下，在剧集文件名后加上 ` [{quality}]`。例如 `{title} - S{season}{episodes} [{quality}]` 可以得到 `North Shore - S01E02-E03 [3840x2160].mkv`。配套字幕沿用视频的名字，保留语言标记和后缀。

选任务中已核验的视频，可在保存前看实际目录、字幕和可能的冲突。画质取自视频流，可用时显示宽和高。读取不到时显示 `unknown`。不想显示它就删掉这个字段。检查后点「保存命名模板」。

模板只管文件名。**改规则或模板不会挪动已有影片，也不会重写等你批准的方案。** 想让旧任务使用新设置，重新生成方案并核对去向。

## 需要我确认什么

首页、待确认、整理记录和下载详情都能打开同一份方案。想看整批文件，点「审阅方案」或「查看完整任务」。已经有候选时，可以点「审阅全部识别结果」。

### 确认识别结果

假设下载里有两集视频和一份中文字幕。第一集被认作第二集，字幕也跟着指向了第二集。

1. 在第一集旁点「修正识别」，选对剧名，改成第 1 季第 1 集。
2. 看「本次整理」中这两集的新去向。字幕应跟到第一集。仍有误时，在字幕旁的「配对视频」选择同一目录里的第一集。
3. 只想让这一次进「动画剧集」时，在「本次使用的媒体库」中选择对应的剧集库。想以后都按这部作品分库，才用「放入其他媒体库」保存长期例外。已经有固定剧集目录时，新集仍会跟到原目录。
4. 核对整批视频和字幕。去向都对，点一次**「确认并整理」**。还没看完，点**「保存识别结果」**，下次从「待确认」继续。仅关闭弹窗会放弃尚未保存的编辑。

单行的「仅保存识别」只记下这部影片或这一集的身份。**原来选了自动整理，手动保存后也会等你确认。** 在演练任务中保存，核对完成后只会得到演练结果。

不想整理某个视频，可以选「跳过」。这个选择只对本次任务生效，源文件留在原处。

### 让下一集跟着这次修正走

一部剧的下载文件名是 `山海.2023.S01E03.mkv`，你用的资料库却把这批剧集列在第 2 季。想让下一集也进第 2 季，可以这样做。

1. 在这集旁点「修正识别」，选对作品，把季改成 2。**只改这一次**，直接核对本次整理结果即可。
2. 如果以后也想沿用，点「记住识别规则」。看看同一批里哪些文件会匹配、原来认成什么、以后会认成什么。发现不合适，点「取消记住」。
3. 点「确认记住规则」。这时**当前任务仍在等你**，其余文件不会跟着改。回到本次整理，核对视频和字幕后点「确认并整理」，也可以只保存本次识别结果。

下次同一源目录出现 `山海.2023.S01E04.mkv`，MediaAgent 会核对第 2 季**第 4 集**。规则中的 `{episode}` 代表新文件自己的集号。如果源目录名称、文件名中的年份或原季号不同，规则就不会套用。只有片名相似也不会匹配。遇到集号不存在、特别篇编号拿不准或两条规则意见不同时，会留给你审阅。

**想改季或忘掉这条规则？** 打开「设置 → 自动整理 → 记住的识别修正」，展开作品，修改「目标季」并保存，或点「移除识别规则」。电影按不含扩展名的完整文件名匹配。想改作品，下一次修正时重新预览，核对将被替换的规则再保存。

如果你把同名源目录指向另一个位置，请先检查这些规则。已有规则仍跟着源目录名称走。换过位置后，不能从设置历史直接恢复原位置的旧规则。

### 审阅并批准整理方案

**两个人可以同时看方案。** 你整理第一集，家人整理第二集，只要两份方案仍然有效，就可以各自提交。如果两份不同的视频都要放到第一集的位置，后提交的那份会停下来，先放好的视频和字幕会保留。

- **提示方案已变化**时，先对照窗口里的草稿和当前方案。其他人可能改过字幕配对，后台可能已经放好了同一集，源文件也可能被替换。核对最新清单后再提交。关闭窗口前先记下还想保留的改动。
- **提示目标冲突**时，核对年份、季集、字幕和已有文件。可以修正或跳过冲突项。自动生成的方案可能已将重复视频和它的字幕一起跳过，请检查本次实际列出的范围。
- **批量处理**时，勾选任务，点「批准所选」，核对范围后再批准。结果按任务分别显示。
- **想撤回或转换已有链接**时，使用对应功能单独核对受影响的路径。普通整理不会覆盖已有影片，也不能绕过关闭的权限。

### 什么时候要看新方案

- 演练后想让这一批正式入库，保持「只看效果」，打开原任务点「按此方案正式整理」。核对新方案后点「确认并整理」。以后的任务仍然只看效果。
- 更改过权限、目录或整理方式，先核对「设置 → 自动整理」，再到任务详情点「按当前设置重新生成整理方案」。这一步保留「只看效果」和单次任务指定的「人工审阅」。想让演练结果入库，另点「按此方案正式整理」，核对后再批准。
- 想更改新作品的默认去向，到「设置 → 媒体库」选择同一类型的库，点「设为默认」和「保存媒体库」。已整理的文件留在原位。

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
<summary>先试用忽略规则，再保存</summary>

假设源目录名为 `downloads`，只想在这个目录中跳过文件名以 `.采访` 结尾的视频。先查看现有规则，再试用。

```sh
mediaagent config ignore
mediaagent config ignore --set suffix --value .采访 --source downloads --preview downloads
```

确认命中的文件没问题后，把试用输出里的版本号填入 `REVISION`。如果期间有人改过设置，请重新试用。

```sh
mediaagent config ignore --set suffix --value .采访 --source downloads --revision REVISION
```

`--source` 限定规则长期适用的源目录，`--preview` 只指定这次试用的目录。要查看本次跳过的文件和原因，运行 `mediaagent jobs show JOB_ID`。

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

同一份文件可以写多条修改。每行都要带上清单中对应的 `index`、`source` 和 `source_revision`。改配字幕时，在字幕行用 `video_index` 指向同目录视频的任务序号。先预览整批变化。

```sh
mediaagent jobs resume JOB_ID --plan REVIEW_VERSION --mappings mapping.json --preview-review
```

核对视频、字幕和跳过项。没有冲突并准备好整理时，用原来的文件和审阅版本，把输出中的 `review_token` 填入下列命令。

```sh
mediaagent jobs resume JOB_ID --plan REVIEW_VERSION --mappings mapping.json --review-token TOKEN --approve
```

去掉 `--approve` 可以只保存这次修正。保存后再用 `mediaagent jobs show JOB_ID` 查看最新方案。看到 `plan_changed` 时，重新查看并预览。原来的 `--preview` 仍可用于单条识别预览。

跳过时保留同一行的来源和版本，例如 `[{"index":0,"source":{"root":"downloads","path":"Dune.mkv"},"source_revision":"SOURCE_REVISION","ignore":true}]`。恢复时把 `ignore` 改为 `false`。文件序号从 0 开始。若文件标记为 `source_changed`，重新核对后把最新的 `source_revision` 也填入对应条目。识别规则见[识别与核验](../concepts/recognition.md)。

</details>

<details>
<summary>记住一条识别修正，或改季、删除</summary>

先用 `mediaagent jobs show JOB_ID` 取得任务的 `review_version` 和视频的来源、文件名、序号及 `source_revision`。按上一节的格式，把这**一个视频**的修正写入 `mapping.json`。先预览，再把输出里的 `token` 填入第二条命令。

```sh
mediaagent jobs remember JOB_ID --plan REVIEW_VERSION --mappings mapping.json
mediaagent jobs remember JOB_ID --plan REVIEW_VERSION --mappings mapping.json --token TOKEN
```

这两条命令都不会批准任务。需要同时修正本次任务时，按上一节操作。要管理已保存的规则，先列出编号和版本。下例将第 1 条改到第 2 季。

```sh
mediaagent config corrections
mediaagent config corrections --at 1 --season 2 --revision REVISION
```

要删除规则，重新查看列表并核对编号。用最新的版本执行 `mediaagent config corrections --remove 1 --revision REVISION`。保存后的输出中也有撤销命令。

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
