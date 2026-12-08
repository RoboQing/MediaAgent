# 配置参考

MediaAgent 从 `config.toml` 读取配置。文件位置依次取 `--config` 参数、环境变量 `MEDIAAGENT_CONFIG`，默认为当前目录下的 `config.toml`；镜像中为 `/config/config.toml`。`[sources]` 的源路径、`[library] path` 和 `[state] path` 中的相对路径以配置文件所在目录为基准。MCP 的 TLS 证书、私钥路径和 `[tmm] executable` 按原值传给服务或进程，建议填写各自在容器内可用的绝对路径。

通过配置提案批准的设置保存在状态数据库中，并覆盖本文件中的对应部分：`qbittorrent.*`、`tmm`、`plex` 整段替换，`automation`、`permissions` 逐项合并，`storage` 替换 `[sources]` 和 `[library] path`，`destinations` 替换整个列表，`mounts` 替换 `[path_evidence]`。

示例见仓库中的 `config.example.toml`。

## 凭据和地址的写法

所有凭据都用引用给出，不直接写值：

- `名称_env = "变量名"`：从环境变量读取（通常来自 `.env`）；
- `名称_file = "引用名"`：从凭据目录中的同名文件读取。凭据目录为环境变量 `MEDIAAGENT_SECRET_DIR`，默认 `/run/secrets`，Compose 中设为 `/run/mediaagent-secrets`（宿主机的 `private/`）。引用名只能包含字母、数字、`_` 和 `-`。

同时设置时 `_file` 优先。服务地址除了 `url`，也可以用 `url_env` 从环境变量读取。

## `[sources]`

| 键 | 类型 | 说明 |
|---|---|---|
| 任意标识 | 路径 | 一个源根目录。标识用于源文件引用 `{"root": 标识, "path": 相对路径}`。`library` 和 `uploads` 为保留标识 |

源、媒体库和状态目录不能相同或互相包含。

## `[library]`

| 键 | 默认 | 说明 |
|---|---|---|
| `path` | — | 媒体库根目录 |
| `link_mode` | `"symlink"` | 建库方式：`symlink` 或 `hardlink` |
| `language` | `[tmdb] language`，再无则 `en-US` | 整个库的元数据语言，形如 `zh-CN`。用于 TMDB 查询、目标命名和核对 TMM 的刮削语言 |
| `seed_nfo` | 有非空 `[tmm]` 时为 `true`，否则为 `false` | 建链时按需补写 `movie.nfo` 或 `tvshow.nfo`，含标题、年份和已核实的 TMDB ID，保留已有 NFO |

## `[recognition]`

| 键 | 默认 | 说明 |
|---|---|---|
| `verify` | `"auto"` | 规则识别结果何时交给模型复核：`auto`、`always` 或 `never`。见 [识别与核验](../concepts/recognition.md) |

## `[state]`

| 键 | 默认 | 说明 |
|---|---|---|
| `path` | `"state"` | 状态目录，存放数据库 `mediaagent.sqlite3`、锁文件和暂存附件 |

## `[web]`

| 键 | 默认值 | 用途 |
|---|---|---|
| `bind`、`port` | `"127.0.0.1"`、`8080` | 网页服务监听的地址和端口 |
| `allow_insecure_http` | `false` | 显式允许在非回环地址监听 HTTP。Compose 示例在容器内开启，宿主机只发布回环端口 |
| `allowed_hosts` | 回环主机名和地址，含监听端口 | 可接受的精确主机名列表，用于校验 Host 和写请求的 Origin。反向代理部署须加入浏览器使用的域名 |
| `tls_certificate`、`tls_key` | 无 | 服务直接提供 HTTPS 时成对设置，使用容器内可读的证书和私钥路径 |

启用 Compose profile、首次登录和远程访问见 [WebUI 入门](../getting-started/webui.md)。

## `[uploads]`

以下选项均为可选的正整数。暂存目录为 `<state>/subtitle-uploads`，旧版字幕引用继续有效。

