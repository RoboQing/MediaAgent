# 更新日志

## v0.2.1

这是一个安全修复版本，建议所有 v0.2.0 用户升级。`config.toml` 和 `.env` 无需修改。

**从 v0.2.0 升级：**

1. 在原部署目录停服，备份 `state` 和 `private`（以及自定义的 Compose 文件）。
2. 下载并校验 `MediaAgent-deploy-v0.2.1.tar.gz`，解压到单独目录。
3. 新版 `compose.yaml` 只更新了镜像摘要。把新文件中各服务的 `image:` 行替换到你的 `compose.yaml`，或像 v0.2.0 升级步骤第 3 步那样把自定义内容合入新文件。
4. 沿用原来的项目名、`-f` 文件和 profiles，运行 `docker compose pull`，再运行 `docker compose up -d`。

从 v0.1.0 直接升级时，请按下文 v0.2.0 的升级步骤操作，下载的部署包换成 v0.2.1 版。

### 安全修复

- **WebUI 不再能在批准前覆盖正在使用的凭据。** v0.2.0 中，对同一地址的服务发起配置提案（例如只改分类）后，在聊天凭据卡片中填写的值会立即替换线上的密码或令牌，批准时的验证拦不住错误的值，回滚也恢复不了旧值。现在 WebUI 只能写入提案新分配的凭据文件；同一字段在提案待批准期间可以重新填写，其他已有凭据需要新建提案才能更换。
- 每个需要新凭据的提案都使用从未用过的新引用名，服务迁走后再迁回原地址也不会复用旧文件。
- 终端 `private-input` 与 WebUI 录入、提案批准使用同一把锁，批准过程中录入会返回 `busy`，稍后重试即可。
- 凭据中包含换行等控制字符时，在发出请求前直接报错，错误信息不再带出凭据原文。

### 改进

- 镜像同时提供 amd64 和 arm64 版本，ARM 架构的 NAS 和运行 64 位 Linux 的树莓派可以直接使用部署包。
- 新增 `propose_credential_rotation`：在聊天中说明要更换 qBittorrent、TMM 或 Plex 的凭据，助手会提出更换申请，MCP 和 CLI（`mediaagent call`）也可以直接调用。批准时先用新凭据验证连接，成功后才切换；回滚恢复原来的凭据。
- 对 `config.toml` 中配置的服务只修改分类等公开设置时，沿用原有的凭据来源（`*_env` 或 `*_file`）和 `url_env`，不再要求重新填写凭据。地址比较不区分主机名大小写，也忽略默认端口和末尾的 `/`。
- 聊天中的凭据卡片只显示仍需填写的字段，页面重新获得焦点或提交失败后自动刷新状态。

### 已知限制

- 网页上暂时无法批准提案，也没有单独更换凭据的入口；批准仍需运行 `mediaagent call approve_setup`。完整的网页设置与审批将在 v0.3.0 提供。

## v0.2.0

### 重要变更（升级前必读）

