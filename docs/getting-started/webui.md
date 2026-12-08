# 在 NAS 上启用 WebUI

WebUI 与常驻服务共用 `config.toml`、`state/` 和 `private/`。已有 Compose 部署可以使用原来的配置、任务和凭据。从 v0.1.0 升级时，先完成[升级步骤](../../CHANGELOG.md#升级步骤)中的停服备份和挂载核对。

## 启动并创建管理员

1. 在部署目录打开 `config.toml`。如果从 v0.1.0 升级且尚无 `[web]` 段，加入部署示例中的设置。保持 Compose 的端口映射为 `127.0.0.1:8080:8080`。下面的 `allow_insecure_http = true` 允许服务在容器内监听 HTTP。从其他电脑访问请使用 SSH 隧道或 HTTPS。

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

## 登录后可以做什么

- **概览**显示当前自动化策略、存储是否在线、可用空间、集成连接状态和最近任务。
- **AI 助手**使用已配置的聊天模型。发送消息后可实时查看工具调用、进度和回复；用“添加附件”提交要检查的文件。配置提案缺少凭据时，在“提案凭据”卡片的密码框录入。值直接存入 `private/`，聊天消息原文则会保存并发给模型。模型配置见[首次配置](first-configuration.md)。
- **设置**页提供[首次配置](first-configuration.md)和[模型后端配置](../guides/ai-backends-and-harness.md)指南。网页设置向导将在后续版本开放，目前请编辑 `config.toml` 配置服务。
- 下载、审批、任务、字幕、媒体库和目标页面将在后续版本开放。当前可通过 [CLI 命令](../reference/cli.md)完成这些操作。

## 修改或重置密码

已登录时，从账户菜单选择“修改密码”。忘记密码时，在 NAS 的部署目录打开交互终端，执行以下命令并按提示输入两次新密码。

```sh
docker compose exec web mediaagent web reset-password
```

修改或重置后，所有浏览器会话都会失效。用原用户名和新密码重新登录即可。