| 键 | 默认值 | 说明 |
|---|---|---|
| `max_file_bytes` | 67108864（64 MiB） | 单个附件的字节上限 |
| `max_total_bytes` | 1073741824（1 GiB） | 暂存区的总字节上限 |
| `retention_days` | 30 | 暂存天数，按文件修改时间计算 |

旧版暂存附件计入总额度。worker 从启动后的第一轮起清理到期附件，`consult` 模式也会清理。仍被可继续的任务、待执行字幕计划、未结束的 Goal 或近期活跃的聊天会话引用的附件会保留。旧聊天记录可能只记录了工具名，未保存它检查的附件；这类会话活跃期间会暂缓清理。

## `[mount_markers]`

| 键 | 说明 |
|---|---|
| 源标识或 `library` | 该根目录下的标记文件名。文件不存在时视为存储离线 |

## `[automation]`

| 键 | 默认 | 说明 |
|---|---|---|
| `mode` | `"plan"` | `consult`、`plan`、`managed` 或 `autonomous` |
| `approval` | 按模式 | 默认审批方式：`manual` 或 `auto`。未设置时 `managed`、`autonomous` 为 `auto`，其他为 `manual` |
| `execution` | `"dry_run"` | 默认执行方式：`dry_run`（只预演）或 `apply`（批准后建链）。从 v0.2.0 起生效。v0.1.0 默认 `apply`，试用时请显式设为 `dry_run` |
| `sync_downloads` | `true` | 常驻服务是否每轮轮询 qBittorrent |
| `scan_sources` | `[]` | 每轮扫描的源标识列表 |
| `scan_min_age` | `60` | 扫描时跳过最近多少秒内修改过的文件 |
| `triggers` | `[]` | 触发规则，最多 64 条，见下 |
| `schedules` | `[]` | 定时扫描，最多 64 条，见下 |

`[[automation.triggers]]`：

| 键 | 说明 |
|---|---|
| `event` | `manual`、`download_added`、`download_completed`、`file_changed`、`scheduled` 或 `goal` |
| `instance`、`category`、`source` | 可选的匹配条件 |
| `tags` | 可选，种子须包含全部列出的标签 |
| `approval`、`execution` | 匹配时使用的审批方式和执行方式 |

`[[automation.schedules]]`：

| 键 | 说明 |
|---|---|
| `source` | 源标识，每个源只能有一条 |
| `every_seconds` | 扫描间隔，至少 60 秒 |

详见 [自动化与审批](../guides/automation-and-approval.md)。

## `[permissions]`

均为布尔值，默认 `false`。`consult` 模式下全部视为关闭。

| 键 | 允许 | 可通过提案开启 |
|---|---|---|
| `create_links` | 整理建链与回滚 | 是 |
| `migrate_links` | 存量链接转换 | 否 |
| `scrape_metadata` | 调用 TMM | 是 |
| `refresh_plex` | 刷新 Plex | 是 |
| `copy_subtitles` | 执行字幕计划 | 是 |
| `submit_downloads` | 提交授权下载 | 否 |
| `auto_execute_tasks` | 在 `managed`、`autonomous` 模式下允许目标用 `auto` + `apply` 覆盖对应触发器的有效默认策略 | 是 |

## `[[destinations]]`

最多 64 条，按顺序匹配，第一条匹配的生效。

| 键 | 说明 |
|---|---|
| `path` | 媒体库内的相对路径，替换默认布局中的 `Movies` 或 `TV` |
| `name` | 可选的名称 |
| `type` | 可选，`movie` 或 `tv` |
| `source` | 可选，源标识 |
| `tmdb_id` | 可选，只匹配这个作品 |

## `[qbittorrent.实例名]`

