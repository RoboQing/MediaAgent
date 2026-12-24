# 第一次整理（命令行）

[English](first-run-cli.en.md) · [用户手册](../README.md)

建议按“只看计划 → 预演任务 → 小范围实际执行”的顺序完成第一次整理。前两步会保存计划和任务记录，媒体库保持原样。首次启动常驻服务前，在 `[automation]` 中设置 `sync_downloads = false`，这样可以自己挑选试点文件。

准备源目录、媒体库、可写的状态目录和 TMDB 读取令牌，先检查配置：

```sh
mediaagent storage          # 所有根目录 online: true
mediaagent call setup_status
```

默认按 `LC_ALL`、`LC_MESSAGES`、`LANG` 中首个非空值选择命令行语言。在容器内运行时以容器环境为准。`mediaagent config set ui.language zh` 可将网页和命令行都切换为中文，`mediaagent config unset ui.language` 恢复自动选择。这不会更改影片资料语言。[语言设置](../reference/configuration.md#ui)

普通设置在下一次调用时生效。修改部署段后请重启使用该文件的服务。

## 让 AI 帮我设置（可选）

先用 `mediaagent models add` 添加并测试对话模型。第一条命令明确开始引导，新安装会暂缓首次下载同步。只想询问当前进度时，可以直接运行 `mediaagent chat --topic guide "目前设置到哪一步了？"`，同步状态保持不变。

```sh
mediaagent call update_guide_state --args '{"values":{"inProgress":true},"initialize":true}'
mediaagent chat --topic guide --propose "请检查当前设置，帮我完成下一步。"
```

核对输出中的路径、服务地址和改动。按提示用 `private-input --proposal` 单独输入登录信息，切勿在聊天里粘贴密码或令牌。运行输出中的 `approve_setup` 命令才会开始测试，通过后自动保存。测试失败时可以重新输入并再次批准，也可以用 `discard_setup` 放弃。

用输出中的「继续」命令恢复会话。连接下载器后，分别核对下载目录和路径映射。核对服务或跳过其余服务后，选择自动整理方式。确认当前设置后运行「使用当前设置完成引导」命令，解除首次同步等待。若设置已变动，请继续会话，重新核对后再执行新命令。

单独询问设置时可以指定页面和设置键。只有加上 `--propose` 的这一轮才允许准备一项修改。

```sh
mediaagent chat --topic automation --field automation.execution "下载完成后会直接整理吗？"
mediaagent chat --topic automation --propose "改为整理前先审批。"
```

## 1. 只看计划

列出某个源目录下的媒体文件：

```sh
mediaagent scan --source nas1
```

输出是源文件引用列表（含指纹）。挑出要整理的一组，保存为引用清单，例如宿主机上的 `state/files.json`：

```json
[
  {"root": "nas1", "path": "Film.2024.1080p/Film.2024.1080p.mkv"},
  {"root": "nas1", "path": "Film.2024.1080p/Film.2024.1080p.zh-CN.srt"}
]
```

将示例换成实际文件的引用。没有外置字幕时只保留视频项。生成计划：

```sh
mediaagent plan /config/state/files.json
```

计划列出每个文件的源路径和媒体库中的目标路径。默认布局为：

- 电影：`Movies/标题 (年份)/标题 (年份).mkv`
- 剧集：`TV/标题 (年份)/Season 01/标题 (年份) - S01E01.mkv`

要一起整理的外置字幕必须列入引用清单，并与视频位于同一源的同一目录、具有匹配的文件名前缀。库中已有该剧的目录时，新剧集放进已有目录并沿用原来的季目录命名。示例为旧配置的默认路径。可以在「设置 → 媒体库」选择默认库，或在任务详情为特定作品保存例外（见 [自动化与审批](../guides/automation-and-approval.md)）。

`plan` 只使用文件名规则和 TMDB 核验，不调用模型。规则无法确认的文件会列为未决，并给出原因。这时可以准备人工映射：

```json
[{"index": 0, "type": "movie", "tmdb_id": 123}]
```

剧集写成 `{"index": 0, "type": "tv", "tmdb_id": 456, "season": 1, "episodes": [1]}`（一个文件最多两集且必须连续），不需要整理的文件写成 `{"index": 0, "ignore": true}`。`index` 是文件在引用清单中的序号。人工映射同样会经 TMDB 核验：

```sh
mediaagent plan /config/state/files.json --mappings /config/state/mappings.json
```

随时可以查看和核对计划：

```sh
mediaagent show PLAN_ID
mediaagent validate PLAN_ID
```

`validate` 检查目标路径冲突和库中已有的同一作品。

## 2. 预演任务

使用内置目标 `organize_and_scrape`，让任务先用文件名规则和 TMDB 识别清单中的视频。这个例子无需配置模型，规则无法确认的映射可以手工补充：

```sh
mediaagent goal organize_and_scrape --files /config/state/files.json --approval manual --execution dry_run
```

记下返回的任务 ID。常驻服务每轮结束后默认等待 30 秒，任务实际何时得到处理取决于轮询间隔、当前轮次的耗时和队列长度。查看处理结果：

```sh
mediaagent jobs pending           # 等待批准或需要补充信息的任务
mediaagent jobs status JOB_ID     # 任务状态、计划 ID 和识别依据
mediaagent show PLAN_ID
```

预演任务完成规划后直接记为 `DRY_RUN`。使用 `mediaagent show PLAN_ID` 核对目标路径。

合集只核实了一部分时，计划可以继续整理已核实的视频。请同时查看 `notes.needs_review` 中留待复核的文件和 `skipped` 中因冲突跳过的条目。

任务停在 `NEEDS_INPUT` 时，`jobs status` 中的 `error` 或 `decision.question` 说明需要你确认什么。用 `mediaagent jobs show JOB_ID` 找到需要核对的文件，可以先[预览整批修改再保存](../guides/automation-and-approval.md#命令行与高级设置)。有可整理的视频且冲突检查通过后，任务按保存的执行方式继续，本例会进入 `DRY_RUN`。请先核对计划及 `body.task_policy.execution` 是否为预期的 `dry_run`。通过本地 `jobs resume --mappings` 确认的映射会被记住，相同文件以后规划时直接采用。

普通 `goal` 使用自然语言（例如 `整理这部电影`）时会跳过文件名规则，需要配置识别模型、提供人工映射或已有该文件的确认映射。没有映射也没有模型时，任务进入 `NEEDS_INPUT`。

## 3. 小范围实际执行

### 只建链接

只想得到链接时，开启 `[permissions] create_links = true`，确认媒体库可写，然后按新的配置重新生成并核对计划。若只需要链接，可将 `[library] seed_nfo` 设为 `false`。下面的 `apply` 直接执行计划，到建链为止：

```sh
mediaagent plan /config/state/files.json   # 需要人工映射时加 --mappings /config/state/mappings.json
mediaagent validate PLAN_ID
mediaagent apply PLAN_ID
```

### 完成刮削和入库

有文件要整理的实跑任务在建链后依次执行 `scrape → refresh → verify`。已经连接 TMM 或 Plex 时，先核对对应权限。服务已配置但缺少权限，任务会在创建链接后停下。两项服务都需要时，在 `config/config.toml` 中开启以下三项权限。

```toml
[permissions]
create_links = true
scrape_metadata = true
refresh_plex = true
```

挑一份还没有实际整理过的清单创建任务。记下任务 ID，等到 `NEEDS_APPROVAL` 后查看计划并批准。需要改片名或字幕时，可以用[整批预览和确认](../guides/automation-and-approval.md#命令行与高级设置)在一次提交里完成。

```sh
mediaagent goal organize_and_scrape --files /config/state/files.json --approval manual --execution apply
mediaagent jobs status JOB_ID
mediaagent show PLAN_ID
mediaagent jobs resume JOB_ID --approve --plan PLAN_ID
```

批准后立即建链。常驻服务核对 TMM 刮削出的 NFO，再刷新 Plex 并按路径和 TMDB 身份核验收录结果。未配置 TMM 时会跳过刮削，未配置 Plex 时会跳过刷新和收录核验。其余步骤成功后，任务进入 `COMPLETED`。网页任务详情和 `mediaagent jobs status JOB_ID` 会显示跳过的步骤及原因。详见[任务状态与步骤](../concepts/jobs.md)。

### 如果预演来自 qBittorrent

`mediaagent notify nas1 TORRENT_HASH` 按已完成种子的文件清单创建任务，策略取自匹配的整理规则和 `[automation]`。实例、哈希、添加时间和文件清单相同时，重复 `notify` 或 `sync` 会复用原任务。要正式整理同一批文件，先核对写入权限，再运行 `mediaagent jobs replan JOB_ID --formal`。查看新计划及其 ID，核对目标路径后批准。

## 撤回

需要撤回一次整理时，先检查预览中的文件，把摘要填入第二条命令。

```sh
mediaagent call preview_rollback --args '{"plan_id":"PLAN_ID"}'
mediaagent rollback PLAN_ID --digest DIGEST
```

回滚删除该计划创建的链接，以及 MediaAgent 写入且未被改动过的种子 NFO。源文件不受影响。

## 下一步

- 让下载完成后自动开始整理：[自动化与审批](../guides/automation-and-approval.md)
- 整理已有媒体库：[链接转换与存量迁移](../guides/link-conversion-and-migration.md)
- 遇到问题：[故障排查](../guides/troubleshooting.md)
