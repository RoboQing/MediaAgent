# 部署

MediaAgent 以 Docker Compose 方式运行在 Linux NAS 或 Linux 服务器上。已经在运行的 qBittorrent、tinyMediaManager（TMM）和 Plex 由你自己管理，MediaAgent 只通过配置中的 URL 访问它们。

Compose 部署请在容器内运行 CLI，例如 `docker compose exec mediaagent mediaagent config check`。宿主机安装的 CLI 会从不同目录解析相对路径，可能打开另一份状态库或媒体库，因此不支持用它直接操作部署中的 `config/config.toml`。

## 准备条件

- Linux 主机，安装 Docker Engine 和 Docker Compose。发布镜像支持 `linux/amd64` 和 `linux/arm64`。ARM NAS 和运行 64 位 Linux 的树莓派可使用同一个部署包，Docker 会自动选择对应架构的镜像。
- 下载目录与媒体库所在的存储。建议放在同一个存储卷上，见[推荐的存储布局](#推荐的存储布局)。默认使用符号链接建库；改用硬链接时，源文件与媒体库必须在同一个可写挂载中。
- TMDB 读取令牌（v4 Read Access Token），用于识别和核验作品。
- 可选：qBittorrent Web UI、TMM（推荐 v5.3.5 或更高版本并开启 HTTP API）、Plex，以及一个模型 API（OpenAI 兼容接口、Ollama 或 Anthropic）。

## 推荐的存储布局

建议把下载目录和媒体库放在同一个存储卷上，并放在同一个上级目录下，例如：

```text
/volume1/data/
├── downloads/   qBittorrent 的保存位置
└── media/       MediaAgent 的媒体库
```

让 qBittorrent、MediaAgent、Plex 和 TMM 都通过 `/data/downloads` 和 `/data/media` 访问相应目录。这样 qBittorrent 的路径映射可照原样填写，Plex 和 TMM 也能沿着库中的相对软链接找到源文件。

**软链接（默认）。** 可以把下载目录和媒体库分别挂载。MediaAgent 只写媒体库，下载源可以保持只读。删除种子的源文件后，库中的软链接会失效。

**硬链接。** 下载目录和媒体库需要位于同一文件系统中。使用 Btrfs 的 NAS 还需将两者放在同一子卷内。在 qBittorrent、MediaAgent、Plex 和 TMM 各自的 Compose 服务中，都将共同的上级目录一次性可写挂载：

```yaml
volumes:
  - /volume1/data:/data
```

Docker 的每条绑定挂载都是独立挂载。即使两个目录在宿主机的同一块磁盘上，分别绑定 `downloads` 和 `media` 后，容器也无法在它们之间新建硬链接。硬链接建好后，两个文件名共享同一份数据。删除下载目录中的源文件后，媒体库中的文件仍可使用。

下载目录和媒体库不在一起时也能使用，但只能使用软链接，并且要满足以下条件：

- **路径一致。** Plex 和 TMM 看到的路径要与 MediaAgent 一致，或者用 PathSpace 视图、挂载证据描述它们各自的路径。见[路径与挂载](../guides/paths-and-mounts.md)。
- **跨 NAS 依赖网络挂载。** 所有设备都要稳定挂载对方的共享目录。NAS 重启或 SMB 断开后，库中的链接会暂时失效。
- **一个媒体库目录。** 多台 NAS 的下载可以整理进同一目录下的多个命名媒体库。可用来源例外指定去向。

部署后运行 `mediaagent call inspect_paths`，检查每个源到媒体库能否建立硬链接，以及软链接在各服务中能否解析。

容器访问宿主机上的服务时可使用 `host.docker.internal`（Compose 已映射到宿主机网关）；访问其他容器时，使用它们所在网络中可解析的地址。

## 方式一：使用发布的部署包（推荐）

在 GitHub Release 下载 `MediaAgent-deploy-vX.Y.Z.tar.gz` 和对应的 `.sha256` 文件。部署包里有 `compose.yaml`、`.env.example`、`config.example.toml`、供 AI 工具阅读的 `AGENTS.md`、`README.md`、`LICENSE` 和 `NOTICE`，其中 Compose 的每个镜像都按摘要（digest）固定，不需要在本机构建。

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
git clone <仓库地址> MediaAgent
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
2. **挂载。** 示例 Compose 绑定了两台 NAS 的下载目录、一个归档目录和媒体库，路径都是 `/srv/storage/...`。按实际存储修改 `compose.yaml` 中 `x-mediaagent` 下的 `volumes`，再到「设置 → 媒体库」选择容器看到的下载源与媒体库（也可手改 `[sources]` 和 `[library]`）。下载和归档源以只读方式挂载，只有媒体库可写。所有绑定都设置了 `create_host_path: false`：`config/config.toml`、`state`、`private` 和各个存储目录必须在启动前存在。
3. **挂载标记。** 在网页选择媒体库并「保存并检查」后，会自动配置媒体库标记。若要给只读的下载目录设置标记，在实际卷的根目录创建标记文件，再到存储设置的「高级」中填写文件名。标记缺失时，MediaAgent 认为该存储离线，不会在上面读写。
4. **路径一致。** Plex 和 TMM 必须能看到对应的源目录与媒体库目录。它们看到的路径与 MediaAgent 不同时，见 [路径与挂载](../guides/paths-and-mounts.md)。

### 配置目录为什么需要可写

把主机的 `./config` 整个目录以可写方式绑定到 `/config/settings`。容器读取 `/config/settings/config.toml`。保存设置时会在同一目录内写临时文件，再原子替换原文件。单独绑定一个文件，即使允许写入，也无法完成这种替换。

v0.2 的只读单文件挂载仍可启动，继续使用旧版已批准的数据库配置。「首页」顶部提示配置只读，设置页显示只读原因，CLI 保存也会失败。先停服并统一更新共用状态目录的所有服务，再重新创建容器。具体步骤见[从 v0.2.x 升级](../../CHANGELOG.md#从-v02x-升级)。

## 启动与检查

首次只想试一个种子时，在第一次启动前把 `[automation] sync_downloads` 设为 `false`。从 v0.2.0 起，新任务默认预演。用容器的运行用户检查配置、状态和凭据目录的写权限，成功后再启动服务：

```sh
docker compose config --quiet
docker compose run --rm --no-deps --entrypoint sh mediaagent -ec 'test -w /config/settings && test -w /config/state && test -w /run/mediaagent-secrets'
docker compose --profile web up -d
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
| `web` | `web` | [WebUI](webui.md)，默认发布到 NAS 所有网络接口的 8080 端口 |
| `mcp` | `mcp` | 带令牌鉴权的 HTTP MCP 服务，端口只发布到宿主机 `127.0.0.1:8765` |
| `goal-mcp`、`goal-worker` | `goals` | 为 AI harness 提供按目标隔离的 MCP 会话，并派发目标 |
| `harness-dsh`、`harness-codex`、`harness-claude` | `dsh`、`codex`、`claude` | 独立容器中的 DeepSeek harness、Codex 或 Claude Code |

所有 MediaAgent 容器都以只读根文件系统运行，丢弃全部 Linux capabilities 并禁止提权。相关说明见 [AI 后端与 harness](../guides/ai-backends-and-harness.md) 和 [安全模型](../concepts/security-model.md)。

## 外网访问

在局域网内创建管理员后，可为域名配置 HTTPS 反向代理，或通过 SSH 隧道连接 NAS。[外网访问步骤](webui.md#外网访问)

## 下一步

- [首次配置](first-configuration.md)
- [第一次整理](first-run.md)
