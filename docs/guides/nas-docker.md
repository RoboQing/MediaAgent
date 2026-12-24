# 在 NAS 的 Docker 界面部署

[English](nas-docker.en.md) · [用户手册](https://github.com/RoboQing/MediaAgent/blob/main/docs/README.md)

先校验并解压部署包。首次安装时把 `.env.example` 复制为 `.env`，创建 `config/`、`state/` 和 `private/`，把 `config.example.toml` 复制为 `config/config.toml`。选一个能读取下载共享、写入媒体库的 NAS 用户，查清它的数字 UID 和 GID。在部署目录运行 `sudo chown 1000:1000 config config/config.toml state private`，将 `1000:1000` 换成容器实际使用的 UID/GID。确保该用户可写这三个目录，并限制其他用户访问 `.env` 和 `private/`。

| 主机目录 | 容器目录（示例） | 权限 |
|---|---|---|
| 部署目录下的 `config/` | `/config/settings` | 读写，绑定整个目录 |
| 部署目录下的 `state/` | `/config/state` | 读写 |
| 部署目录下的 `private/` | `/run/mediaagent-secrets` | 读写 |
| `MEDIAAGENT_STORAGE` 指定的共同父目录 | `/data` | 读写，包含 `downloads`、`media` 两个子目录 |

例如宿主机上有 `/volume1/data/downloads` 和 `/volume1/data/media`，就在 `.env` 写入 `MEDIAAGENT_STORAGE=/volume1/data`。容器内的源目录和媒体库目录分别是 `/data/downloads` 和 `/data/media`。从空目录试用时，保留默认值 `./data`，运行 `mkdir -p data/downloads data/media`。需要只读下载共享时，可改用独立挂载，如 `/srv/storage/nas1/downloads` 只读、`/srv/storage/library` 读写。此时请使用软链接，并同步调整选装服务的挂载。[存储布局和硬链接限制](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.md#推荐的存储布局)

## 选择要一起安装的服务

在支持 profiles 的 Docker Compose 项目中编辑 `.env`。留空 `COMPOSE_PROFILES` 只启用网页和后台。已有下载器或媒体服务器时，只选缺少的服务。保留其他已启用的 profile，名称用英文逗号分隔。

| 需要安装 | `COMPOSE_PROFILES` | 首次设置里的地址 |
|---|---|---|
| 下载器 | `qbittorrent` | `http://qbittorrent:18080` |
| 媒体服务器 | `jellyfin` 或 `plex` | `http://jellyfin:8096` 或 `http://plex:32400` |
| 下载器和媒体服务器 | `qbittorrent,jellyfin` 或 `qbittorrent,plex` | 使用上面对应的两个地址 |

选装服务的网页默认只在 NAS 本机开放。要从局域网访问，把 `NAS_BIND_IP` 设为 NAS 的内网 IP，例如 `192.168.1.10`。限制访问到可信设备，尤其是在完成管理员设置前。检查 `docker compose config --services` 列出的服务，运行 `docker compose up -d`。端口占用时，修改 `.env` 里的对应数字并重新运行启动命令。

- **[qBittorrent](https://docs.linuxserver.io/images/docker-qbittorrent/)** 使用 `QBITTORRENT_PORT`，默认 18080。选择 1024–65535 内的空闲端口，避开网页的 8080。容器内外端口一起变更，已有连接也要更新。查看 `docker compose logs qbittorrent`，用 `admin` 和本次启动的临时密码登录，立即设置自己的密码。确认保存路径为 `/data/downloads`。只有该子目录可供下载器写入，`qbittorrent.default.conf` 只用于新配置卷。
- **[Jellyfin](https://docs.linuxserver.io/images/docker-jellyfin/)** 使用 `JELLYFIN_PORT`，默认 8096。打开管理网页，完成初始化，在控制台创建 API 密钥。
- **[Plex](https://docs.linuxserver.io/images/docker-plex/)** 使用 `PLEX_PORT`，默认 32400。新服务器在首次启动时需要认领。在部署目录的 Bash 中运行下方命令，粘贴 [Plex 的短期认领码](https://plex.tv/claim) 并回车。等待 `http://NAS的IP:32400/web` 显示已认领后，运行 `docker compose up -d` 重建容器以清除临时值。不要把认领码写入共用的 `.env`。连接 MediaAgent 时用 [Plex 访问令牌](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/)。两种媒体服务器都只更改宿主机端口。

```bash
read -rs -p "Plex claim " PLEX_CLAIM
PLEX_CLAIM="$PLEX_CLAIM" docker compose up -d plex
unset PLEX_CLAIM
```

两种媒体服务器都以只读方式看到整个 `/data`。在选用的服务器中分别把电影库和剧集库指向 `/data/media/Movies`、`/data/media/TV`，按实际子目录调整。不要把下载目录加入媒体库。

## 群晖 Container Manager

1. 把部署目录放在群晖共享文件夹里。在 `.env` 填写 `MEDIAAGENT_UID` 和 `MEDIAAGENT_GID`。
2. 在 Container Manager 中创建 Compose 项目，工作目录选择部署目录，项目配置使用包内的 `compose.yaml`。确认 `.env` 中的 `MEDIAAGENT_STORAGE` 指向实际共享目录。
3. 在项目配置中核对上表。网页和后台服务默认一起启动。保留网页服务的 `command` 和端口映射。
4. 启动项目，确认 `mediaagent` 和 `web` 都在运行。在 `web` 容器的日志中找到本次启动的 `WebUI setup code`。按下方的首次登录步骤使用。

项目的工作目录和 Compose 文件选择方法见[群晖项目说明](https://kb.synology.com/en-global/DSM/help/ContainerManager/docker_project)。

## Unraid

1. 将部署包解压到应用数据共享中的独立目录。在 Docker 界面按包内 `compose.yaml` 创建常驻容器和网页容器。两个容器都使用 `mediaagent` 服务的完整镜像引用，保留摘要。常驻容器使用默认命令，网页容器的命令参数填 `web`。
2. 在每个容器的「卷」或「存储空间」设置中逐项添加上表中的绑定。主机路径填写完整路径，例如 `/mnt/user/appdata/MediaAgent/config`。两个容器要看到相同的配置、状态、私密目录和媒体路径。
3. 在容器运行参数中设置实际的 `--user UID:GID`，按包内设置传入 `.env` 的环境变量以及 `MEDIAAGENT_SECRET_DIR=/run/mediaagent-secrets`。沿用包内的只读根文件系统、临时目录和权限设置。只在网页容器添加端口发布 `8080:8080`。
4. 启动两个容器，打开网页容器的日志。首次创建管理员时使用最近一次启动打印的 `WebUI setup code`。

主机路径、容器路径和环境变量的填写方式见[Unraid 容器管理说明](https://docs.unraid.net/unraid-os/using-unraid-to/run-docker-containers/managing-and-customizing-containers/)。

## 首次登录

按 [WebUI 入门](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/webui.md) 在局域网任一台电脑打开 `http://NAS的IP:8080` 并创建管理员。进入引导的「媒体库」步骤，点击「选择文件夹」，选中可写的媒体库目录（如 `/data/media`）后「保存并检查」。找不到目录时，回到 NAS 核对两个容器的卷设置，保存并重新创建相关容器，再回到引导。

## 检查首次连接和重建

1. 首次设置第三步会检测容器里的地址。等待服务初始化后点「重新检查」，也可运行 `docker compose exec mediaagent mediaagent services detect`。有多个候选时选择上表中的地址。已保存的外部服务只检查连接。地址不对时到设置中的下载器或媒体服务器页核对。
2. 填入下载器用户名和新密码，或媒体服务器的密钥，测试并保存。核对下载路径对应 `/data/downloads`，选择匹配的媒体库。用一部自己有权使用的视频试下载，选择人工审阅，允许建链和刷新。核对方案后确认整理，检查任务的收录结果和播放器内的文件。
3. 保持相同的项目名和工作目录。每个选装服务的 `/config` 存在各自的 Docker 命名卷中。升级前备份这些卷和 `config/`、`private/`、`state/`。重建后复查连接、下载列表和任务历史。不要用 `down -v`，它会删除命名卷。
4. 关闭选装服务前先停用相关自动同步或刷新。以 Jellyfin 为例，先运行 `docker compose stop jellyfin`，再从 `COMPOSE_PROFILES` 移除 `jellyfin`，运行 `docker compose up -d`。已保存连接会报告失败，可在媒体服务器页更新为已有服务，或重新启用该 profile。
