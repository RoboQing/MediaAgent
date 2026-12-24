# 在 NAS 的 Docker 界面部署

[English](nas-docker.en.md) · [用户手册](../README.md)

先校验并解压部署包。把 `.env.example` 复制为 `.env`，创建 `config/`、`state/` 和 `private/`，把 `config.example.toml` 复制为 `config/config.toml`。选一个能读取下载共享、写入媒体库的 NAS 用户，查清它的数字 UID 和 GID。在部署目录运行 `sudo chown 1000:1000 config config/config.toml state private`，将 `1000:1000` 换成容器实际使用的 UID/GID。确保该用户可写这三个目录，并限制其他用户访问 `.env` 和 `private/`。

| 主机目录 | 容器目录（示例） | 权限 |
|---|---|---|
| 部署目录下的 `config/` | `/config/settings` | 读写，绑定整个目录 |
| 部署目录下的 `state/` | `/config/state` | 读写 |
| 部署目录下的 `private/` | `/run/mediaagent-secrets` | 读写 |
| `MEDIAAGENT_STORAGE` 指定的共同父目录 | `/data` | 读写，包含 `downloads`、`media` 两个子目录 |

例如宿主机上有 `/volume1/data/downloads` 和 `/volume1/data/media`，就在 `.env` 写入 `MEDIAAGENT_STORAGE=/volume1/data`。容器内的源目录和媒体库目录分别是 `/data/downloads` 和 `/data/media`。需要只读下载共享时，可改用独立挂载，如 `/srv/storage/nas1/downloads` 只读、`/srv/storage/library` 读写。这时请使用软链接。[存储布局和硬链接限制](../getting-started/deploy.md#推荐的存储布局)

### 群晖 Container Manager

1. 把部署目录放在群晖共享文件夹里。在 `.env` 填写 `MEDIAAGENT_UID` 和 `MEDIAAGENT_GID`。
2. 在 Container Manager 中创建 Compose 项目，工作目录选择部署目录，项目配置使用包内的 `compose.yaml`。确认 `.env` 中的 `MEDIAAGENT_STORAGE` 指向实际共享目录。
3. 在项目配置中核对上表。网页和后台服务默认一起启动。保留网页服务的 `command` 和端口映射。
4. 启动项目，确认 `mediaagent` 和 `web` 都在运行。在 `web` 容器的日志中找到本次启动的 `WebUI setup code`。按下方的首次登录步骤使用。

项目的工作目录和 Compose 文件选择方法见[群晖项目说明](https://kb.synology.com/en-global/DSM/help/ContainerManager/docker_project)。

### Unraid

1. 将部署包解压到应用数据共享中的独立目录。在 Docker 界面按包内 `compose.yaml` 创建常驻容器和网页容器。两个容器都使用 `mediaagent` 服务的完整镜像引用，保留摘要。常驻容器使用默认命令，网页容器的命令参数填 `web`。
2. 在每个容器的「卷」或「存储空间」设置中逐项添加上表中的绑定。主机路径填写完整路径，例如 `/mnt/user/appdata/MediaAgent/config`。两个容器要看到相同的配置、状态、私密目录和媒体路径。
3. 在容器运行参数中设置实际的 `--user UID:GID`，按包内设置传入 `.env` 的环境变量以及 `MEDIAAGENT_SECRET_DIR=/run/mediaagent-secrets`。沿用包内的只读根文件系统、临时目录和权限设置。只在网页容器添加端口发布 `8080:8080`。
4. 启动两个容器，打开网页容器的日志。首次创建管理员时使用最近一次启动打印的 `WebUI setup code`。

主机路径、容器路径和环境变量的填写方式见[Unraid 容器管理说明](https://docs.unraid.net/unraid-os/using-unraid-to/run-docker-containers/managing-and-customizing-containers/)。

### 首次登录

按 [WebUI 入门](../getting-started/webui.md) 在局域网任一台电脑打开 `http://NAS的IP:8080` 并创建管理员。进入引导的「媒体库」步骤，点击「选择文件夹」，选中可写的媒体库目录（如 `/data/media`）后「保存并检查」。找不到目录时，回到 NAS 核对两个容器的卷设置，保存并重新创建相关容器，再回到引导。
