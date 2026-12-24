# MediaAgent 用户手册

[English](README.en.md) · [MediaAgent](../README.md)

**从源目录取文件，整理到媒体库目录。** 第一次用，先选一部已经下载好的电影试一遍。用「只看效果」能看到整理后的名字和位置，媒体库里的内容不会改变。

[安装到 Windows 或 Mac](getting-started/desktop.md) · [NAS 选装下载器和媒体服务器](guides/nas-docker.md) · [安装到 NAS 或服务器](getting-started/deploy.md) → [打开网页](getting-started/webui.md#启动并创建管理员) → [跟着截图整理第一部电影](getting-started/first-run.md)

## 选择界面语言

网页按浏览器语言偏好显示，命令行跟随运行环境。在「设置 → 系统」或用 `mediaagent config set ui.language en` 指定语言，两端都会使用这个选择。用 `mediaagent config unset ui.language` 可恢复自动选择。切换语言只改变说明和操作提示，保留片名、文件名、已有对话和待审方案。[语言设置](reference/configuration.md#ui)

## 这两个目录怎么选

| 要找的地方 | 例子 | 在网页上怎么选 |
|---|---|---|
| 源目录，原文件在哪里 | `/volume1/downloads` | 在「设置 → 媒体库 → 下载目录」添加。用下载器时选它保存视频的文件夹 |
| 媒体库目录，整理结果放哪里 | `/volume1/media` | 首次设置时选这个总目录，再勾选子文件夹。以后在「设置 → 媒体库」点「添加媒体库」 |

两个目录可以在同一块硬盘上，请把它们分开放，避免把整理结果再次当作源文件。[推荐的目录布局](getting-started/deploy.md#推荐的存储布局)

**子库怎么分？** 电影和剧集各需要一个默认库，暂时不用的可以空着。假设你平时看电影、美剧和动画剧集，可以按下面的例子设置。名称按你的习惯来。

| 媒体库里的子文件夹 | 在 MediaAgent 里选的类型 | 在 Plex、Emby 或 Jellyfin 里添加的文件夹和类型 |
|---|---|---|
| 电影 | 电影 | `media/电影`，电影 |
| 美剧 | 剧集 | `media/美剧`，剧集 |
| 动画剧集 | 剧集 | `media/动画剧集`，剧集 |

把「美剧」设为默认剧集库后，新剧集通常进「美剧」。动画剧集可以在任务里选「放入其他媒体库」。给库取名「动画剧集」不会自动把动画挑出来。

已经在用 **Plex、Jellyfin 或 Emby**，可以选一台连接。把电影库对应到服务器的电影库，剧集库对应到剧集库，整理后就能刷新并检查影片是否出现。[核对下载器和播放器看到的路径](guides/paths-and-mounts.md)

## 原文件要保留吗

还在做种，优先选链接。两块盘之间整理，选复制。只想在媒体库留一份，可以移动自己管理的本地文件，逐次批准。文件已经在媒体库里，打开「原地改名」就能修改视频和配套文件的名字。

想自动补资料和海报，可以选择「内置 TMDB」。[怎么选整理方式、试写资料和撤回](guides/placement.md)

## 从电脑上挑一部电影

在「下载 → 从源目录选择文件」选源目录，点「扫描文件」。先选视频，再选同一文件夹里的字幕。点「只看效果」不会写入媒体库。点「创建审阅任务」后，打开「查看整理任务」核对去向，批准才会执行。手动选文件无需开启长期扫描。

## 想自动整理到哪一步

| 你想做的事 | 在「设置 → 自动整理」中选择 |
|---|---|
| 只看一部电影会放在哪 | 关闭「下载完成后自动整理」，展开「高级」选「只看效果」，再到「下载」手动选一部 |
| 下载完就帮我排好，等我看过再放 | 开启「下载完成后自动整理」，选「人工审阅」 |
| 确定的直接放，遇到问题再问我 | 开启「下载完成后自动整理」，选「自动整理」 |
| 我自己把文件放进源目录 | 在「高级」里选择要扫描的目录，再选上面任一种整理方式 |

**首次开启也会检查以前已完成的下载。** 下载完成和文件夹扫描是两种独立的开始方式。正在下载的目录交给下载器判断何时完成，手动投放的目录再开扫描。[设置自动整理和例外规则](guides/automation-and-approval.md)

**只看效果和人工审阅有什么区别？** 两者都能看见预计去向。选「只看效果」，演练完成就结束，结果留在「整理记录」里。选「人工审阅」，任务一直等你决定，其他任务暂时不会接手同一批源文件。

## 首页有待处理的事

- 遇到**需核对**，点「修正识别」，对照年份或季集。改动一集时，顺手看一眼字幕跟到了哪一集。[看《沙丘》的例子](getting-started/first-run.md#审阅第一份整理方案)
- 遇到**待批准**，点「审阅方案」，核对视频和字幕的去向。点「确认并整理」就会开始。只想先记下修正，点「保存识别结果」，以后再继续。[修改、跳过和处理冲突](guides/automation-and-approval.md#需要我确认什么)
- **已整理，但看不到海报或影片**时，先看文件是否已经放好，再[检查 TMM 和 Plex](guides/troubleshooting.md#tmm-与-plex)。
- 遇到**其他问题**，可以[按现象排查](guides/troubleshooting.md)或[查看任务停在哪一步](concepts/jobs.md)。

## 让几台电脑用同一套忽略规则

可以把文件夹名和文件名后缀写进一个 JSON 文件，在每台设备的「设置 → 系统 → 插件」预览并启用。想先看效果，试试预装的 **Behind the Scenes**。[试用插件、分享规则或接入自己的资源目录](guides/plugins.md)

## 继续使用

- **记住我的习惯** · [只收正片](guides/automation-and-approval.md#只把正片放进媒体库) · [记住这部剧的季号](guides/automation-and-approval.md#让下一集跟着这次修正走) · [动画单独入库](guides/automation-and-approval.md#动画想单独放一个库) · [文件名显示画质](guides/automation-and-approval.md#想让文件名带上画质)

- **安装和设置** · [群晖与 Unraid](guides/nas-docker.md) · [首次配置](getting-started/first-configuration.md) · [网页导航](getting-started/webui.md#登录后的六个入口) · [更新日志](../CHANGELOG.md)
- **整理现有内容** · [补充字幕](guides/subtitles.md) · [转换链接与迁移已有媒体库](guides/link-conversion-and-migration.md) · [授权下载](guides/authorized-downloads.md)
- **了解 AI** · [如何识别和核验影片](concepts/recognition.md) · [接入模型、聊天和外部助手](guides/ai-backends-and-harness.md) · [权限与安全](concepts/security-model.md) · [AI 工具操作手册](agents/AGENTS.md)
- **用命令行** · [演练、执行与撤回](getting-started/first-run-cli.md) · [网页与命令行对照](getting-started/webui.md#webui-与-cli-对照) · [配置与撤回](concepts/configuration.md)
- **查参数** · [命令](reference/cli.md) · [配置](reference/configuration.md) · [MCP 工具](reference/capabilities.md) · [错误码](reference/error-codes.md)
