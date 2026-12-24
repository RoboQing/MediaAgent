# MediaAgent

[English](README.en.md) · [用户手册](https://github.com/RoboQing/MediaAgent/blob/main/docs/README.md)

下载完一部电影，你希望它留在原处继续做种，又能在电视上的电影库里按片名找到它。MediaAgent 会识别电影和剧集，把视频和配套字幕用规范的名字放进媒体库。**使用链接时，原文件留在原处，不用再存一份视频。**

[安装到 Windows 或 Mac](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/desktop.md) · [图解第一次整理](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-run.md) · [安装到 NAS](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.md) · [用户手册](https://github.com/RoboQing/MediaAgent/blob/main/docs/README.md) · [下载最新版本](https://github.com/RoboQing/MediaAgent/releases/latest)

## 先选两个目录

**源目录**放待整理的文件。已经在用下载器，就选它保存视频的文件夹。也可以选一个自己放入影片的文件夹。网页上这两种来源都叫「下载目录」。

**媒体库目录**放整理结果。比如，把 `沙丘.2021.mkv` 整理进「电影」库后，两个地方都能打开它。

```text
downloads/                     源目录
└── 沙丘.2021.mkv               原文件，名字和位置不变

media/                         媒体库目录
├── 电影/                       电影类型
│   └── 沙丘 (2021)/
│       └── 沙丘 (2021).mkv     指向同一份视频
└── 剧集/                       剧集类型
```

每个子库选一种类型，**电影**或**剧集**。先为两种类型各保留一个默认库，不用的可以留空。也可以再建一个叫「动画电影」的库，类型仍选电影。在 Plex、Emby 或 Jellyfin 里，把对应的子文件夹按相同类型添加到媒体库。

源目录和媒体库目录分开放。桌面版默认复制，服务器版默认的软链接依赖原文件。同一挂载可以用硬链接，跨盘可以复制。想移走本地原件时，需要逐项审阅。已经在媒体库里的文件可以原地改名。[选择整理方式和资料来源](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/placement.md)

## 想交给它做多少

在「设置 → 自动整理」里，先决定**什么时候开始**，再决定**能不能直接写入**。

1. **什么时候开始？** 想自己挑，就关闭「下载完成后自动整理」，到「下载」选一个已完成的任务。打开这个开关，MediaAgent 就会自动接手，也会检查以前已完成的下载。自己放入文件的目录可以单独开启扫描。
2. **什么时候写入？** 想看过每份方案再入库，选「人工审阅」。想让确定的影片自己入库，选「自动整理」。两种方式都能在同一份方案里改片名、季集和字幕配对，核对去向后点一次「确认并整理」。

**AI 做什么？** MediaAgent 先从文件名识别作品和季集，用 TMDB 核对。遇到命名混乱的合集，配置的 AI 可以结合整批文件判断，再由 MediaAgent 核验。拿不准的文件会留给你处理。只点「保存识别结果」可以下次再接着看，哪怕原来选了「自动整理」，也不会因此写入媒体库。

![用《沙丘》演练，文件清单同时显示源文件和整理后的目标路径](docs/images/guide/11-approved.png)

**第一次建议只试一部。** 首次设置时关闭「下载完成后自动整理」，选「只看效果」（以后在「高级」里可以找到），在「下载」中为一部电影创建整理任务。到「整理记录」查看结果。去向合适后，可以只让这次任务正式整理。[跟着截图操作](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-run.md)

**文件已经在电脑上？** 打开「下载 → 从源目录选择文件」，选好源目录后点「扫描文件」。勾选视频，再选同目录字幕。点「只看效果」可以先看去向，点「创建审阅任务」会等你核对后再整理。

## 想跳过花絮，或接入自己的资源目录

在「设置 → 系统 → 插件」启用 **Behind the Scenes**，让新任务跳过同名文件夹。也可以导入别人分享的规则，或[用一个 JSON 文件写自己的插件](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/plugins.md)。插件只提供规则和资料。批准和文件操作都由 MediaAgent 处理。

## 安装与连接

**已有 v0.3.3 或更早的部署？** 请保留原来的状态目录。本版需要新的空状态目录，原任务和撤回记录仍需用原版本查看。[已有部署怎么试用](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.md#已有部署怎么试用)

Windows 和 Mac 可以直接安装桌面版，NAS 或 Linux 服务器使用 Docker Compose。准备好可写的媒体库目录和用于识别影片的 TMDB 读取令牌。首次网页引导还会请你连接对话模型。可用 OpenAI 兼容接口、Ollama 或 Anthropic。

只整理本地文件时，先在「设置 → 媒体服务器和刮削」连接 TMDB 即可识别电影和剧集。没有对话模型时，点「稍后继续」，可以从「设置」分别配置两个目录和整理权限。需要自动接手已完成的下载时，连接 qBittorrent、Transmission 或 Deluge。想在整理后检查影片是否出现在播放器里，选择 Plex、Jellyfin 或 Emby。可以用内置 TMDB 或 tinyMediaManager（TMM）补海报和影片资料。[连接服务](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/paths-and-mounts.md#连接下载器和媒体服务器)

- [群晖和 Unraid 安装步骤](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/nas-docker.md)
- [通用 Docker Compose 安装步骤](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.md)
- [打开网页并创建管理员](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/webui.md#启动并创建管理员)
- [只用命令行完成第一次整理](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-run-cli.md)
- [更新日志与升级说明](https://github.com/RoboQing/MediaAgent/blob/main/CHANGELOG.md)

<details>
<summary>已经解压部署包，怎么启动？</summary>

以下步骤只用于全新安装。在解压出的 `MediaAgent` 目录中准备配置。

```sh
mkdir -p config state private
cp config.example.toml config/config.toml
cp .env.example .env
chmod 700 private
```

假设你的两个目录是 `/volume1/data/downloads` 和 `/volume1/data/media`，就在 `.env` 填 `MEDIAAGENT_STORAGE=/volume1/data`。这个上级目录会整体挂载为可读写，请只选存放媒体的目录。想先用空目录试一下，可以保留默认的 `./data`，执行 `mkdir -p data/downloads data/media`。

在 `.env` 填写能读取源文件、写入媒体库的用户编号 `MEDIAAGENT_UID` 和组编号 `MEDIAAGENT_GID`。将下方的 `1000:1000` 换成同一组编号。

```sh
sudo chown 1000:1000 config config/config.toml state private
docker compose up -d
docker compose logs web
```

在局域网打开 `http://NAS的IP:8080`，用日志里的设置码创建管理员。在网页中选择 `/data/downloads` 为源目录，`/data/media` 为媒体库目录。命令行操作请在容器中运行，例如 `docker compose exec mediaagent mediaagent config check`。

</details>

## 使用时遇到问题

**想换语言？** 网页默认跟随浏览器，命令行跟随系统。可以在「设置 → 系统」指定中文或英文，也可以用 `mediaagent config set ui.language en`。切换界面语言不会改变影片资料语言、目标文件名或待批准的方案。

- [下载器有文件，为什么找不到？](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/troubleshooting.md#下载器)
- [为什么还要我核对？怎样改片名、季集或去向？](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/automation-and-approval.md)
- [整理完了，为什么 Plex 里还看不到？](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/troubleshooting.md#tmm-与-plex)

密码和令牌只填在设置页或私密输入框里。聊天内容会保存并发给模型。需要 AI 工具协助部署时，请让它先读部署包里的 `AGENTS.md`。[了解权限和数据安全](https://github.com/RoboQing/MediaAgent/blob/main/docs/concepts/security-model.md) · [私下报告安全漏洞](https://github.com/RoboQing/MediaAgent/blob/main/SECURITY.md)

## 许可证

MediaAgent 自有代码采用 Apache License 2.0。版权声明见 [NOTICE](NOTICE)，许可条款见 [LICENSE](LICENSE)。集成服务及镜像内的第三方软件依各自条款提供。
