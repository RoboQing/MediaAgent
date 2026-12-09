# 在 NAS 上启用 WebUI

WebUI 与常驻服务共用 `config/config.toml`、`state/` 和 `private/`。已有 Compose 部署可以使用原来的配置、任务和凭据。从 v0.1.0 升级时，先完成[升级步骤](../../CHANGELOG.md#升级步骤)中的停服备份和挂载核对。

## 启动并创建管理员

1. 在部署目录打开 `config/config.toml`。如果从 v0.1.0 升级且尚无 `[web]` 段，加入部署示例中的设置。保持 Compose 的端口映射为 `127.0.0.1:8080:8080`。下面的 `allow_insecure_http = true` 允许服务在容器内监听 HTTP。从其他电脑访问请使用 SSH 隧道或 HTTPS。

   ```toml
   [web]
   bind = "0.0.0.0"
   port = 8080
   allow_insecure_http = true
   ```

2. 只启动 `web` 服务，首次创建管理员前保持反向代理关闭。从日志中找到最近一次启动打印的 `WebUI setup code`。尚未创建管理员时，重启网页服务会生成新码。

   ```sh
   docker compose --profile web up -d web
   docker compose logs web
   ```

3. 在 NAS 本机打开 `http://127.0.0.1:8080`。若浏览器在另一台电脑上，首次设置只通过下方 SSH 隧道连接。在“创建管理员”页设置用户名和至少 10 个字符的密码，页面显示设置码字段时填入日志中的码。是否需要设置码取决于服务看到的直连地址。Docker 端口转发可能使本机访问也需要设置码，来自回环地址的代理连接则可能免填。
4. 创建成功后会自动登录，设置码随即失效。以后使用同一用户名和密码登录。普通会话在服务端最长有效 12 小时，勾选“记住我”可延长到 30 天。

## 从另一台电脑访问

**SSH 隧道。** 在运行浏览器的电脑上执行以下命令，将 `nas-user@nas-host` 换成你的 SSH 用户名和 NAS 地址。保持 SSH 会话打开，在这台电脑的浏览器访问 `http://127.0.0.1:8080`。

```sh
ssh -N -L 127.0.0.1:8080:127.0.0.1:8080 nas-user@nas-host
```

**HTTPS 反向代理。** 确认管理员已创建后，再配置 `allowed_hosts` 并启用 NAS 上的反向代理。为访问域名配置 HTTPS 和证书，让代理转发到 `http://127.0.0.1:8080`。保留浏览器的 `Host` 和 `Origin`，关闭聊天事件流（SSE）的响应缓冲。服务按实际收到的请求判断主机和协议，忽略 `X-Forwarded-*`。若代理到后端使用 HTTP，请在 HTTPS 代理上为会话 Cookie 添加 `Secure` 标记。

在已有的 `[web]` 段加入浏览器实际使用的主机名，非默认端口也要写上。以下示例同时允许本机隧道和代理域名，请替换示例域名。保存后在部署目录执行 `docker compose restart web`，再从浏览器访问代理的 HTTPS 地址。

```toml
allowed_hosts = ["127.0.0.1:8080", "media.example.com"]
```

## 登录后的三个入口

- **对话**可以新建、搜索、改名或删除会话，上传附件并查看本轮进度。任务和配置提案卡片上的「去处理」会打开工作台详情页。
- **工作台**顶部显示存储、服务、配置文件状态，以及今日和本月的估算费用。「待处理」按任务和提案分组，「进行中和历史」可查任务、目标、配置变更和审计。「浏览」用于操作下载、媒体库、字幕和暂存附件。
- **设置**负责模型、服务连接、存储与路径、整理规则、自动化与权限、上传、目标执行引擎、用量与费用、账户与安全及关于。首次引导依次配置模型、存储、服务、自动化与权限。[首次配置](first-configuration.md)

启动容器、调整挂载、远程首次访问时读取设置码以及忘记密码后重置，均从 NAS 或部署终端完成。可选 harness 的密钥在部署目录的 `.env` 中填写，设置页提供状态和说明。

## WebUI 与 CLI 对照

命令在部署容器内运行。将大写占位符换为实际 ID、路径或参数。在浏览器地址中的 `ID` 处填对应的任务或提案 ID。

| 任务 | WebUI 入口 | CLI 示例 |
|---|---|---|
| 创建首位管理员 | 首次打开网页，本机直连或填写设置码 | 仅网页账户需要此步骤 |
| 配置模型与用途 | 设置 → 模型（`#/settings/models`） | `mediaagent models add main --preset deepseek --model MODEL`、`mediaagent config set intelligence.routing.chat main` |
| 配置存储 | 首次引导或 `#/settings/storage` | `mediaagent config set library.path /srv/storage/library`、`mediaagent storage` |
| 配置服务、更换凭据 | 设置 → 服务连接（`#/settings/services`） | `mediaagent services add qbittorrent nas1 --url http://qbittorrent:8080`、`mediaagent credentials set qbittorrent nas1 --field password` |
| 审批配置提案 | 待处理 → 配置提案（`#/workbench/proposals/ID`） | `mediaagent call get_setup_proposal --args '{"proposal_id":"ID"}'`、`mediaagent call approve_setup --args '{"proposal_id":"ID"}'` |
| 选已完成的下载、建任务 | 工作台 → 浏览 → 下载（`#/workbench/browse/downloads`） | `mediaagent call list_downloads --args '{"instance":"nas1","state":"completed"}'`、`mediaagent notify nas1 HASH` |
| 审阅、改映射、批准 | 待处理 → 任务详情（`#/workbench/jobs/ID`） | 用 `mediaagent call get_job_status --args '{"job_id":"JOB","review":true}'` 取得 `review_version`。改映射时用 `mediaagent jobs resume JOB --mappings mappings.json --plan REVIEW_VERSION`。生成计划后用 `mediaagent show PLAN_ID` 审阅，再用 `mediaagent jobs resume JOB --approve --plan PLAN_ID` 批准 |
| 撤回已执行的计划 | 工作台 → 进行中和历史 → 任务，在对应行点「撤回整理计划」并核对清单 | `mediaagent call preview_rollback --args '{"plan_id":"PLAN"}'`、`mediaagent rollback PLAN --digest DIGEST` |
| 搜索库、检查和转换链接 | 工作台 → 浏览 → 媒体库（`#/workbench/browse/library`） | `mediaagent call library_search`、`mediaagent check`、`mediaagent migrate --to symlink --target TARGET` |
| 字幕、附件 | 工作台 → 浏览 → 字幕（`#/workbench/browse/subtitles`）或附件（`#/workbench/browse/attachments`） | `mediaagent call subtitle_inventory`、`mediaagent upload FILE`，检查与执行见[字幕指南](../guides/subtitles.md) |
| 提出目标、处理子提案 | 对话提出目标，工作台查看目标详情和待决策项 | `mediaagent goal 整理所选文件 --harness dsh --files refs.json --execution dry_run`、`mediaagent goals status ID`、`mediaagent goals approve ID PROPOSAL` |
| 查看历史和审计 | 工作台 → 进行中和历史（`#/workbench/history`） | `mediaagent jobs list`、`mediaagent config history`、`mediaagent audit` |
| 查看用量与费用 | 设置 → 用量与费用（`#/settings/usage`） | `mediaagent usage --by model` |
| 检查手改出错的位置 | 工作台顶部提示，设置 → 关于可重新校验 | `mediaagent config check` |
| 修改管理员密码 | 设置 → 账户与安全（`#/settings/account`） | 在交互终端运行 `mediaagent web reset-password` |

## 修改或重置密码

已登录时，从账户菜单选择“修改密码”。忘记密码时，在 NAS 的部署目录打开交互终端，执行以下命令并按提示输入两次新密码。

```sh
docker compose exec web mediaagent web reset-password
```

修改或重置后，所有浏览器会话都会失效。用原用户名和新密码重新登录即可。
