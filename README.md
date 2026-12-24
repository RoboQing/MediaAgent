# MediaAgent

下载完一部电影，你希望它留在原处继续做种，又能在电视上的电影库里按片名找到它。MediaAgent 会识别电影和剧集，把视频和配套字幕用规范的名字放进媒体库。**源文件留在原处，不用再存一份视频。**

[图解第一次整理](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-run.md) · [安装到 NAS](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.md) · [用户手册](https://github.com/RoboQing/MediaAgent/blob/main/docs/README.md) · [下载最新版本](https://github.com/RoboQing/MediaAgent/releases/latest)

## 先选两个目录

**源目录**放待整理的文件。已经在用 qBittorrent，就选它保存下载的文件夹。也可以选一个自己放入影片的文件夹。网页上这两种来源都叫「下载目录」。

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

目前请把源目录和媒体库目录分开。默认使用软链接，删掉或移动源文件会让链接失效。两个目录在同一个文件系统、同一个可写挂载下时，也可以用硬链接。[怎么选链接方式](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.md#推荐的存储布局)

## 想交给它做多少

在「设置 → 自动整理」里，先决定**什么时候开始**，再决定**能不能直接写入**。

1. **什么时候开始？** 想自己挑，就关闭「下载完成后自动整理」，到「下载」选一个已完成的任务。打开这个开关，MediaAgent 就会自动接手，也会检查以前已完成的下载。自己放入文件的目录可以单独开启扫描。
2. **什么时候写入？** 想先看效果，选「仅演练」。想看过每份方案再放行，选「整理前先审批」。想让确定的影片自己入库，选「直接整理」。

**AI 做什么？** MediaAgent 先从文件名识别作品和季集，用 TMDB 核对。遇到命名混乱的合集，配置的 AI 可以结合整批文件判断，再由 MediaAgent 核验。拿不准的文件会留给你处理。即使选了「直接整理」，也不会自动覆盖已有影片。

![用《沙丘》演练，文件清单同时显示源文件和整理后的目标路径](docs/images/guide/11-approved.png)

**第一次建议只试一部。** 关闭「下载完成后自动整理」，选「仅演练」，在「下载」中为一部电影创建整理任务。到「整理记录」查看结果。去向合适后，可以只让这次任务正式整理。[跟着截图操作](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-run.md)

## 安装与连接

准备一台装有 Docker Compose 的 Linux NAS 或服务器、能读写的媒体库存储和一个用于识别影片的 TMDB 读取令牌。首次网页引导还会请你连接对话模型。可用 OpenAI 兼容接口、Ollama 或 Anthropic。

按需要连接服务。qBittorrent 提供下载完成信息，tinyMediaManager（TMM）补海报和影片资料，Plex 刷新媒体库并核对收录结果。只整理文件时可以先不连接这些服务。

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

编辑 `compose.yaml`，挂载源目录和媒体库目录，移除用不到的示例挂载。在 `.env` 设置运行用户的 UID 和 GID，确认它能读取源文件、写入媒体库。使用挂载标记时先在实际存储上创建标记。将下方的 `1000:1000` 换成同一组 UID 和 GID。

```sh
sudo chown 1000:1000 config config/config.toml state private
docker compose --profile web up -d
docker compose logs web
```

在局域网打开 `http://NAS的IP:8080`，用日志里的设置码创建管理员。命令行操作请在容器中运行，例如 `docker compose exec mediaagent mediaagent config check`。

</details>

## 使用时遇到问题

- [下载器有文件，为什么找不到？](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/troubleshooting.md#下载器)
- [为什么还要我核对？怎样改片名、季集或去向？](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/automation-and-approval.md)
- [整理完了，为什么 Plex 里还看不到？](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/troubleshooting.md#tmm-与-plex)

密码和令牌只填在设置页或私密输入框里。聊天内容会保存并发给模型。需要 AI 工具协助部署时，请让它先读部署包里的 `AGENTS.md`。[了解权限和数据安全](https://github.com/RoboQing/MediaAgent/blob/main/docs/concepts/security-model.md) · [私下报告安全漏洞](https://github.com/RoboQing/MediaAgent/blob/main/SECURITY.md)

## 许可证

MediaAgent 自有代码采用 Apache License 2.0。版权声明见 [NOTICE](NOTICE)，许可条款见 [LICENSE](LICENSE)。集成服务及镜像内的第三方软件依各自条款提供。
