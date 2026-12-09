# 更新日志

## v0.3.0

### WebUI

- 登录页提示忘记密码时如何在容器终端重置。
- 首次登录后可按引导配置模型、存储、服务及自动化权限。在「对话」管理会话、上传附件，点任务或提案的「去处理」进入工作台。
- 「工作台」集中显示待处理、任务进度、历史与审计。审阅逐文件计划后可改映射、批准或取消。批量批准前会列出所选任务中按 `apply` 执行的任务数，撤回前可查看文件清单。
- 「工作台 → 浏览」可从已完成的下载建整理任务、搜索媒体库和转换链接、匹配并执行字幕计划、检查及移除暂存附件。
- 「设置」可管理模型预设、用途路由、服务连接、存储、整理规则和权限。用量页按天、模型或用途查看 token 和估算费用，可覆盖单价并关闭联网拉价。

### CLI 与配置

- 网页保存、CLI 的 `config set`、`config unset` 和获准的配置提案共用一个设置服务，保留 TOML 注释。`config show` 查看生效设置，`config check` 定位手改错误，`config history` 和 `config revert` 查看与撤回变更。
- 新增模型和服务可以用 `models add` 和 `services add`，密钥由隐藏提示读取。`models list` 取模型列表，`models test` 测试工具调用，`credentials set` 验证并更换凭据。
- 可用 `sessions list` 管理聊天会话，`audit` 查审计，`usage` 查费用。整理审批支持用 `--plan` 指定审阅过的计划，撤回可用 `--digest` 绑定预览清单。部署包附供 AI 工具读取的 `AGENTS.md`。
- 加全局参数 `--json` 时，CLI 的结果和错误各输出一行 JSON，参数错误也返回 `invalid_arguments`。不加时输出不变。
- 动画识别可选 AniDB 加密查询，为有歧义的单个视频提供识别依据。需要配置账号和个人 UDP API 密钥。[识别与核验](docs/concepts/recognition.md)

### 安全变更

- 在设置页直接修改高风险权限、服务地址、存储根或凭据，需要近期管理员密码确认。管理员在工作台批准只改存储根的提案时，服务核验目录，无需再次确认密码。涉及 `confirm` 层的键时仍需近期密码确认。`[web] locked` 可以锁定指定键。复用凭据连接新端点时需明确确认最终地址。
- 私密文件的状态查询、读取和审批均检查文件身份，拒绝符号链接和非普通文件。为带指纹的新提案录入凭据、批准或撤回时，会核对服务配置和端点。v0.2 旧提案没有端点指纹，沿用原有检查。
- 网页批准时核对已审阅的计划 ID。计划变化后需重新审阅。本地管理员用 CLI 批准时，传 `--plan` 可绑定已审阅的版本，省略时批准任务当前的计划。预演任务获准后仍不写库。撤回按预览摘要确认，并在逐项删除前检查文件身份。

### 从 v0.2.x 升级

1. 在原部署目录停止所有共用状态目录的容器。先备份 `config.toml`、`.env`、`compose.yaml`、`state/` 和 `private/`，保留文件权限。把新部署包校验并解压到另一个目录。
2. 在原部署目录运行 `mkdir config && mv config.toml config/`。核对 `config/` 和 `config/config.toml` 的属主和组。例如运行 `sudo chown 1000:1000 config config/config.toml`，将 `1000:1000` 换成容器的实际 UID/GID，并确保该用户可写配置目录。保留原来的状态库、凭据、下载和媒体库路径。
3. 更新 `compose.yaml`，采用新包的镜像摘要。将所有服务原来的单文件绑定改为可写目录 `./config:/config/settings`。保留原项目名、其他挂载、端口和 profiles。用 `docker compose config --quiet` 检查后，运行 `docker compose pull`，按原有 profiles 运行 `docker compose up -d`。
4. 首次使用可写目录启动时，服务将原文件备份到 `state/config.toml.v0.2.bak`，把 v0.2 已批准且仍生效的提案写入 `config/config.toml`。只有逐项比对的生效值一致时才完成迁移并记录历史，旧数据保留。发现差异时中止迁移，保持只读并报告原因。迁移成功后保留上述备份。迁移失败且没有待恢复事务时，备份改名为 `state/config.toml.v0.2.failed.bak`。按提示核对原配置与相应备份后再重试。
5. 在工作台检查配置提示、存储状态和配置历史，或在容器中运行 `mediaagent config check` 和 `mediaagent config history`。仍使用旧挂载时继续读取 v0.2 的覆盖值；若另一个容器已迁移，旧挂载会报错，请统一挂载并重建容器。

### 已知限制

- 外部程序仍可能恰好在撤回检查文件身份之后、删除之前替换同一路径。这个窗口从 v0.2 起就存在。撤回期间暂停会改动同一批文件的其他程序。
- 费用为估算，缺单价或用量时只累计已知部分。没有预算和超支自动停用。harness 的费用在外部工具查看。智谱需手填模型 ID。
- 文件编辑器与设置服务并发保存时，最后一次指纹核对到替换文件之间仍有窗口。若手改被覆盖，可检查 `state/config-backups/` 和编辑器历史。即使只是把默认值显式写入，排队的计划也可能需要重新生成。部分设置（如 `tmdb.include_adult`）不参与策略版本比较。
- 共用状态卷的容器应一起升级。混用新旧挂载时，计划核验缓存与账户写入仍有竞态。Compose 部署请在容器内操作 CLI。
- 私密目录依赖宿主机权限保护。有权在主机替换整个私密目录的用户也能读取凭据。写入已经确认并替换 TOML 后若发生中断，恢复时仍可能在原确认失效后补交数据库记录。
- 正在执行的一轮聊天可能继续使用轮换前的密钥。模型服务商也可能在返回内容中回显它收到的密钥。更换环境变量里的凭据后，引导无法辨别变量值的变化，请在服务页重新测试连接。
- 待处理提案很多时，分页查询仍有开销。定时扫描间隔上限为 366 天。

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