| 键 | 说明 |
|---|---|
| `url` / `url_env` | Web UI 地址 |
| `username_env` / `username_file`，`password_env` / `password_file` | 登录凭据。不设置用户名时不登录 |
| `mappings` | 路径映射列表，每项 `{ remote = "qBittorrent 报告的保存路径前缀", source = "源标识" }`。通过配置提案提交时最多 32 项 |
| `category` | 可选。只处理该分类的种子，授权下载也提交到该分类 |

## `[tmdb]`

| 键 | 默认 | 说明 |
|---|---|---|
| `token_env` / `token_file` | — | TMDB 读取令牌，以 Bearer 方式发送 |
| `url` / `url_env` | `https://api.themoviedb.org/3` | API 地址 |
| `language` | `en-US` | 查询语言，被 `[library] language` 覆盖 |
| `include_adult` | `false` | 控制搜索中的成人候选和模型的 `adult_content` 跳过判断。直接提供 `tmdb_id` 的映射不检查成人标记 |

## `[tmm]`

HTTP 方式（推荐，TMM v5.3.5 或更高）：

| 键 | 默认 | 说明 |
|---|---|---|
| `url` / `url_env` | — | TMM HTTP API 地址 |
| `key_env` / `key_file` | — | API 密钥 |
| `visible_root` | — | TMM 看到的媒体库根路径（可为 UNC 路径） |
| `request_timeout` | `20` | 请求超时（秒） |

命令行方式（未设置 `url` 和 `url_env` 时）：

| 键 | 默认 | 说明 |
|---|---|---|
| `executable` | — | TMM 可执行文件路径 |
| `timeout` | `600` | 每次运行的超时（秒） |

## `[plex]`

| 键 | 说明 |
|---|---|
| `url` / `url_env` | Plex 地址 |
| `token_env` / `token_file` | Plex 令牌 |
| `sections` | `{ movie = 分区 ID, tv = 分区 ID }` |
| `visible_root` | Plex 看到的媒体库根路径 |

## `[intelligence]`

| 键 | 说明 |
|---|---|
| `default` | 默认后端名称 |
| `routing` | 按用途指定后端：`chat`、`recognition`（单个文件）、`complex_collection`（多个视频的合集） |
| `fallback` | `{ 主后端 = ["备用后端", ...] }`，识别任务在后端不可用或额度不足时依次尝试。聊天始终使用指定的聊天后端 |
| `reviewer` | 可选的独立复核后端，必须与规划用的后端及其备用后端都不同 |

`[intelligence.backends.名称]`：

| 键 | 默认 | 说明 |
|---|---|---|
| `type` | — | `model_api` |
| `provider` | `"openai"` | `openai`、`ollama` 或 `anthropic` |
| `url` / `url_env` | 按 `provider` | 接口地址 |
| `key_env` / `key_file` | — | API 密钥。`ollama` 未设置 `key_env` 时不发送 |
| `model` / `model_env` | — | 模型 ID |
| `request_timeout` | `30` | 单次请求超时（秒） |
| `context_chars` | `16000` | 上下文字符上限 |
| `max_tokens` | `1500` | 每次回复的 token 上限 |
| `max_turns` | `6`（聊天 `10`） | 每次判断的轮次上限 |
| `max_tool_calls` | `12`（聊天 `24`） | 每次判断的工具调用上限 |
| `deadline` | `120` | 每次判断的总时长上限（秒） |

## `[resource_source]`

| 键 | 说明 |
|---|---|
| `url` / `url_env` | 资源服务地址 |
| `token_env` / `token_file` | 可选，以 Bearer 方式发送 |

## `[download_policy]`

| 键 | 默认 | 说明 |
|---|---|---|
| `instance` | — | 提交到哪个 qBittorrent 实例 |
| `save_path` | — | qBittorrent 看到的保存路径，需能映射到某个源目录 |
| `max_bytes` | — | 单个资源的大小上限 |
| `qualities` | — | 允许的质量标签列表 |
| `reserve_bytes` | `0` | 提交后需保留的剩余空间 |
| `timeout_hours` | `168` | 等待下载完成的上限 |

