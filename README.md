# MediaAgent

MediaAgent 把下载完成的电影和剧集识别清楚，经你确认后以链接方式整理进媒体库，再交给 tinyMediaManager（TMM）刮削、让 Plex 入库。

```text
下载完成 → 识别 → 你确认 → 建链 → TMM 刮削 → Plex 入库
```

- **下载完成**：qBittorrent 通知或定期同步发现已完成的下载，也可以扫描指定的投递目录。
- **识别**：用文件名规则和 TMDB 核对作品与季集；规则拿不准时，可以交给你配置的 AI 模型复核整个合集，结果同样要经 TMDB 核验。
- **你确认**：每个文件放到哪里、和库里已有内容是否冲突、哪些还需要你决定，都在计划里列清楚，由你批准。
- **建链**：在媒体库中用符号链接或硬链接建出规范的目录结构，下载目录里的文件保持原样，可以继续做种。
- **TMM 刮削**：按已核实的 TMDB ID 刮削，并检查生成的元数据是否对得上。
- **Plex 入库**：刷新 Plex，并确认条目已按正确的路径收录。

此外还能整理已有的媒体库（硬链接与符号链接互转）、补充中文字幕，以及通过聊天或 AI harness 完成多步目标。

## 安全承诺

- **先预演，再写入。** 从 v0.2.0 起，新任务在没有指定执行方式时默认只预演。获准的预演只检查计划，不建链接。示例配置还关闭了所有写入权限，默认的 `plan` 模式下写入媒体库要先经你批准。
- **媒体库文件的覆盖、替换和删除需要人工批准。** 自动整理只新建链接，并在缺少 NFO 的作品目录补写记录标题、年份和 TMDB ID 的种子 NFO，已有 NFO 不会被替换（[详见](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/automation-and-approval.md)）。迁移已有媒体库也需要你批准。暂存附件按保留期自动清理，请另存要长期保留的原件。
- **不改动源文件。** 默认（符号链接）部署中，下载目录在容器中只读挂载；改用硬链接时源文件与媒体库须在同一个可写挂载中，但 MediaAgent 仍只在媒体库目录中写入。回滚只撤销 MediaAgent 自己做的改动。
- **不要把凭据粘贴到聊天中。** 聊天消息原文会写入状态数据库，并发送给模型。请把密码、令牌和 API 密钥放在 `.env` 中，或通过终端命令 `mediaagent private-input` 录入，让集成配置只保存引用。模型和 MCP 客户端不能批准任务或提案；自动执行只在你配置的 `managed` 或 `autonomous` 策略下发生。

