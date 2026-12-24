# AI 后端与 harness

[English](ai-backends-and-harness.en.md) · [用户手册](../README.md)

MediaAgent 自己负责识别、路径、策略和执行。模型只在三个地方参与，而且只能读取资料和提出建议：

- **识别后端**：文件名规则无法确认身份时，复核整个合集并给出映射（见 [识别与核验](../concepts/recognition.md)）。
- **聊天**：`mediaagent chat`，帮你查资料、生成配置提案、提交整理预演或字幕计划。
- **harness 目标**：把一个高层目标交给独立容器中的 DeepSeek harness（DSH）、Codex 或 Claude Code，由它查证后提出子任务。

此外，任何 MCP 客户端都可以通过 MCP 接入 MediaAgent。

## 选预设、取模型列表和测试

「设置 → AI 助手」和引导第一步共用「对话模型」卡片。选择现有后端或「新建…」，核对服务地址、API 密钥和模型名称。预设会提供服务地址，使用 `url_env` 时，服务地址只显示设置状态，变量名在高级设置中查看。缺少环境变量时，在部署的 `.env` 中设置提示的变量并重启服务。密钥只显示状态。如需从环境变量切换为保存的密钥，打开「高级 → 更换密钥」。「常用服务商」可帮你填写地址。支持列举模型的服务可点击「获取模型列表」，也可以直接填写模型名称。

点击「测试并使用」会发送一次工具调用测试。通过后保存设置并切换对话后端。失败时按字段提示或连接错误修正并重试，当前配置保持原样。「高级」提供模型限制、模型单价、各用途路由、备用顺序、凭据更换和移除操作。

```sh
mediaagent models presets
mediaagent models list --preset deepseek
mediaagent models test --preset deepseek --model MODEL_ID
mediaagent models add main --preset deepseek --model MODEL_ID
mediaagent models test main
```

## 模型用量与花费

在「设置 → AI 助手」按天、模型或用途查看 token 和估算费用，「首页」顶部显示今日与本月小计。CLI 例如 `mediaagent usage --since 2026-12-01 --by purpose --json`。按 UTC 统计；harness 的外部用量由执行引擎统计。

查看用量或价格时最多每 24 小时自动向 OpenRouter 刷新一次，也可手动刷新或关闭联网拉价。在用量页选报表中的「提供商/模型」填写覆盖单价，单位为美元／百万 token。CLI 例：`mediaagent config set 'pricing.overrides."deepseek/deepseek-chat".input' 0.30`。输入、输出、缓存读取和写入可以分别定价。Ollama 默认计零，价格或用量不全时只累计已知部分。费用用于估算，没有预算或自动停用。

## 模型 API 后端

```toml
[intelligence]
default = "deepseek"

[intelligence.backends.deepseek]
type = "model_api"
provider = "openai"
url_env = "DEEPSEEK_BASE_URL"
key_env = "DEEPSEEK_API_KEY"
model_env = "DEEPSEEK_MODEL"
```

| 键 | 说明 |
|---|---|
| `type` | 目前只支持 `model_api` |
| `provider` | `openai`（OpenAI 兼容接口，默认）、`ollama`（Ollama 的 OpenAI 兼容端点）或 `anthropic` |
| `url` / `url_env` | 接口地址。省略时分别为 `https://api.openai.com/v1`、`http://localhost:11434/v1`、`https://api.anthropic.com/v1` |
| `key_env` / `key_file` | API 密钥。`ollama` 未设置 `key_env` 时不发送密钥 |
| `model` / `model_env` | 服务实际提供的模型 ID |
| `request_timeout` | 单次请求超时，默认 30 秒 |
| `context_chars` | 发给模型的上下文上限，默认 16000 字符；合集超出时报 `decision_budget` |
| `max_tokens` | 每次回复的最大 token 数，默认 1500 |
| `max_turns`、`max_tool_calls`、`deadline` | 每次判断的轮次（默认 6）、工具调用次数（默认 12）和总时长（默认 120 秒）。聊天默认为 10 轮、24 次工具调用 |

### 路由、备用与独立复核

```toml
[intelligence]
default = "deepseek"
reviewer = "claude"                       # 可选，独立复核

[intelligence.routing]
chat = "deepseek"
recognition = "deepseek"                  # 单个文件
complex_collection = "deepseek"           # 多个视频的合集

[intelligence.fallback]
deepseek = ["local"]                      # 主后端不可用时依次尝试
```

