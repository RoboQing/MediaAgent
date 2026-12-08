# 部署

MediaAgent 以 Docker Compose 方式运行在 Linux NAS 或 Linux 服务器上。已经在运行的 qBittorrent、tinyMediaManager（TMM）和 Plex 由你自己管理，MediaAgent 只通过配置中的 URL 访问它们。

## 准备条件

- Linux 主机，安装 Docker Engine 和 Docker Compose。发布镜像支持 `linux/amd64` 和 `linux/arm64`。ARM NAS 和运行 64 位 Linux 的树莓派可使用同一个部署包，Docker 会自动选择对应架构的镜像。
- 下载目录与媒体库所在的存储。默认使用符号链接建库；改用硬链接时，源文件与媒体库必须在同一个可写挂载中。
- TMDB 读取令牌（v4 Read Access Token），用于识别和核验作品。
- 可选：qBittorrent Web UI、TMM（推荐 v5.3.5 或更高版本并开启 HTTP API）、Plex，以及一个模型 API（OpenAI 兼容接口、Ollama 或 Anthropic）。

容器访问宿主机上的服务时可使用 `host.docker.internal`（Compose 已映射到宿主机网关）；访问其他容器时，使用它们所在网络中可解析的地址。

## 方式一：使用发布的部署包（推荐）

在 GitHub Release 下载 `MediaAgent-deploy-vX.Y.Z.tar.gz` 和对应的 `.sha256` 文件。部署包里有 `compose.yaml`、`.env.example`、`config.example.toml`、`README.md`、`LICENSE` 和 `NOTICE`，其中 Compose 的每个镜像都按摘要（digest）固定，不需要在本机构建。

```sh
sha256sum -c MediaAgent-deploy-vX.Y.Z.tar.gz.sha256
tar -xzf MediaAgent-deploy-vX.Y.Z.tar.gz
cd MediaAgent
cp config.example.toml config.toml
cp .env.example .env
mkdir -p state private
chmod 700 private
```

## 方式二：从源码构建

```sh
git clone <仓库地址> MediaAgent
cd MediaAgent
cp config.example.toml config.toml
cp .env.example .env
mkdir -p state private
chmod 700 private
```

之后的命令与部署包相同，只是首次启动时加上 `--build`，例如 `docker compose up --build -d`。如果无法访问 Docker Hub，可在 `.env` 中设置 `PYTHON_IMAGE` 使用其他镜像源的官方 Python 镜像。

## 调整 Compose 与目录

1. **运行用户。** `.env` 中的 `MEDIAAGENT_UID` 和 `MEDIAAGENT_GID`（默认 1000）决定容器以哪个用户运行。`state`、`private` 和媒体库目录都必须能被这个 UID/GID 写入；`private` 只应由它访问（`chmod 700`）。启动前在宿主机执行 `sudo chown 1000:1000 state private`，将示例数字换成实际的 UID 和 GID。
2. **挂载。** 示例 Compose 绑定了两台 NAS 的下载目录、一个归档目录和媒体库，路径都是 `/srv/storage/...`。按实际存储修改 `compose.yaml` 中 `x-mediaagent` 下的 `volumes`，并同步修改 `config.toml` 的 `[sources]` 与 `[library]`。下载和归档源以只读方式挂载，只有媒体库可写。所有绑定都设置了 `create_host_path: false`：`config.toml`、`state`、`private` 和各个存储目录必须在启动前存在。
3. **挂载标记。** 在 `config.toml` 的 `[mount_markers]` 中为每个根目录指定一个标记文件（示例为 `.mediaagent-online`），并在实际文件系统上的对应根目录里创建它。标记缺失时，MediaAgent 认为该存储离线，不会在上面读写。
4. **路径一致。** Plex 和 TMM 必须能看到对应的源目录与媒体库目录。它们看到的路径与 MediaAgent 不同时，见 [路径与挂载](../guides/paths-and-mounts.md)。

## 启动与检查

首次只想试一个种子时，在第一次启动前把 `[automation] sync_downloads` 设为 `false`。从 v0.2.0 起，新任务默认预演。用容器的运行用户检查两个目录的写权限，成功后再启动服务：

```sh
docker compose config --quiet
docker compose run --rm --no-deps --entrypoint sh mediaagent -ec 'test -w /config/state && test -w /run/mediaagent-secrets'
docker compose up -d
docker compose exec mediaagent mediaagent storage
```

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
| `web` | `web` | [WebUI](webui.md)，端口只发布到宿主机 `127.0.0.1:8080` |
| `mcp` | `mcp` | 带令牌鉴权的 HTTP MCP 服务，端口只发布到宿主机 `127.0.0.1:8765` |
| `goal-mcp`、`goal-worker` | `goals` | 为 AI harness 提供按目标隔离的 MCP 会话，并派发目标 |
| `harness-dsh`、`harness-codex`、`harness-claude` | `dsh`、`codex`、`claude` | 独立容器中的 DeepSeek harness、Codex 或 Claude Code |

所有 MediaAgent 容器都以只读根文件系统运行，丢弃全部 Linux capabilities 并禁止提权。相关说明见 [AI 后端与 harness](../guides/ai-backends-and-harness.md) 和 [安全模型](../concepts/security-model.md)。

## 下一步

- [首次配置](first-configuration.md)
- [第一次整理](first-run.md)