详见 [安全模型](https://github.com/RoboQing/MediaAgent/blob/main/docs/concepts/security-model.md)。

## 准备条件

- 一台 Linux NAS 或服务器，安装 Docker Engine 和 Docker Compose（镜像支持 linux/amd64 和 linux/arm64，包括运行 64 位 Linux 的树莓派）
- 下载目录和媒体库所在的存储
- TMDB 读取令牌（用于识别）
- qBittorrent（推荐）、TMM v5.3.5 或更高版本（HTTP API）、Plex
- 可选：一个 AI 模型 API，支持 OpenAI 兼容接口（如 DeepSeek）、Ollama 和 Anthropic

## 快速开始

1. 在 GitHub Release 下载 `MediaAgent-deploy-vX.Y.Z.tar.gz`，校验并解压：

   ```sh
   sha256sum -c MediaAgent-deploy-vX.Y.Z.tar.gz.sha256
   tar -xzf MediaAgent-deploy-vX.Y.Z.tar.gz
   cd MediaAgent
   ```

2. 准备配置和目录：

   ```sh
   cp config.example.toml config.toml
   cp .env.example .env
   mkdir -p state private
   chmod 700 private
   ```

3. 编辑 `compose.yaml` 中的存储挂载，使其指向你的下载目录和媒体库；在 `config.toml` 中填写对应的目录、qBittorrent、TMM 和 Plex 地址，并取消 `[tmdb]` 一节的注释；在 `.env` 中填写运行用户和各项凭据，包括 `TMDB_READ_TOKEN`。在每个存储根目录下创建挂载标记文件（示例为 `.mediaagent-online`）。

   首次只试一个下载时，在**第一次启动前**编辑已有的 `[automation]` 段，设置 `sync_downloads = false`，再用 `notify` 选择种子。

4. 在宿主机上把 `state` 和 `private` 的属主改为 Compose 的运行用户。以下命令用默认的 `1000:1000`，如修改了 `.env`，请换成实际的 `MEDIAAGENT_UID:MEDIAAGENT_GID`。以容器用户检查两个目录均可写，成功后再启动：

   ```sh
   sudo chown 1000:1000 state private
   docker compose run --rm --no-deps --entrypoint sh mediaagent -ec 'test -w /config/state && test -w /run/mediaagent-secrets'
   docker compose up -d
   docker compose exec mediaagent mediaagent storage
   ```

5. 先预演一次整理，确认计划无误后再开启写入权限。按 [第一次整理](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-run.md) 操作。

6. 可选：运行 `docker compose --profile web up -d web`，按 [WebUI 入门](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/webui.md) 创建管理员，即可查看概览和使用 AI 助手。

想先通过聊天完成配置，或从源码构建，见 [部署](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.md) 和 [首次配置](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-configuration.md)。

## 常用命令

以下命令都在容器中运行，例如 `docker compose exec mediaagent mediaagent jobs pending`。

| 命令 | 作用 |
|---|---|
| `mediaagent notify nas1 种子哈希` | 为 qBittorrent 中一个已完成的下载创建整理任务 |
| `mediaagent jobs pending` | 列出等待批准（`NEEDS_APPROVAL`）或需要补充信息（`NEEDS_INPUT`）的任务 |
| `mediaagent show 计划ID` | 查看计划：每个文件的去向、冲突和待确认项 |
| `mediaagent jobs resume 任务ID --approve` | 批准 `NEEDS_APPROVAL` 任务 |
| `mediaagent jobs resume 任务ID --mappings 映射文件` | 为规划阶段的 `NEEDS_INPUT` 任务补充映射 |
| `mediaagent jobs status 任务ID` | 查看任务进度和需要你决定的问题 |

## 文档

- [更新日志与升级步骤](https://github.com/RoboQing/MediaAgent/blob/main/CHANGELOG.md)
- [文档首页](https://github.com/RoboQing/MediaAgent/blob/main/docs/README.md)
- 入门：[部署](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.md) · [首次配置](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-configuration.md) · [第一次整理](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-run.md)
- 指南：[路径与挂载](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/paths-and-mounts.md) · [自动化与审批](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/automation-and-approval.md) · [链接转换与存量迁移](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/link-conversion-and-migration.md) · [字幕](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/subtitles.md) · [授权下载](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/authorized-downloads.md) · [AI 后端与 harness](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/ai-backends-and-harness.md) · [故障排查](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/troubleshooting.md)
- 参考：[CLI 命令](https://github.com/RoboQing/MediaAgent/blob/main/docs/reference/cli.md) · [能力与 MCP 工具](https://github.com/RoboQing/MediaAgent/blob/main/docs/reference/capabilities.md) · [配置](https://github.com/RoboQing/MediaAgent/blob/main/docs/reference/configuration.md) · [错误码](https://github.com/RoboQing/MediaAgent/blob/main/docs/reference/error-codes.md)

文档目前只有简体中文版。以上链接指向公开仓库 main 分支的文档；部署包中只附带本说明，不含 `docs/` 目录。

## 安全问题

请勿在公开 issue 中报告安全漏洞，报告方式见 [SECURITY.md](https://github.com/RoboQing/MediaAgent/blob/main/SECURITY.md)。

## 许可证

MediaAgent 自有代码采用 Apache License 2.0。版权声明见 [NOTICE](NOTICE)，许可条款见 [LICENSE](LICENSE)。集成服务及镜像内的第三方软件依各自条款提供。