- 每种用途优先使用 `intelligence.routing.<用途>`，其次使用 `intelligence.default`。两项均省略时，只有一个模型后端就使用它，有多个则需要选择。`mediaagent config show` 显示对话使用的后端和选择依据。
- 识别路由只在 `remote_unavailable`、`backend_unavailable` 或 `remote_quota` 时按 `fallback` 顺序尝试备用后端。聊天的额度不足等错误会直接返回。
- `reviewer` 必须与规划用的主后端及其备用后端都不同。配置后，模型提出的映射要先经过独立复核同意；复核有异议时，整个合集停下等待人工确认，并给出复核提出的问题。
- 识别任务尝试可用的后端后仍遇到 HTTP 402（余额或额度不足），会记录 `remote_quota`，最早在 30 分钟后重试，不消耗重试次数。

## 聊天

请勿把密码、令牌或 API 密钥粘贴到聊天中。MediaAgent 会将消息原文保存在状态数据库，并发送给聊天模型。请在设置页的私密表单中录入凭据。CLI 可用 `credentials set` 交互更换凭据，已有的 `*_env` 引用继续有效。

```sh
mediaagent chat '列出 nas1 中还没整理的下载'
mediaagent chat '继续' --session SESSION
mediaagent chat '整理附件中的文件' --files /config/state/refs.json --execution apply
```

- 回复中的 `session` 用于继续对话；`--turn` 可用于重试同一轮，相同输入不会重复执行。会话和轮次 ID 都是 32 位十六进制。
- 聊天默认只提交整理预演；明确指定 `--execution apply` 时，提交的整理任务会等待你批准。
- 聊天可以生成配置提案和字幕计划，但不能批准或执行它们，也不会索要密码或令牌。
- 配置了 `[goals]` 后，聊天可以把多步目标交给 harness，执行方式沿用你本轮选择的 `--execution`。

