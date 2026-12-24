# 部署

[English](deploy.en.md) · [用户手册](../README.md)

在 Linux NAS 或服务器上用 Docker Compose 安装 MediaAgent。已有下载器和媒体服务器可以继续使用。第一次搭建时，也可以[一起安装 qBittorrent 和 Jellyfin 或 Plex](../guides/nas-docker.md)。只整理自己放入源目录的文件时，这些服务都可以不装。

Compose 部署请在容器内运行 CLI，例如 `docker compose exec mediaagent mediaagent config check`。宿主机安装的 CLI 会从不同目录解析相对路径，可能打开另一份状态库或媒体库，因此不支持用它直接操作部署中的 `config/config.toml`。

## 准备条件

- Linux 主机，安装 Docker Engine 和 Docker Compose。发布镜像支持 `linux/amd64` 和 `linux/arm64`。ARM NAS 和运行 64 位 Linux 的树莓派可使用同一个部署包，Docker 会自动选择对应架构的镜像。
- 下载目录与媒体库所在的存储。建议放在同一个存储卷上，见[推荐的存储布局](#推荐的存储布局)。默认使用符号链接建库；改用硬链接时，源文件与媒体库必须在同一个可写挂载中。
- TMDB 读取令牌（v4 Read Access Token），用于识别和核验作品。
- 按需连接下载器、媒体服务器、tinyMediaManager（TMM）或对话模型。要补充海报和影片资料，可以直接使用内置 TMDB，也可以使用开启 HTTP API 的 TMM（推荐 v5.3.5 或更高版本）。

## 推荐的存储布局

建议把下载目录和媒体库放在同一个存储卷上，并放在同一个上级目录下，例如：

```text
/volume1/data/
├── downloads/   qBittorrent 的保存位置
└── media/       MediaAgent 的媒体库
```

让 qBittorrent、MediaAgent、Plex 和 TMM 都通过 `/data/downloads` 和 `/data/media` 访问相应目录。这样 qBittorrent 的路径映射可照原样填写，Plex 和 TMM 也能沿着库中的相对软链接找到源文件。

**软链接（默认）。** 可以把下载目录和媒体库分别挂载。MediaAgent 只写媒体库，下载源可以保持只读。删除种子的源文件后，库中的软链接会失效。

**硬链接。** 下载目录和媒体库需要位于同一文件系统中。使用 Btrfs 的 NAS 还需将两者放在同一子卷内。上例只要在 `.env` 填写 `MEDIAAGENT_STORAGE=/volume1/data`，MediaAgent 就会把这个上级目录一次性挂载到 `/data`。整个目录都以可读写方式挂载，请使用媒体专用目录，把配置、凭据、备份和私人文件放在外面。Plex 播放时只需要读取权限。

Docker 的每条绑定挂载都是独立挂载。即使两个目录在宿主机的同一块磁盘上，分别绑定 `downloads` 和 `media` 后，容器也无法在它们之间新建硬链接。硬链接建好后，两个文件名共享同一份数据。删除下载目录中的源文件后，媒体库中的文件仍可使用。

下载目录和媒体库不在一起时也能使用，但只能使用软链接，并且要满足以下条件：

- **路径一致。** Plex 和 TMM 看到的路径要与 MediaAgent 一致，或者用 PathSpace 视图、挂载证据描述它们各自的路径。见[路径与挂载](../guides/paths-and-mounts.md)。
- **跨 NAS 依赖网络挂载。** 所有设备都要稳定挂载对方的共享目录。NAS 重启或 SMB 断开后，库中的链接会暂时失效。
- **一个媒体库目录。** 多台 NAS 的下载可以整理进同一目录下的多个命名媒体库。可用来源例外指定去向。

部署后运行 `mediaagent call inspect_paths`，检查每个源到媒体库能否建立硬链接，以及软链接在各服务中能否解析。

### 连接同一台 NAS 上的服务

服务已经在宿主机上开放端口时，用 `host.docker.internal` 加宿主机端口，例如 `http://host.docker.internal:8081`。服务要允许来自 Docker 网络的连接。容器里的 `localhost` 指向容器自身。

如果 qBittorrent 只在 Docker 网络里开放端口，运行 `docker network ls` 找到它所在的网络。假设名字是 `downloads_default`，在 `compose.yaml` 旁创建 `compose.override.yaml`，把最后一行改成实际网络名。

```yaml
services:
  mediaagent:
    networks: [default, media-services]
  web:
    networks: [default, media-services]
networks:
  media-services:
    external: true
    name: downloads_default
```

执行 `docker compose config --quiet` 和 `docker compose up -d`。在网页填写下载器的服务名和容器内端口，例如 `http://qbittorrent:8080`。网页和后台都需要连接下载器，请只加入成员可信的网络。

## 方式一：使用发布的部署包（推荐）

在 GitHub Release 下载 `MediaAgent-deploy-vX.Y.Z.tar.gz` 和对应的 `.sha256` 文件。部署包里有 `compose.yaml`、`.env.example`、`config.example.toml`、中英文版的 `AGENTS.md` 和 `README.md`、`LICENSE` 和 `NOTICE`，其中 Compose 的每个镜像都按摘要（digest）固定，不需要在本机构建。

```sh
sha256sum -c MediaAgent-deploy-vX.Y.Z.tar.gz.sha256
tar -xzf MediaAgent-deploy-vX.Y.Z.tar.gz
cd MediaAgent
mkdir -p config
cp config.example.toml config/config.toml
cp .env.example .env
mkdir -p state private
chmod 700 private
```

## 方式二：从源码构建

```sh
git clone https://github.com/RoboQing/MediaAgent.git MediaAgent
cd MediaAgent
mkdir -p config
cp config.example.toml config/config.toml
cp .env.example .env
mkdir -p state private
chmod 700 private
```

之后的命令与部署包相同，只是首次启动时加上 `--build`，例如 `docker compose up --build -d`。如果无法访问 Docker Hub，可在 `.env` 中设置 `PYTHON_IMAGE` 使用其他镜像源的官方 Python 镜像。

## 调整 Compose 与目录

不使用终端管理容器时，按[群晖和 Unraid 部署步骤](../guides/nas-docker.md)配置卷和运行用户。

1. **运行用户。** `.env` 中的 `MEDIAAGENT_UID` 和 `MEDIAAGENT_GID`（默认 1000）决定容器以哪个用户运行。`config`、`state`、`private` 和媒体库目录都必须能被这个 UID/GID 写入；`private` 只应由它访问（`chmod 700`）。启动前在宿主机执行 `sudo chown 1000:1000 config config/config.toml state private`，将示例数字换成实际的 UID 和 GID。
2. **挂载。** 采用上面的目录布局，就在 `.env` 填 `MEDIAAGENT_STORAGE=/volume1/data`。想先用空目录试一下，可以保留默认的 `./data`，执行 `mkdir -p data/downloads data/media`。启动前这些目录必须已经存在。在「设置 → 媒体库」中选择容器内的 `/data/downloads` 和 `/data/media`，分别作为源目录和媒体库目录。
3. **挂载标记。** 在网页选择媒体库并「保存并检查」后，会自动配置媒体库标记。若要给只读的下载目录设置标记，在实际卷的根目录创建标记文件，再到存储设置的「高级」中填写文件名。标记缺失时，MediaAgent 认为该存储离线，不会在上面读写。
4. **路径一致。** Plex 和 TMM 必须能看到对应的源目录与媒体库目录。它们看到的路径与 MediaAgent 不同时，见 [路径与挂载](../guides/paths-and-mounts.md)。

### 让下载目录保持只读

使用软链接或分盘存放时，可以将 `compose.yaml` 中目标为 `/data` 的一整条挂载替换成下面两条，按实际情况修改宿主机路径。保留配置、状态和凭据挂载。此时 `MEDIAAGENT_STORAGE` 不再生效，也不能建硬链接。

```yaml
    - type: bind
      source: /volume1/downloads
      target: /data/downloads
      read_only: true
      bind: {create_host_path: false}
    - type: bind
      source: /volume2/media
      target: /data/media
      bind: {create_host_path: false}
```

### 配置目录为什么需要可写

把主机的 `./config` 整个目录以可写方式绑定到 `/config/settings`。容器读取 `/config/settings/config.toml`。保存设置时会在同一目录内写临时文件，再原子替换原文件。单独绑定一个文件，即使允许写入，也无法完成这种替换。

## 已有部署怎么试用

**这个版本不读取 v0.3.3 及更早版本的状态库。** 看到 `database_version` 时，请保留整个原目录，不要删除或改写其中的数据库文件。

1. 停止原部署的网页和后台服务，备份整个部署目录。原来的管理员、任务、聊天和撤回记录留在原状态目录。
2. 在另一个部署目录中全新安装，给新服务使用独立的空 `state/` 目录。新网页和新后台服务共用这个目录。重新创建管理员，核对媒体库和下载目录。已有影片、字幕、海报不需要搬动。
3. 先关闭「下载完成后自动整理」和目录扫描，选「只看效果」。新安装没有原来的处理记录，开启自动整理会重新检查已完成的下载。新安装不能撤回原部署的整理操作。

要查看原记录，先停止新服务，再用原程序和原部署目录启动。不要让两套服务同时整理相同的文件。

## 启动与检查

`docker compose up -d` 会同时启动网页和后台。默认在宿主机的所有网络接口发布 8080 端口，请限制为可信局域网访问。只供 NAS 本机访问时，把 `web.ports` 改为 `["127.0.0.1:8080:8080"]`。只启动后台可运行 `docker compose up -d mediaagent`。

首次只想试一个种子时，在第一次启动前把 `[automation] sync_downloads` 设为 `false`。从 v0.2.0 起，新任务默认预演。用容器的运行用户检查配置、状态和凭据目录的写权限，成功后再启动服务：

```sh
docker compose config --quiet
docker compose run --rm --no-deps --entrypoint sh mediaagent -ec 'test -w /config/settings && test -w /config/state && test -w /run/mediaagent-secrets'
docker compose up -d
docker compose exec mediaagent mediaagent storage
```

在局域网任一台电脑打开 `http://NAS的IP:8080`，例如 `http://192.168.1.10:8080`。首次创建管理员时，在部署目录运行 `docker compose logs web | grep 'WebUI setup code'`，填写最近一次启动的设置码。

`storage` 列出每个根目录是否在线以及剩余空间。某个根目录显示 `online: false` 时，按 `reason` 检查挂载、权限和挂载标记（见 [故障排查](../guides/troubleshooting.md)）。

常驻的 `mediaagent` 服务默认运行 `mediaagent serve`：每轮同步下载器（如已开启）、扫描配置的投递目录，并推进到期的任务。一轮结束后默认等 30 秒再开始下一轮。`serve --interval 秒数` 可调整间隔，`serve --once` 只运行一轮；`mediaagent tick` 只推进一次到期的任务。

## 在容器中执行命令

文档中的 `mediaagent ...` 命令都在容器里运行。可以用 `docker compose exec mediaagent sh` 进入容器后执行，也可以直接执行单条命令：

```sh
docker compose exec mediaagent mediaagent jobs pending
```

需要从标准输入读取数据时加 `-T`，例如 `docker compose exec -T mediaagent mediaagent upload subs.7z --stdin < subs.7z`。需要传入的 JSON 文件可以放在宿主机的 `state` 目录，在容器中通过 `/config/state/文件名` 读取。

单次查询或操作通常把结果以 JSON 写到标准输出；`private-input` 成功时标准输出为空，退出码为 0。命令执行中捕获的应用错误以 `{"error": {"code": ..., "message": ...}}` 写到标准错误，退出码为 1。命令名、必填参数或选项值未通过 argparse 解析时，标准错误显示用法和原因，退出码为 2。详见[错误码](../reference/error-codes.md)。

## Compose 服务一览

| 服务 | 配置文件组（profile） | 用途 |
|---|---|---|
| `mediaagent` | 默认 | 常驻服务，运行 `serve` |
| `bootstrap` | `bootstrap` | 只挂载配置、状态和凭据目录，用于在接入存储前先通过聊天完成配置 |
| `web` | 默认 | [WebUI](webui.md)，默认发布到 NAS 所有网络接口的 8080 端口 |
| `qbittorrent` | `qbittorrent` | 可选下载器，文件保存在源目录 `/data/downloads` |
| `jellyfin` | `jellyfin` | 可选媒体服务器，只读访问 `/data` |
| `plex` | `plex` | 可选媒体服务器，只读访问 `/data`，首次启动需要认领 |
| `mcp` | `mcp` | 带令牌鉴权的 HTTP MCP 服务，端口只发布到宿主机 `127.0.0.1:8765` |
| `goal-mcp`、`goal-worker` | `goals` | 为 AI harness 提供按目标隔离的 MCP 会话，并派发目标 |
| `harness-dsh`、`harness-codex`、`harness-claude` | `dsh`、`codex`、`claude` | 独立容器中的 DeepSeek harness、Codex 或 Claude Code |

所有 MediaAgent 容器都以只读根文件系统运行，丢弃全部 Linux capabilities 并禁止提权。相关说明见 [AI 后端与 harness](../guides/ai-backends-and-harness.md) 和 [安全模型](../concepts/security-model.md)。

## 外网访问

在局域网内创建管理员后，可为域名配置 HTTPS 反向代理，或通过 SSH 隧道连接 NAS。[外网访问步骤](webui.md#外网访问)

## 下一步

- [首次配置](first-configuration.md)
- [第一次整理](first-run.md)
