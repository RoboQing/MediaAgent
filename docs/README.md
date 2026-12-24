# MediaAgent 用户手册

**从源目录取文件，整理到媒体库目录。** 第一次用，先选一部已经下载好的电影试一遍。用「仅演练」能看到整理后的名字和位置，媒体库里的内容不会改变。

[安装到 NAS 或服务器](getting-started/deploy.md) → [打开网页](getting-started/webui.md#启动并创建管理员) → [跟着截图整理第一部电影](getting-started/first-run.md)

## 这两个目录怎么选

| 要找的地方 | 例子 | 在网页上怎么选 |
|---|---|---|
| 源目录，原文件在哪里 | `/volume1/downloads` | 在「设置 → 媒体库 → 下载目录」添加。用 qBittorrent 时选它保存视频的文件夹 |
| 媒体库目录，整理结果放哪里 | `/volume1/media` | 首次设置时选这个总目录，再勾选子文件夹。以后在「设置 → 媒体库」点「添加媒体库」 |

两个目录可以在同一块硬盘上，请把它们分开放，避免把整理结果再次当作源文件。[推荐的目录布局](getting-started/deploy.md#推荐的存储布局)

**子库怎么分？** 电影和剧集各需要一个默认库，暂时不用的可以空着。假设你平时看电影、美剧和动画剧集，可以按下面的例子设置。名称按你的习惯来。

| 媒体库里的子文件夹 | 在 MediaAgent 里选的类型 | 在 Plex、Emby 或 Jellyfin 里添加的文件夹和类型 |
|---|---|---|
| 电影 | 电影 | `media/电影`，电影 |
| 美剧 | 剧集 | `media/美剧`，剧集 |
| 动画剧集 | 剧集 | `media/动画剧集`，剧集 |

把「美剧」设为默认剧集库后，新剧集通常进「美剧」。动画剧集可以在任务里选「放入其他媒体库」。给库取名「动画剧集」不会自动把动画挑出来。

播放器能看到哪些文件夹，取决于它能访问哪些路径。目前 MediaAgent 可以主动通知 **Plex** 刷新并检查收录。Emby 和 Jellyfin 请用各自的媒体库扫描功能。[核对下载器和播放器看到的路径](guides/paths-and-mounts.md)

## 想自动整理到哪一步

| 你想做的事 | 在「设置 → 自动整理」中选择 |
|---|---|
| 只看一部电影会放在哪 | 关闭「下载完成后自动整理」，选「仅演练」，再到「下载」手动选一部 |
| 下载完就帮我排好，等我看过再放 | 开启「下载完成后自动整理」，选「整理前先审批」 |
| 确定的直接放，遇到问题再问我 | 开启「下载完成后自动整理」，选「直接整理」 |
| 我自己把文件放进源目录 | 在「高级」里选择要扫描的目录，再选上面任一种整理方式 |

**首次开启也会检查以前已完成的下载。** 下载完成和文件夹扫描是两种独立的开始方式。正在下载的目录交给下载器判断何时完成，手动投放的目录再开扫描。[设置自动整理和例外规则](guides/automation-and-approval.md)

## 首页有待处理的事

- **需核对**。点「修正识别」核对年份或季集。同名电影选错了，可以先看新路径再保存。[看《沙丘》的例子](getting-started/first-run.md#审阅第一份整理方案)
- **待批准**。打开「审阅方案」，看这次所有视频和字幕的去向。核对无误，点一次「批准」。如果改过识别结果，按新方案核对。
- **已整理，但看不到海报或影片**。先看文件是否已经放好，再[检查 TMM 和 Plex](guides/troubleshooting.md#tmm-与-plex)。
- **其他问题**。[按现象排查](guides/troubleshooting.md)或[查看任务停在哪一步](concepts/jobs.md)。

## 继续使用

- **安装和设置** · [群晖与 Unraid](guides/nas-docker.md) · [首次配置](getting-started/first-configuration.md) · [网页导航](getting-started/webui.md#登录后的六个入口) · [更新日志](../CHANGELOG.md)
- **整理现有内容** · [补充字幕](guides/subtitles.md) · [转换链接与迁移已有媒体库](guides/link-conversion-and-migration.md) · [授权下载](guides/authorized-downloads.md)
- **了解 AI** · [如何识别和核验影片](concepts/recognition.md) · [接入模型、聊天和外部助手](guides/ai-backends-and-harness.md) · [权限与安全](concepts/security-model.md)
- **用命令行** · [演练、执行与撤回](getting-started/first-run-cli.md) · [网页与命令行对照](getting-started/webui.md#webui-与-cli-对照) · [配置与撤回](concepts/configuration.md)
- **查参数** · [命令](reference/cli.md) · [配置](reference/configuration.md) · [MCP 工具](reference/capabilities.md) · [错误码](reference/error-codes.md)
