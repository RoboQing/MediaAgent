# 选择整理方式和资料来源

[English](placement.en.md) · [用户手册](../README.md)

## 原文件要留在哪里

如果下载器还在做种，就让原文件留在源目录。打开「设置 → 媒体库」，先看源目录能用哪些整理方式，再在自动化设置中开启对应的操作权限。

| 想达到的效果 | 选择 | 整理后注意什么 |
|---|---|---|
| 保留做种，媒体库也能独立播放 | 硬链接 | 两边必须在同一文件系统、同一可写挂载中。删除源文件后库里仍能播放，修改视频内容则两边都会变 |
| 保留原件，尽量不占额外空间 | 软链接 | 媒体服务器也要能读到源文件。移动或删除源文件后会失效 |
| 分别存放两份，或从一块盘整理到另一块盘 | 复制 | 需要足够的剩余空间。副本写好后会核对内容 |
| 只在媒体库留一份 | 移动 | 只用于自己管理的本地文件。会移走原件，每个任务都要单独批准 |

下载器管理的目录和已有其他硬链接的源文件不能移动。不能创建硬链接时，MediaAgent 会说明原因，接下来用什么方式由你选择。

**先试一部电影。** 在「只看效果」中核对视频和字幕的去向。确定要整理后，改用「人工审阅」启动新任务。仔细检查源路径和目标路径，批准后就会执行。即使选了自动执行，移动任务也需要单独审阅。

## 文件已经在媒体库里

在「媒体库 → 原地改名」填写库内路径和新文件名。例如把 `Movies/示例/01.mkv` 改为 `示例 (2024).mkv`。只改同一文件夹内的名字，保留扩展名。无需把媒体库再设为源目录。

- 想同步改字幕名，请另加一行。手工资料文件和海报也要逐个列出。没有列出的文件会留在原处。
- 核对预览中的每一行。可以把两个名字互换。文件被替换或新名字被占用时，请重新预览。
- 从整理记录中的审计条目可以再次找到撤回入口。原地改名不会自动识别作品或补写资料。

## 想要海报和影片简介

在「设置 → 媒体服务器和刮削」选择写入方式。

- **内置 TMDB** 会通过已配置的 TMDB 连接获取资料和海报，无需安装 tinyMediaManager。开启写入资料权限后，选一部已经整理好的影片，点击「预览资料和海报」。确认试写会真的写入列出的文件。
- **tinyMediaManager（TMM）** 沿用已连接的 TMM。未连接时跳过。已有配置继续使用此选项。
- **不刮削** 只整理文件，可以让播放器自行获取资料。

电影会得到影片资料，剧集会得到全剧和分集资料。同一部剧共用海报。已有手工资料和海报会保留。遇到作品不符、资料缺失或图片下载失败时，先核对 TMDB、网络和文件。也可以跳过这一步，继续刷新媒体服务器。

## 撤回时会发生什么

在整理记录里打开任务，先看撤回清单。撤回复制只删除可证明属于本次整理、内容未变的副本。撤回移动会恢复到源路径。手工资料、海报和补写的完整资料可能保留在媒体库。

遇到存储离线、原位置被占用、文件发生变化或无法确认归属，先保留现有文件。接回原来的磁盘，核对两边文件后再继续原方案或重新预览撤回。不要在恢复过程中手动删除临时文件。

## 命令行

下面的 `nas` 是已配置的源目录名。查看该文件的可用方式和写入权限，可以运行

```sh
mediaagent placement-options --root nas --path Example.mkv
mediaagent config set library.link_mode copy
mediaagent config set permissions.copy_files true
mediaagent config set library.metadata builtin
mediaagent config set permissions.scrape_metadata true
```

按[命令行入门](../getting-started/first-run-cli.md)整理影片后，先预览一次。用返回的 `item` 和 `digest` 替换下面的示例值，再试写这一部。原地改名时，先开启 `permissions.organize_in_place`，再用同一份清单和这次预览的摘要执行。

```sh
mediaagent metadata
mediaagent metadata --item 'Movies/Example/Example.mkv' --digest DIGEST
mediaagent rename --file 'Movies/Example/01.mkv' 'Example.mkv'
mediaagent rename --file 'Movies/Example/01.mkv' 'Example.mkv' --digest DIGEST
```

移动需开启 `permissions.move_files`。用 `mediaagent jobs show JOB_ID` 核对路径和当前方案编号，再运行 `mediaagent jobs resume JOB_ID --approve --plan PLAN_ID`。撤回时先用 `mediaagent rollback PLAN_ID` 查看清单，再带上 `--digest DIGEST`。
