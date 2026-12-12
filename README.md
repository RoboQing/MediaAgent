# MediaAgent

MediaAgent 把下载完成的电影和剧集识别清楚，经你确认后以链接方式整理进媒体库，再交给 tinyMediaManager（TMM）刮削、让 Plex 入库。

![MediaAgent 设置总览，显示媒体库、自动整理和已连接的服务](docs/images/guide/13-settings.png)

[看图完成第一次整理](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-run.md)

```text
下载完成 → 识别 → 你确认 → 建链 → TMM 刮削 → Plex 入库
```

- **下载完成**：qBittorrent 通知或定期同步发现已完成的下载，也可以扫描指定的投递目录。
- **识别**：用文件名规则和 TMDB 核对作品与季集；规则拿不准时，可以交给你配置的 AI 模型复核整个合集，结果同样要经 TMDB 核验。
- **你确认**：每个文件放到哪里、和库里已有内容是否冲突、哪些还需要你决定，都在计划里列清楚，由你批准。
- **建链**：在媒体库中用符号链接或硬链接建出规范的目录结构，下载目录里的文件保持原样，可以继续做种。
- **TMM 刮削**：按已核实的 TMDB 编号刮削，并检查生成的元数据是否对得上。
- **Plex 入库**：刷新 Plex，并确认条目已按正确的路径收录。

登录后，「首页」显示服务状态和最近任务，「整理」用于逐文件审阅计划和处理提案。「下载」可以选择已完成的下载并创建整理任务，「媒体库」可以查找作品和转换链接。在「对话」中提出目标，在「设置」中验证模型与服务连接、更换凭据并查看用量。网页、CLI 和获准的配置提案共用一份 `config.toml`。[WebUI 与 CLI 对照](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/webui.md#webui-与-cli-对照)

## 安全承诺

- **先预演，再写入。** 从 v0.2.0 起，新任务在没有指定执行方式时默认只预演。获准的预演只检查计划，不建链接。所有写入权限默认关闭，默认的 `plan` 模式下写入媒体库要先经你批准。
- **媒体库文件的覆盖、替换和删除需要人工批准。** 自动整理只新建链接，并在缺少 NFO 的作品目录补写记录标题、年份和 TMDB 编号的种子 NFO，已有 NFO 不会被替换（[详见](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/automation-and-approval.md)）。迁移已有媒体库也需要你批准。暂存附件按保留期自动清理，请另存要长期保留的原件。
- **不改动源文件。** 默认（符号链接）部署中，下载目录在容器中只读挂载；改用硬链接时源文件与媒体库须在同一个可写挂载中，但 MediaAgent 仍只在媒体库目录中写入。回滚只撤销 MediaAgent 自己做的改动。
- **不要把凭据粘贴到聊天中。** 聊天消息原文会写入状态数据库，并发送给模型。在设置页或工作台的私密表单中录入，CLI 用户可用 `credentials set`，配置里只保存引用。模型和 MCP 客户端不能批准任务或提案；自动执行只在你配置的 `managed` 或 `autonomous` 策略下发生。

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
   mkdir -p config
   cp config.example.toml config/config.toml
   cp .env.example .env
   mkdir -p state private
   chmod 700 private
   ```

3. 编辑 `compose.yaml`，将下载源和媒体库挂载到容器，移除用不到的示例绑定。在 `.env` 填写运行 UID/GID。把配置、状态和私密目录交给这个用户，确认媒体库可写。如果使用挂载标记，先在实际存储上创建标记文件。[群晖与 Unraid 部署](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/nas-docker.md)

4. 以下命令使用默认的 UID/GID，请按实际值替换。启动后在 `web` 容器日志中读取首次创建管理员所需的设置码。

   ```sh
   sudo chown 1000:1000 config config/config.toml state private
   docker compose --profile web up -d
   docker compose logs web
   ```

5. 按 [WebUI 入门](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/webui.md) 在局域网任一台电脑打开 `http://NAS的IP:8080` 创建管理员。完成四步引导后，先用一个已完成的下载演练，审阅整理方案和冲突，再决定是否开放写入。在连接下载器前，可先关闭自动同步，只处理你选择的种子。

只使用 CLI 时，运行 `docker compose up -d`，在容器内完成[首次配置](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-configuration.md)和[命令行首次整理](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-run-cli.md)。交给自己的 AI 工具协助时，让它先阅读部署包的 `AGENTS.md`。

## 常用命令

Compose 部署请在容器内运行 CLI，例如 `docker compose exec mediaagent mediaagent config check`。宿主机安装的 CLI 会从不同目录解析相对路径，可能打开另一份状态库或媒体库，因此不支持用它直接操作部署中的 `config/config.toml`。

| 命令 | 作用 |
|---|---|
| `mediaagent notify nas1 种子哈希` | 为 qBittorrent 中一个已完成的下载创建整理任务 |
| `mediaagent jobs pending` | 列出等待批准（`NEEDS_APPROVAL`）或需要补充信息（`NEEDS_INPUT`）的任务 |
| `mediaagent show 计划ID` | 查看计划：每个文件的去向、冲突和待确认项 |
| `mediaagent jobs resume 任务ID --approve --plan 计划ID` | 批准 `NEEDS_APPROVAL` 任务 |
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

从 v0.2 的单文件挂载升级时，先停服并备份部署目录，执行 `mkdir config && mv config.toml config/`，使用新版 Compose 并给运行用户配置目录的写权限。首次可写启动会将旧版已批准的设置迁入文件。保留原挂载时服务仍可运行，配置为只读。