从 v0.1.0 升级时，请先停服备份，在 worker 启动前核对原数据库、存储挂载和旧任务。具体命令见[升级步骤](#升级步骤)。

- **启动前保存要长期保留的附件。** 旧版暂存的字幕也计入 `state/subtitle-uploads/` 的总额度。默认单文件上限 64 MiB、总量 1 GiB，超过 30 天的附件按修改时间清理。升级后的第一轮就可能清理，`consult` 模式也会运行清理。启动前请另存原件，按需调整 `[uploads]`。仍被可继续的任务、待执行字幕计划、未结束的 harness 目标或近期活跃聊天引用的附件会保留。近期活跃的旧聊天若调用过附件工具却未记录输入，会暂缓清理。
- **新建整理任务默认预演。** 任务、匹配的触发规则和生效的 `[automation]` 都省略 `execution` 时，新任务使用 `dry_run`。旧任务沿用已保存的 `body.task_policy`。缺少该字段的旧任务先取生效的 `[automation].execution`，该值也缺省时才按 `apply` 处理。
- **要沿用批准后建链的行为，先查生效配置。** 按升级步骤运行 `mediaagent call setup_status`。已批准的自动化提案会覆盖 TOML 同名键。若需默认实跑，在已有的 `[automation]` 段设置 `execution = "apply"`。新增或修改生效的 `execution` 后，旧建链计划或排队的授权下载可能报 `policy_changed`。请按当前配置重新生成计划。下载请求按实例和种子哈希去重，重复提交会返回原任务；确认原授权仍适用并恢复原策略后，可以重试失败的请求。
- **检查脚本的自动执行权限。** 在 `managed`、`autonomous` 模式下，普通或 harness 目标的最终策略为 `auto` + `apply` 且不同于该触发器的有效默认策略时，需要 `[permissions]` 中的 `auto_execute_tasks = true`。默认已是这组策略时无需覆盖权限。`plan` 模式允许提交这类目标，实际整理仍等人工批准。
- **整理预演的范围。** 直接调用 `submit_downloads` 现在会在提交时保存后续整理策略。即使整理选了 `dry_run`，授权下载仍可能向 qBittorrent 添加种子。
- **迁移字幕上传脚本。** `attach-subtitle` 已弃用，仍校验字幕后缀并拒绝空文件。`mediaagent upload` 支持文件或 `--stdin`，可暂存空文件和其他后缀，成功时同样返回 `root` 和 `path`。将引用用于字幕计划时仍要通过字幕校验。

#### 脚本和集成需要注意

- 解析 CLI/MCP JSON 时请允许新增字段。完整任务对象新增 `updated`，旧记录缺值时返回 `created` 的值。`storage` / `storage_status` 的每个根保留 `online`，并新增 `status`（`online`、`offline`、`not_configured`）。
- `get_setup_proposal` 和 `list_setup_proposals` 返回的每个提案新增 `credentials` 数组，每项含 `field`、`reference`、`provided`。`propose_service` 创建提案时仍返回原格式。
- 首次打开 v0.1.0 数据库时自动增加 `web_admin`、`web_sessions` 两张表，以及可空的 `jobs.updated` 和 `audit.interface` 两列。历史审计行的 `interface` 为 `NULL`，`PRAGMA user_version` 仍为 2。
- `attach-subtitle` 暂存失败时，stderr 的弃用提示之后才是错误 JSON，请解析最后一行。单文件或暂存区总额度超限均返回 `upload_too_large`（v0.1.0 单文件超限为 `invalid_subtitle`）。
- Web 登录凭据或设置码错误返回 `authentication`（401），改密时当前密码错误返回 `invalid_password`（403），登录或首次设置尝试过频返回 `rate_limited`（429）。资源目录返回非对象，或 `search_resources` 收到的 `items` 缺失、不是列表或含非对象项时，返回 `remote_error`。
- 直接导入 Python 服务类的脚本请改用 `from mediaagent.app.service import Service`。已有 CLI 命令和参数、MCP 工具名和参数、配置键均保留。

### 升级步骤

1. 进入 NAS 上的原部署目录。下文所有 Compose 命令都要沿用原项目名（包括原来的 `-p`）、`-f` 文件及其顺序和 `--env-file`。先运行 `docker compose --profile '*' ps`，确认列出的是原来的容器，再停服备份。

   以下示例使用默认目录。请把自定义 Compose 覆盖文件、环境文件和证书加入归档清单。配置、状态或凭据使用其他路径或符号链接时，备份其实际内容。停服后，确认原数据库的其他写入方也已停止。

   ```sh
   (
     set -eu
     docker compose --profile '*' stop
     backup_dir=$(mktemp -d ../MediaAgent-v0.1.0-backup.XXXXXX)
     set -- state private config.toml .env compose.yaml
     if [ -d tls ]; then set -- "$@" tls; fi
     test -s state/mediaagent.sqlite3
     tar -czf "$backup_dir/deployment.tar.gz" "$@"
     tar -tzf "$backup_dir/deployment.tar.gz" >/dev/null
     tar -tzf "$backup_dir/deployment.tar.gz" state/mediaagent.sqlite3
     printf '备份成功：%s\n' "$backup_dir/deployment.tar.gz"
   )
   ```

   任一命令失败即停止升级。只在看到“备份成功”、核对归档含原数据库及所需配置和凭据后继续。

2. 从[本版 Release](https://github.com/RoboQing/MediaAgent/releases/tag/v0.2.0)下载 `MediaAgent-deploy-v0.2.0.tar.gz` 和同名的 `.sha256` 文件，放在原部署目录。先校验，再解压到单独目录。

   ```sh
   bundle_dir=$(mktemp -d) &&
     sha256sum -c MediaAgent-deploy-v0.2.0.tar.gz.sha256 &&
     tar -xzf MediaAgent-deploy-v0.2.0.tar.gz -C "$bundle_dir"
   ```

3. 校验和解压成功后，把新版部署文件复制到原部署目录。对照备份，把自定义挂载、读写权限、网络和端口合并到新版 `compose.yaml`，检查所有启用的服务都指向原来的目录。保留新版各服务的镜像摘要。

   ```sh
   cp "$bundle_dir/MediaAgent/compose.yaml" "$bundle_dir/MediaAgent/config.example.toml" .
   ```

   保留原 `.env` 和 `config.toml`。对照新版 `config.example.toml` 核对 `[automation]` 的执行方式以及要使用的 `[web]` 设置。若保留示例的默认端口映射，将示例的整个 `[web]` 段合入配置后再启用网页。按需设置 `[uploads]` 的 `max_file_bytes`、`max_total_bytes` 和 `retention_days`。

4. 保持常驻服务停止，沿用原 profiles 检查配置并拉取镜像。下面的一次性容器先检查原数据库是否存在，再打开它。若使用自定义状态或凭据目录，请将示例路径替换为原部署在容器内的实际路径。

   ```sh
   (
     set -eu
     docker compose config --quiet
     docker compose pull
     docker compose run --rm --no-deps --entrypoint sh mediaagent -ec \
       'test -s /config/state/mediaagent.sqlite3 && test -w /config/state && test -w /run/mediaagent-secrets'
     docker compose run --rm --no-deps mediaagent storage
     docker compose run --rm --no-deps mediaagent call setup_status
     docker compose run --rm --no-deps mediaagent jobs list --limit 100 --offset 0
   )
   ```

   - 对照原部署核对数据库、源目录、媒体库及挂载标记。空的状态目录会让应用新建数据库。`storage` 即使发现离线目录也能正常退出，请逐项确认预期的根都存在，且 `online` 为 `true`。
   - 查看 `setup_status` 返回的生效自动化策略和权限。用熟悉的任务 ID 核对历史记录，检查未结束任务的 `body.task_policy`。超过 100 条时，将 `jobs list` 的 `--offset` 依次改为 100、200 等继续查看。
   - 确认旧任务可以继续执行，并已备份要保留的附件、核对 `[uploads]` 保留期。启动后的第一轮就可能同步下载、推进旧的 `apply` 任务并清理到期附件。

5. 以上核对全部通过后，用原部署的 profiles 恢复服务。

   ```sh
   docker compose up -d
   ```

   可选：启用 WebUI，读取最近一次启动日志中的设置码。在 NAS 本机打开 `http://127.0.0.1:8080`。从其他电脑访问时，先按 [WebUI 入门](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/getting-started/webui.md)建立 SSH 隧道，再在该电脑打开同一地址。确认管理员已创建后再启用 HTTPS 反向代理。

   ```sh
   docker compose --profile web up -d web
   docker compose logs web
   ```

6. 用新任务验证预演。选择一个能识别、尚未入库的视频，按[第一次整理](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/getting-started/first-run.md)将其 `root` 和 `path` 存成非空清单。使用新文件名（下例为 `state/upgrade-preview.json`），保留原有清单。以下命令需要允许创建任务的模式，`dry_run` 只约束本次验证任务。

   ```sh
   docker compose exec mediaagent mediaagent goal organize_and_scrape --files /config/state/upgrade-preview.json --approval auto --execution dry_run
   ```

   将 `JOB_ID` 换成新任务的 ID。等待处理并运行以下命令，确认状态为 `DRY_RUN`。

   ```sh
   docker compose exec mediaagent mediaagent jobs status JOB_ID
   ```

   若为 `NEEDS_INPUT`，先看 `error` 或 `decision`。若视频与库中内容冲突，请换一个尚未入库的视频重新预演。若需要人工映射，准备好映射文件后运行：

   ```sh
   docker compose exec mediaagent mediaagent jobs resume JOB_ID --mappings /config/state/mappings.json
   ```

   手工补映射后，即使原先选择自动批准，也可能进入 `NEEDS_APPROVAL`。此时核对计划和 `body.task_policy.execution`，确认是本次 `dry_run` 任务后再批准，检查返回状态为 `DRY_RUN`。

   ```sh
   docker compose exec mediaagent mediaagent jobs resume JOB_ID --approve
   ```

### 新功能

- **WebUI。** 启用 Compose 的 `web` profile 后，从 NAS 本机或 SSH 隧道按页面提示创建管理员，以用户名和密码登录。“概览”显示执行策略、最近任务、服务连接和存储空间。“AI 助手”支持上传附件、实时查看工具进度和断线后续接进度。配置提案需要密码或令牌时，在专用凭据卡片录入，凭据值直接写入私有目录。服务配置仍需编辑 `config.toml`。“设置”页目前提供配置指南，网页设置向导和其他业务页面将在后续版本开放。
- **CLI 与配置。** `mediaagent web` 启动网页服务，`mediaagent web reset-password` 在交互终端重置管理员密码，`mediaagent upload` 暂存通用附件，供聊天、harness 目标或字幕计划按引用使用。`[web]` 设置监听地址、端口、允许的主机和 TLS，`[uploads]` 设置附件大小、总量和保留期。
- **普通 MCP 新增 4 个只读工具。** `list_downloads` 列出下载器中的种子及关联任务，`list_setup_proposals` 列出配置提案及状态，`list_goals` 列出 harness 目标及待决事项数，`inspect_uploads` 检查附件内容、预览文本或列出压缩包成员。
- **聊天助手和目标 MCP。** 聊天助手新增 `list_downloads`、`suggest_mounts`、`inspect_uploads`，并可用已有的 `get_setup_proposal` 查看配置提案。已认证的目标 MCP 会话也可调用 `inspect_uploads` 和 `get_setup_proposal`。
- **本地 operator 和 Web 接口。** 两者均可用 `start_chat` 开始后台对话、用 `get_chat_turn` 读取进度与回复、用 `web_overview` 查看概览、用 `approve_jobs` 逐项批准任务。这四项能力仅向这两个接口开放。`run_worker_once` 仅供本地 operator 运行一轮后台调度。[能力与 MCP 工具](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/reference/capabilities.md)
- **审计。** 能力调用产生的审计记录标明接口（CLI、MCP、Web、聊天、识别或目标会话）。Web 账户操作的审计接口统一记为 `web`，包括从 CLI 执行的 `web reset-password`。提交提案返回对象 ID 时，记录可关联到该对象。历史记录仍可读取。

### 改进与修复

- **任务与审批。** 批量审批会重新核对每项任务是否仍待审批，单项读写失败也会继续处理其余任务。
- **挂载建议。** `suggest_mounts` 挑选媒体库样本时可使用指向授权存储的符号链接。它生成的 Compose 建议将源目录标为只读、媒体库设为可写，并转义路径中的 `$`。硬链接需要共享可写挂载时，会提示人工核对。

### 安全

- WebUI 对管理员密码使用带随机盐的 scrypt 哈希。首次设置码只在尚无管理员时生成，写入服务启动日志，创建账户后失效。是否需要输入设置码取决于服务看到的直连地址，回环连接可免填。登录尝试按来源地址限速，修改或重置密码会注销所有会话。
- Compose 默认只将 WebUI 端口发布到宿主机的 `127.0.0.1:8080`。服务校验 `Host`，非 GET 请求还校验 `Origin` 和 CSRF 令牌。内容安全策略（CSP）限制资源来源为本站并禁止页面被嵌入。
- 新增[安全政策](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/SECURITY.md)，说明支持的版本和私下报告漏洞的方式。

### 文档

[中文文档首页](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/README.md)收录了从部署到第一次整理的操作步骤，以及路径挂载、自动化与审批、链接迁移、字幕、授权下载和故障排查指南。可按需查阅 [CLI 命令](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/reference/cli.md)、[能力与 MCP 工具](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/reference/capabilities.md)、[配置键](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/reference/configuration.md)和[错误码](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/reference/error-codes.md)。

## v0.1.0

首个公开版本。
