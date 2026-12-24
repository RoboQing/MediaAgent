# 字幕

[English](subtitles.en.md) · [用户手册](../README.md)

MediaAgent 可以找出媒体库中缺少中文外置字幕的视频，从下载目录或你上传的文件中挑选字幕，生成字幕计划，经你确认后把字幕文件复制到视频旁边。

只复制独立的字幕文件。下载内容和压缩包保留在原处，媒体库中已有的同名字幕不会被覆盖。

## 在网页中补字幕

1. 打开「媒体库 → 字幕」，在缺字幕清单中选视频。CLI 对应 `mediaagent call subtitle_inventory`。
2. 上传字幕或压缩包，或点「查找源目录字幕」查看所选视频的候选。找不到时可点「手动浏览全部字幕」，再点「只看本片字幕」恢复筛选。检查输入，选压缩包成员和语言，再生成整理方案。CLI 对应下文的 `upload`、`discover_subtitles`、`inspect_subtitle_inputs` 和 `propose_subtitles`。
3. 核对计划中的目标视频、字幕路径和冲突，再确认执行。CLI 用 `mediaagent preview-subtitles PLAN_ID` 查看预览，然后将其中的摘要作为 `expected_digest` 传给 `apply_subtitle_plan`。

「媒体库 → 附件」可以上传、检查暂存文件及其引用，确认后移除指定附件。CLI 用 `mediaagent list-uploads` 取得路径和身份摘要，核对后用 `mediaagent discard-upload PATH IDENTITY` 移除。要长期保留的文件请另存原件。

## 查找缺字幕的视频

```sh
mediaagent call subtitle_inventory --args '{"directory":"TV/某剧 (2024)"}'
```

`subtitle_inventory` 对指定目录内的**所有视频**分页，省略目录时遍历整个库。每页只保留 `missing_external` 非空的记录，就能找出缺少外置字幕的视频；数组中的语言是该视频缺少的语言（默认检查 `zh-CN` 和 `zh-TW`）。可用 `languages` 更换检查语言。用 `limit`（最多 100）和 `offset` 翻页，按筛选前的记录数推进 `offset`，即使这一页没有缺字幕的视频也要继续查看后续页。

视频可能已经带有内嵌字幕轨，用 `probe_subtitle_tracks` 核对：

```sh
mediaagent call probe_subtitle_tracks --args '{"video":"TV/某剧 (2024)/Season 01/某剧 (2024) - S01E01.mkv"}'
```

这需要镜像中自带的 ffprobe。通用的中文轨道标签无法区分简繁，需要结合轨道名称判断。

## 准备字幕来源

在下载目录中查找字幕文件和压缩包。要筛选某部影片的候选，请把媒体库内已存在且可读取的视频相对路径传给 `video`。省略它可浏览指定目录中的全部字幕。

```sh
mediaagent call discover_subtitles --args '{"source":"nas1","video":"TV/某剧 (2024)/Season 01/某剧 (2024) - S01E01.mkv"}'
```

```sh
mediaagent call discover_subtitles --args '{"source":"nas1","directory":"某剧字幕"}'
```

用 `mediaagent upload FILE` 上传本地文件，或指定文件名，从标准输入上传。暂存允许空文件和任意扩展名。创建字幕计划时仍会校验输入。例如在宿主机把文件传给容器：

```sh
docker compose exec -T mediaagent mediaagent upload subtitles.7z --stdin < subtitles.7z
```

命令返回 `{"root": "uploads", "path": "..."}`。WebUI 接口 `POST /api/uploads?name=文件名` 接收原始文件内容，返回相同的引用。上传区沿用状态目录下的 `subtitle-uploads`，旧引用仍然可用。文件名只能包含单个可打印路径分量，最多 255 个 UTF-8 字节。

将引用交给聊天或 harness，或自行检查附件：

```sh
mediaagent call inspect_uploads --args '{"files":[{"root":"uploads","path":"上传返回的路径"}]}'
```

`inspect_uploads` 根据内容识别类型，列出压缩包成员，为文本和字幕提供最多 2 KiB 的不可信预览。检查不会解压到磁盘。上传引用可用于检查和字幕计划，整理视频仍需使用配置的源目录引用。

旧命令 `attach-subtitle` 已弃用，仍要求文件非空，仅接受 `.ass`、`.ssa`、`.srt`、`.vtt`、`.zip` 和 `.7z`，返回相同格式的引用。暂存失败时，stderr 先输出弃用提示，最后一行为错误 JSON。两种命令的单文件或总额度超限均返回 `upload_too_large`。

## 通过聊天匹配字幕

把上传或发现的引用保存为引用清单，交给聊天：

```sh
mediaagent chat '把这些字幕匹配到现有剧集' --files /config/state/refs.json
```

聊天可以检查多个压缩包的内容，按媒体库中真实的视频路径生成字幕计划。聊天只生成计划，不会复制文件。

## 手动生成计划

也可以直接调用能力：

1. `inspect_subtitle_inputs` 列出每个输入（压缩包中的每个成员）及其序号。
2. `propose_subtitles` 生成计划，`mappings` 中每项为 `{"input": 输入序号, "member": "压缩包内的成员名", "video": "媒体库中的视频路径", "language": "zh-CN"}`。

```sh
mediaagent call propose_subtitles --args '{"files":[{"root":"uploads","path":"..."}],"mappings":[{"input":0,"member":"S01E01.sc.ass","video":"TV/某剧 (2024)/Season 01/某剧 (2024) - S01E01.mkv","language":"zh-CN"}]}'
```

输出文件名与视频同名，加上语言和扩展名，例如 `某剧 (2024) - S01E01.zh-CN.ass` 和 `某剧 (2024) - S01E01.zh-TW.ass`。

## 确认并执行

人工确认季集、语言和片源版本无误后：

1. 在「设置 → 自动整理」开启「复制补充字幕到媒体库」，或运行 `mediaagent config set permissions.copy_subtitles true`；
2. 在开启权限之后生成计划（修改权限等配置会使之前的计划失效）；
3. 执行：

```sh
mediaagent call apply_subtitle_plan --args '{"plan_id":"PLAN_ID","expected_digest":"DIGEST"}'
```

执行前会重新读取字幕和目标视频，任一方在审阅后发生变化都会中止。目标位置已有内容不同的同名字幕时，保留原文件并报 `target_conflict`，整个计划都不写入；内容相同的字幕视为已存在。

AI harness 在目标会话中也可以提出字幕计划（`goal_propose_subtitles`），同样需要你用 `mediaagent goals approve GOAL_ID PROPOSAL_ID` 批准后才会执行。