聊天必须使用 `model_api` 后端。每一轮对话按发起时的界面语言请求回复。切换语言后，新一轮使用新的选择。已发送的对话和文件名保持原样。[界面语言](../reference/configuration.md#ui)

## MCP

### 本地 STDIO

```sh
docker compose exec -T mediaagent mediaagent mcp
```

把这条命令配置为 MCP 客户端的启动命令即可。能运行这条命令的人本来就能管理容器，因此 STDIO 方式不另外鉴权。

### HTTP

1. 把证书和私钥放到本地 `tls/cert.pem` 和 `tls/key.pem`，让容器 UID 可以读取。
2. 在 `.env` 中设置 `MEDIAAGENT_MCP_TOKEN`（至少 32 个字符的 ASCII，不含空白）。
3. 在 `config.toml` 中启用：

```toml
[mcp]
bind = "0.0.0.0"
port = 8765
token_env = "MEDIAAGENT_MCP_TOKEN"
allowed_hosts = ["localhost:8765", "127.0.0.1:8765"]
tls_certificate = "/run/secrets/mcp_cert"
tls_key = "/run/secrets/mcp_key"
```

4. 启动：`docker compose --profile mcp up -d`。客户端通过 TLS 连接 `/mcp`，并发送 `Authorization: Bearer <token>`。

监听非回环地址时必须配置 TLS，否则拒绝启动。服务会校验 `Host` 头（`allowed_hosts`）以防 DNS 重绑定。Compose 默认只把端口发布到宿主机的 `127.0.0.1:8765`；从其他机器访问时，请通过 SSH 隧道连接，或按部署网络调整端口绑定。

### MCP 客户端能做什么

普通 MCP（`stdio`、`http`）提供受众为 `mcp` 的工具，可以查询状态与资料、生成计划和配置提案、提交目标和整理任务、取消任务。管理员在网页「整理」中审批任务、目标及配置提案，也可以通过本地 CLI 审批和执行。`goal-http` 则向已认证的 harness 会话提供 `planner` 和 `goal` 两组工具。`mediaagent call` 可按名称选择注册表中的能力，但 `submit_organization`、`queue_harness_goal` 需要正在进行的聊天轮次，`goal_context` 和 `goal_propose_*` 需要有效的目标会话。见[能力与 MCP 工具](../reference/capabilities.md)。

## 限定普通整理目标的文件范围

不带 `--harness` 的 `mediaagent goal` 在省略 `--files` 或清单内容为 `[]` 时，会在规划阶段扫描**所有已配置的源目录**。要只整理一个文件，请将非空清单（例如 `[{"root":"nas1","path":"Film.2024.mkv"}]`）保存到 `state/refs.json`，再运行：

```sh
mediaagent goal organize_and_scrape --files /config/state/refs.json --approval manual --execution dry_run
```

## harness 目标

harness 在独立容器中运行，通过一个只对当前目标有效的 MCP 会话访问 MediaAgent。它能查证资料并提出子任务，但不能直接执行。

### 配置

1. 在 `config.toml` 中启用示例中的 `[goals]`、所选的 `[goals.backends.*]` 和 `[goal_mcp]`：

```toml
[goals]
default = "dsh"
mcp_url = "https://goal-mcp:8765/mcp"

[goals.backends.dsh]
url = "http://harness-dsh:8786"
key_env = "MEDIAAGENT_DSH_RUNNER_KEY"
timeout = 420

[goal_mcp]
bind = "0.0.0.0"
port = 8765
allowed_hosts = ["goal-mcp:8765"]
tls_certificate = "/run/secrets/mcp_cert"
tls_key = "/run/secrets/mcp_key"
```

2. 证书：把包含 `goal-mcp` 主机名的服务证书放在 `tls/cert.pem`，私钥放在 `tls/key.pem`，签发它的 CA 放在 `tls/ca.pem`。harness 容器用这个 CA 校验连接。
3. 在 `.env` 中填写所选模型的密钥，以及独立的 runner 密钥（`MEDIAAGENT_DSH_RUNNER_KEY`、`MEDIAAGENT_CODEX_RUNNER_KEY` 或 `MEDIAAGENT_CLAUDE_RUNNER_KEY`，32 至 200 个字符，只用 ASCII 字母、数字和 `._~-`）。DSH 使用 DeepSeek 的 Anthropic Messages 接口，自定义地址填在 `DSH_MESSAGES_BASE_URL`，留空则使用官方地址。DSH 的模型取自 `DEEPSEEK_MODEL`；Codex 和 Claude Code 可以用 `CODEX_HARNESS_MODEL`、`CLAUDE_HARNESS_MODEL` 指定模型，用 `*_HARNESS_VERSION` 指定 harness 版本。

自定义目标 MCP 地址时，同时设置 `[goals] mcp_url` 和 `.env` 中的 `MEDIAAGENT_GOAL_MCP_URL`。runner 会将请求中的地址与其环境变量逐字比较，两者必须完全一致。`mcp_url` 不能包含用户名或密码，非回环地址必须使用 HTTPS。`timeout` 为 1 到 1800 秒，默认 420。

### 使用

```sh
docker compose --profile goals --profile dsh up -d
docker compose exec mediaagent mediaagent goal '整理附件中的下载，列出待决定的文件' --harness dsh --files /config/state/refs.json --execution dry_run
docker compose exec mediaagent mediaagent goals status GOAL_ID
```

从源码构建时在 `up` 后加 `--build`。`--harness` 后不写名称时使用 `[goals] default`。`refs.json` 是源文件引用列表，例如 `[{"root":"nas1","path":"Season 1/E01.mkv"}]`。`goal-worker` 每轮最多派发一个排队的目标，派发结束后默认等待 10 秒再开始下一轮，也可以手动运行 `mediaagent goals dispatch [GOAL_ID]`。

`goals status` 中：

- `children` 列出 harness 已提交的子任务和提案；
- `pending` 列出需要你处理的文件、任务和提案。

对于执行方式为 `apply` 的目标：

- 整理任务用 `mediaagent jobs resume JOB_ID --approve --plan PLAN_ID` 批准；
- 链接转换、字幕和下载提案用 `mediaagent goals approve GOAL_ID PROPOSAL_ID` 逐个批准。

预演目标获准后仍保持预演。

### 会话与权限

- 每次派发目标时生成一个随机会话令牌，交给 harness 用于连接 `goal-mcp`。数据库只保存令牌的摘要。会话在目标结束或超时（`timeout` 加 30 秒）后失效。
- `goal-mcp` 只提供只读的查询工具（源文件、字幕、TMDB 和媒体库）和以 `goal_` 开头的目标工具。harness 只能读取当前目标、查询资料，并提出整理、字幕、链接转换和下载提案。目标附带了文件时，整理提案只能包含这些文件。
- harness 容器只连接内部网络 `goal-runners` 和出网网络 `harness-egress`，看不到媒体存储和凭据目录。