## `[mcp]`

| 键 | 默认 | 说明 |
|---|---|---|
| `bind` | `"127.0.0.1"` | 监听地址。非回环地址必须配置 TLS |
| `port` | `8765` | 端口 |
| `token_env` / `token_file` | — | Bearer 令牌，至少 32 个 ASCII 字符，不含空白 |
| `allowed_hosts` | 本机地址加端口 | 允许的 `Host` 头 |
| `allowed_origins` | `[]` | 允许的 `Origin` 头 |
| `tls_certificate`、`tls_key` | — | 证书和私钥路径 |

## `[goals]`

| 键 | 说明 |
|---|---|
| `default` | 默认 harness 后端名称 |
| `mcp_url` | harness 连接的目标 MCP 地址。不能含用户名或密码，非回环地址必须为 HTTPS |

`[goals.backends.名称]`：

| 键 | 默认 | 说明 |
|---|---|---|
| `url` | — | harness 容器地址，如 `http://harness-dsh:8786` |
| `key_env` / `key_file` | — | runner 密钥，32 至 200 个字符，限 ASCII 字母、数字和 `._~-` |
| `timeout` | `420` | 每个目标的运行时限，1 到 1800 秒 |

## `[goal_mcp]`

键与 `[mcp]` 相同，但没有令牌设置：会话令牌由每个目标单独生成。

## `[path_evidence]`

| 键 | 说明 |
|---|---|
| `mounts` | 挂载证据列表，最多 100 条，每条含 `service`、`storage`、`physical`、`visible`。见 [路径与挂载](../guides/paths-and-mounts.md) |

## `[pathspace]`

一次性描述存储及其在各服务中的视图，可代替 `[sources]` 和 `[library] path`。两者同时存在时必须一致。

| 键 | 说明 |
|---|---|
| `storages.名称.physical` | 存储上的实际绝对路径 |
| `storages.名称.local` | MediaAgent 看到的路径 |
| `storages.名称.views.服务名` | `{ visible = "该服务看到的路径", path = "存储内的相对路径（可选）" }`，服务名不能是 `mediaagent` |
| `roots.名称` | `{ storage = "存储名称", path = "存储内的相对路径（可选）", marker = "标记文件名（可选）" }`。必须包含 `library`，其他根即源标识 |

## 环境变量

| 变量 | 说明 |
|---|---|
| `MEDIAAGENT_CONFIG` | 配置文件路径 |
| `MEDIAAGENT_SECRET_DIR` | 凭据文件目录 |
| `MEDIAAGENT_UID`、`MEDIAAGENT_GID` | Compose 中容器的运行用户，默认 1000 |
| `PYTHON_IMAGE` | 从源码构建时使用的 Python 基础镜像 |
| `MEDIAAGENT_DSH_RUNNER_KEY`、`MEDIAAGENT_CODEX_RUNNER_KEY`、`MEDIAAGENT_CLAUDE_RUNNER_KEY` | 各 harness 的 runner 密钥 |
| `DSH_MESSAGES_BASE_URL` | DSH 使用的 Anthropic Messages 接口地址，留空为官方地址 |
| `MEDIAAGENT_GOAL_MCP_URL` | 须与 `[goals] mcp_url` 完全一致，默认 `https://goal-mcp:8765/mcp` |
| `CODEX_HARNESS_VERSION`、`CLAUDE_HARNESS_VERSION`、`DSH_HARNESS_VERSION` | 构建 harness 镜像时使用的版本 |
| `CODEX_HARNESS_MODEL`、`CLAUDE_HARNESS_MODEL` | Codex、Claude Code 使用的模型 |
| `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`ANTHROPIC_API_KEY`、`ANTHROPIC_BASE_URL`、`DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL` | 传给对应 harness 容器的模型凭据和地址 |

其他变量名（如 `TMM_API_KEY`、`QBIT_NAS1_USER`）由配置中的 `*_env` 键决定。
