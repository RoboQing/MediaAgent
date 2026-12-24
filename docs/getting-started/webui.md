# 在 NAS 上启用 WebUI

[English](webui.en.md) · [用户手册](../README.md)

网页和后台服务要使用同一版本，共用 `config/config.toml`、`state/` 和 `private/`。已经运行过 v0.3.3 或更早版本，请先看[已有部署怎么试用](deploy.md#已有部署怎么试用)，为新版本准备独立的状态目录。

## 启动并创建管理员

1. 在部署目录启动常驻服务和网页服务。常驻服务负责处理整理任务。示例配置让网页服务在容器内监听 HTTP，Compose 默认将 NAS 的 8080 端口映射到容器的 8080 端口。

   ```sh
   docker compose up -d mediaagent web
   docker compose logs web | grep 'WebUI setup code'
   ```

2. 在局域网任一台电脑打开 `http://NAS的IP:8080`。例如，NAS 的 IP 是 `192.168.1.10`，就打开 `http://192.168.1.10:8080`。网络中已能解析的 `nas` 或 `diskstation.local` 也可以直接使用。
3. 在「创建管理员」页面填写用户名、至少 10 个字符的密码，以及日志中最近一次启动打印的一次性设置码。直接在终端运行 `mediaagent web` 时，可在该终端的输出中找到 `WebUI setup code`。创建管理员前重启网页服务会生成新码。
4. 创建成功后会自动登录，设置码随即失效。以后使用同一用户名和密码登录。普通会话最长有效 12 小时，勾选「记住我」可延长到 30 天。

只允许 NAS 本机访问时，将 `compose.yaml` 中网页服务的端口映射改为 `"127.0.0.1:8080:8080"`，再执行 `docker compose up -d mediaagent web`。

通过 NAS 的局域网地址登录时，表单会提示当前使用 HTTP。需要从外网访问时，请使用下面的 HTTPS 反向代理配置。

![局域网登录标题下方的 HTTP 连接提示](../images/guide/19-lan-http.png)

看到「无法通过 … 访问」时，先用原来可访问的内网地址登录，在「设置 → 账户与安全 → 访问地址」点「添加访问地址」，填写自己的域名和地址栏中显示的端口，保存后重新打开原网址。也可以在部署终端运行拒绝页给出的命令。两种方式都无需重启服务。

![未登记的示例主机名触发访问提示和对应的登记命令](../images/guide/20-host-refused.png)

网页默认按浏览器的 `Accept-Language` 选择中文或英文，找不到匹配时用中文。要为网页和命令行指定同一种语言，请到「设置 → 系统」修改。影片资料语言另行设置。[语言设置](../reference/configuration.md#ui)

## 外网访问

先在局域网内创建管理员，再将域名解析到反向代理的公网入口。下文以 `media.example.com` 和 NAS 内网地址 `192.168.1.10` 为例。浏览器通过 HTTPS 连接代理，代理通过 `http://192.168.1.10:8080` 连接 MediaAgent。将公网的 443 端口转发给代理，8080 端口仅供内网使用。代理应原样转发浏览器的 `Origin`。

选用下列一种代理。在「设置 → 账户与安全」中点击「添加访问地址」，填写域名，开启「通过 HTTPS 反向代理访问」，保存并按提示验证管理员密码。也可在 NAS 的部署目录执行以下命令。使用非默认 HTTPS 端口时，登记的域名须带上端口。设置立即生效，启用后请通过 HTTPS 域名登录，浏览器只会通过 HTTPS 发送会话 Cookie。

```sh
docker compose exec web mediaagent web allow-host media.example.com
docker compose exec web mediaagent config set web.https_reverse_proxy true
```

用 `mediaagent web hosts` 查看额外登记的地址，用 `mediaagent web disallow-host media.example.com` 移除域名。这些命令均可在网页容器内运行，也支持 `--json`。

### 群晖 DSM 反向代理

1. 在「控制面板 → 登录门户 → 高级 → 反向代理」新增规则。来源选择 HTTPS，主机名填 `media.example.com`，端口填 443。目的地选择 HTTP，主机名填 NAS 内网 IP，端口填 8080。
2. 在「自定义标题」保留原始 `Host`（`$http_host`），选择「创建 → WebSocket」。如有响应缓冲选项，关闭缓冲，以便聊天事件流（SSE）即时显示。[DSM 反向代理说明](https://kb.synology.com/zh-cn/DSM/help/DSM/AdminCenter/system_login_portal_advanced)
3. 在「控制面板 → 安全性 → 证书」新增证书，选择「从 Let's Encrypt 获取证书」，填写同一域名与邮箱。使用公网 HTTP 验证时，将公网 80 端口转发到 DSM。签发后，在「证书 → 设置」中为该反向代理域名分配证书。[DSM 证书说明](https://kb.synology.com/zh-cn/DSM/help/DSM/AdminCenter/connection_certificate)

在 MediaAgent 的 访问地址 中添加该域名，并打开 通过 HTTPS 反向代理访问。

### Nginx Proxy Manager

在「Proxy Hosts → Add Proxy Host」中将 Domain Names 填为 `media.example.com`，Scheme 选 `http`，Forward Hostname / IP 填 NAS 内网 IP，Forward Port 填 8080。保留浏览器的 `Host`，开启 Websockets Support，在 Advanced 填入 `proxy_buffering off;` 以实时转发 SSE。在 SSL 中选择或申请该域名的证书，开启 Force SSL 后保存。直接申请 Let's Encrypt 证书时，公网 80 端口也需转发到代理；只开放 443 时，请选用 DNS 验证或导入已有证书。使用非 443 的公网端口时，请使用较新的版本，旧版本可能去掉地址中的端口，导致无法登录。

在 MediaAgent 的 访问地址 中添加该域名，并打开 通过 HTTPS 反向代理访问。

### Lucky

在「Web 服务」新增规则，监听 443，启用 TLS 并配置域名证书。添加「反向代理」子规则，前端域名填 `media.example.com`，后端地址填 `http://192.168.1.10:8080`。保留原始请求的 `Host`。Lucky 默认支持 WebSocket，如有响应缓冲选项，请关闭缓冲以实时转发 SSE。[Lucky Web 服务说明](https://www.lucky666.cn/docs/modules/web/)

在 MediaAgent 的 访问地址 中添加该域名，并打开 通过 HTTPS 反向代理访问。

### Caddy

在 Caddyfile 中填写域名和 NAS 内网地址。Caddy 自动申请并续期证书，向 HTTP 后端保留原始 `Host`，并支持 WebSocket。`flush_interval -1` 让 SSE 事件立即转发。[Caddy 反向代理说明](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)

```caddyfile
media.example.com {
    reverse_proxy http://192.168.1.10:8080 {
        flush_interval -1
    }
}
```

在 MediaAgent 的 访问地址 中添加该域名，并打开 通过 HTTPS 反向代理访问。

### nginx

将以下配置放入 `http` 配置段，替换域名、证书和私钥路径，以及 NAS 内网 IP。配置保留浏览器的 `Host`，转发 WebSocket 升级请求，并关闭 SSE 响应缓冲。`client_max_body_size` 与 MediaAgent 的默认上传上限一致，修改上传上限时请一并调整。

```nginx
map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}

server {
    listen 443 ssl;
    server_name media.example.com;
    ssl_certificate     /etc/nginx/certs/fullchain.pem;
    ssl_certificate_key /etc/nginx/certs/privkey.pem;

    location / {
        proxy_pass http://192.168.1.10:8080;
        proxy_set_header Host $http_host;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_buffering off;
        client_max_body_size 64m;
    }
}
```

在 MediaAgent 的 访问地址 中添加该域名，并打开 通过 HTTPS 反向代理访问。

### 其他连接方式

**内置 TLS（高级）。** 如需由网页服务直接提供 HTTPS，在 `[web]` 中填写容器内可读的证书路径 `tls_certificate` 和私钥路径 `tls_key`，登记访问域名并重启网页服务。[网页监听配置](../reference/configuration.md#web)

**SSH 隧道。** 也可从运行浏览器的电脑连接 NAS。替换 SSH 用户名和 NAS 地址，保持 SSH 会话打开，再在这台电脑访问 `http://127.0.0.1:8080`。

```sh
ssh -N -L 127.0.0.1:8080:127.0.0.1:8080 nas-user@nas-host
```

## 登录后的六个入口

- **首页**先列出待处理的任务、提案和存储问题。从「修正识别」或「审阅方案」进入，核对同一批视频和字幕的去向，点「确认并整理」。想下次再做，先点「保存识别结果」。「最近完成」按任务创建时间从新到旧显示最多三个已核实的文件。存储恢复后，点「健康检查」中的「重新检查」。
- **整理**中的「待确认」列出失败任务、等待核对或批准的任务和提案。打开详情可以逐文件核对整理方案、补充信息并批准。「整理记录」可查任务、目标、配置变更和审计。
- **下载**按下载器实例分组。选择实例或下载源直接筛选。输入关键词或保存路径的一部分后点「搜索」。路径搜索不区分大小写。能根据现有路径映射确定下载源时，页面会列出源名。每条下载显示已整理、剩余和需核对的视频数，翻页时仍按整条下载统计。有剩余视频的下载会自动展开。点「修正识别」核对片名和季集，点「查看任务」审阅方案。展开「核对下载文件的位置」可查看路径和字幕，展开「关联的整理任务」可回看历次处理结果。
- **媒体库**可以搜索作品、检查链接并预览链接转换。同页还可打开字幕和暂存附件。
- **对话**可以新建、搜索、改名或删除会话，上传附件并查看本轮进度。任务和配置提案卡片上的「去处理」会打开相应的详情页。
- **设置**按媒体库、自动整理、下载器、Plex 和刮削、AI 助手、账户与安全及系统分组，每行显示当前状态。首次引导依次配置模型、媒体库、连接服务、审批方式。[首次配置](first-configuration.md)

在设置总览或任一设置页点「问 AI」，可以询问当前设置。从「去设置」进入时，助手会关注对应的字段或实例。每页的对话单独保留，关掉再打开或刷新页面后都能接着聊。从对话历史打开设置会话时，也只能讨论设置，不能上传附件或执行整理任务。

点「发送」只提问。需要修改时，说明想改什么，再点「生成修改提案」。请把登录信息和密钥填入提案的私密输入框，逐项核对后点「批准并测试」。测试成功才会保存。关闭对话可回到原表单，继续编辑未保存的内容。模型、账户和部署选项请按页面提示手动处理。

在设置页展开「修改历史」，或打开「整理 → 整理记录 → 配置变更」，可以按设置项对照「变更前」和「变更后」的值。凭据只显示当时的设置状态。「未设置」表示那一侧没有配置值，「未记录变更详情」表示旧记录缺少对照信息。展开「高级 · 配置字段」可查看对应的配置键。

启动容器、调整挂载、首次创建管理员时读取设置码以及忘记密码后重置，均从 NAS 或部署终端完成。可选 harness 的密钥在部署目录的 `.env` 中填写，设置页提供状态和说明。

## WebUI 与 CLI 对照

命令在部署容器内运行。将大写占位符换为实际 ID、路径或参数。在浏览器地址中的 `ID` 处填对应的任务或提案 ID。

| 任务 | WebUI 入口 | CLI 示例 |
|---|---|---|
| 查看待处理事项和最近完成的文件 | 首页（`#/workbench`） | `mediaagent overview`，脚本可用 `mediaagent --json overview` |
| 创建首位管理员 | 首次打开网页，填写设置码 | 仅网页账户需要此步骤 |
| 配置模型与用途 | 设置 → AI 助手 → 对话模型 → 测试并使用（`#/settings/models`） | `mediaagent models add main --preset deepseek --model MODEL`、`mediaagent config set intelligence.routing.chat main` |
| 配置存储 | 首次引导选择媒体库，`#/settings/storage` 管理下载目录 | `mediaagent config set library.path /data/media`、`mediaagent storage browse [PATH]`、`mediaagent storage` |
| 配置 qBittorrent、更换凭据 | 设置 → 下载器（`#/settings/downloader`） | `mediaagent services add qbittorrent nas1 --url http://qbittorrent:8080`、`mediaagent credentials set qbittorrent nas1 --field password` |
| 审批配置提案 | 整理 → 配置提案（`#/workbench/proposals/ID`） | `mediaagent call get_setup_proposal --args '{"proposal_id":"ID"}'`、`mediaagent call approve_setup --args '{"proposal_id":"ID"}'` |
| 选已完成的下载、建任务 | 下载（`#/workbench/browse/downloads`） | `mediaagent call list_downloads --args '{"instance":"nas1","state":"completed"}'`、`mediaagent notify nas1 HASH` |
| 单独整理剩余视频 | 下载 → 打开下载清单 → 单独整理 | 用 `mediaagent download-files nas1 HASH` 查看清单，核对后复制该视频下方带有 `--organize` 和 `--review-version` 的命令。[操作步骤](../guides/automation-and-approval.md#整理部分文件后继续处理) |
| 审阅、改映射、批准 | 整理 → 任务详情（`#/workbench/jobs/ID`） | 用 `mediaagent call get_job_status --args '{"job_id":"JOB","review":true}'` 取得 `review_version`。改映射时用 `mediaagent jobs resume JOB --mappings mappings.json --plan REVIEW_VERSION`。生成整理方案后用 `mediaagent show PLAN_ID` 审阅，再用 `mediaagent jobs resume JOB --approve --plan PLAN_ID` 批准 |
| 撤回已执行的整理方案 | 首页 → 查看整理记录 → 任务，在对应行点「撤回整理方案」并核对清单 | `mediaagent call preview_rollback --args '{"plan_id":"PLAN"}'`、`mediaagent rollback PLAN --digest DIGEST` |
| 搜索库、检查和转换链接 | 媒体库（`#/workbench/browse/library`） | `mediaagent call library_search`、`mediaagent check`、`mediaagent migrate --to symlink --target TARGET` |
| 字幕、附件 | 媒体库 → 字幕（`#/workbench/browse/subtitles`）或附件（`#/workbench/browse/attachments`） | `mediaagent call subtitle_inventory`、`mediaagent upload FILE`，检查与执行见[字幕指南](../guides/subtitles.md) |
| 提出目标、处理子提案 | 对话提出目标，整理中查看待决策项和关联目标 | `mediaagent goal 整理所选文件 --harness dsh --files refs.json --execution dry_run`、`mediaagent goals status ID`、`mediaagent goals approve ID PROPOSAL` |
| 查看历史和审计 | 首页 → 查看整理记录（`#/workbench/history`） | `mediaagent jobs list`、`mediaagent config history`、`mediaagent audit` |
| 查看模型用量与花费 | 设置 → AI 助手 → 花费（`#/settings/models`） | `mediaagent usage --by model` |
| 选择界面语言 | 设置 → 系统 | `mediaagent config set ui.language en`、`mediaagent config unset ui.language` |
| 检查手改出错的位置 | 首页顶部提示，设置 → 系统可重新校验 | `mediaagent config check` |
| 修改管理员密码 | 设置 → 账户与安全（`#/settings/account`） | 在交互终端运行 `mediaagent web reset-password` |

## 修改或重置密码

已登录时，从账户菜单选择“修改密码”。忘记密码时，在 NAS 的部署目录打开交互终端，执行以下命令并按提示输入两次新密码。

```sh
docker compose exec web mediaagent web reset-password
```

修改或重置后，所有浏览器会话都会失效。用原用户名和新密码重新登录即可。
