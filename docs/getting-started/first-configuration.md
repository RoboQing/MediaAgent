# 首次配置

MediaAgent 读取两处配置：

- `config.toml`：存储、权限、自动化和各个服务的地址。容器内以只读方式挂载为 `/config/config.toml`。完整键表见 [配置参考](../reference/configuration.md)。
- 凭据：`.env` 中的环境变量，或 `private` 目录中的凭据文件（容器内为 `/run/mediaagent-secrets`）。配置里只写变量名或文件引用，不写凭据值。

配置可以直接编辑 `config.toml` 完成，也可以先只配模型，通过聊天生成配置提案，再由你审核批准。两种方式可以混用。

## 方式一：直接编辑 config.toml

### 存储与状态

```toml
[sources]
nas1 = "/srv/storage/nas1/downloads"

[library]
path = "/srv/storage/library"
link_mode = "symlink"      # symlink 或 hardlink
# language = "zh-CN"       # 整个库的元数据语言

[state]
path = "./state"           # 相对于 config.toml，容器内即 /config/state

[mount_markers]
nas1 = ".mediaagent-online"
library = ".mediaagent-online"
```

`[sources]` 的每个键是一个源根目录的标识，后续的源文件引用都写成 `{"root": "nas1", "path": "相对路径"}`。`library` 和 `uploads` 是保留标识。源、媒体库和状态目录不能相互包含。

### TMDB

识别和核验都依赖 TMDB。在 `.env` 中填写 `TMDB_READ_TOKEN`，并在配置中启用：

```toml
[tmdb]
token_env = "TMDB_READ_TOKEN"
# language = "zh-CN"
# include_adult = false
```

`[library] language` 未设置时使用 `[tmdb] language`，两者都未设置时为 `en-US`。

### 模型

模型是可选的。不配置时，文件名规则无法确认的文件会转为人工确认。以 DeepSeek 的 OpenAI 兼容接口为例：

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

在 `.env` 中填写 `DEEPSEEK_BASE_URL`、`DEEPSEEK_API_KEY` 和服务实际提供的模型 ID `DEEPSEEK_MODEL`。`provider` 可选 `openai`、`ollama` 和 `anthropic`，详见 [AI 后端与 harness](../guides/ai-backends-and-harness.md)。

### qBittorrent

```toml
[qbittorrent.nas1]
url = "http://qbittorrent.example.invalid:8080"
# category = "media"
username_env = "QBIT_NAS1_USER"
password_env = "QBIT_NAS1_PASSWORD"
mappings = [{ remote = "/downloads", source = "nas1" }]
```

`mappings` 把 qBittorrent API 报告的保存路径前缀（`remote`）对应到 MediaAgent 的源标识（`source`）。运行时也可用 `[pathspace]` 的 `qbit.实例名` 视图翻译路径。两者都未配置的实例会在同步时跳过。抽样检查所需的挂载证据见[路径与挂载](../guides/paths-and-mounts.md)。设置 `category` 后，只处理该分类的种子。

### TMM

推荐使用 TMM v5.3.5 或更高版本的 HTTP API：

```toml
[tmm]
url = "http://host.docker.internal:7878"
key_env = "TMM_API_KEY"
# visible_root = '\\nas\media\library'
```

TMM 看到的媒体库路径与 MediaAgent 不同时（例如 Windows 上的 TMM 通过 SMB 访问），把 `visible_root` 设为 TMM 看到的媒体库根路径。UNC 路径写成 TOML 字面量字符串（单引号）。也可以改用 TMM 命令行：设置 `executable`（以及可选的 `timeout`，默认 600 秒），不设置 `url`。

### Plex

```toml
[plex]
url = "http://plex:32400"
token_env = "PLEX_TOKEN"
visible_root = "/srv/storage/library"
sections = { movie = 1, tv = 2 }
```

`sections` 是 Plex 中电影库和剧集库的分区 ID。`visible_root` 是 Plex 看到的媒体库根路径。

### 权限

示例配置关闭了所有写入权限。按需逐项开启：

```toml
[permissions]
create_links = false      # 在媒体库中建链
migrate_links = false     # 存量链接转换
scrape_metadata = false   # 调用 TMM 刮削
refresh_plex = false      # 刷新 Plex
copy_subtitles = false    # 复制外置字幕
submit_downloads = false  # 提交授权下载
# auto_execute_tasks = false
```

每项权限的作用见 [自动化与审批](../guides/automation-and-approval.md)。

## 凭据

凭据有两种提供方式，可按服务选择：

| 方式 | 配置写法 | 值存放在 |
|---|---|---|
| 环境变量 | `key_env = "TMM_API_KEY"` 等 `*_env` 键 | `.env`，由 Compose 注入容器 |
| 凭据文件 | `key_file = "引用名"` 等 `*_file` 键 | `private/引用名`，容器内 `/run/mediaagent-secrets/引用名` |

登录 WebUI 后，可向 `POST /api/private/{reference}` 提交仅含 `value` 字符串的 JSON。引用必须属于当前待批准的配置提案。向生效配置正在使用的引用提交值时，服务器会返回 HTTP 409 和 `invalid_state`。响应只返回引用和 `provided: true`。查看 `get_setup_proposal` 或 `list_setup_proposals` 的 `credentials` 可得知每个字段的引用和录入状态。`provided` 表示凭据目录下已有非空普通文件，符号链接不算，连接验证在批准时进行。`in_use` 表示生效配置正在使用该引用。聊天只为待批准提案中 `provided` 和 `in_use` 都为 `false` 的字段显示输入框。

也可以用交互终端录入，输入不回显、不进入命令历史：

```sh
docker compose exec mediaagent mediaagent private-input 引用名
```

`private-input` 只接受符合配置提案引用格式的名称（形如 `tmm_default_<12 位十六进制>_key`），请使用提案中给出的引用名；它只检查格式，不核对提案是否存在。命令必须在交互终端中运行。值写入 `private` 目录，不经过聊天、MCP 或数据库。

**对正在使用的引用运行 `private-input` 会立即替换线上凭据文件。** 集成下次读取该文件时就会使用新值。此操作跳过连接验证，回滚提案也无法找回被覆盖的文件内容。

要先验证再切换，可以在聊天中说“请更换 nas1 的 qBittorrent 密码”，或运行：

```sh
mediaagent call propose_credential_rotation --args '{"kind":"qbittorrent","name":"nas1"}'
```

更换提案为该集成的所有凭据生成新引用。qBittorrent 需要重新录入用户名和密码，TMM 需要 API 密钥，Plex 需要令牌。在 WebUI 凭据卡片中填写新值，或对**新引用**运行 `private-input`。管理员调用 `approve_setup` 后，MediaAgent 使用新凭据验证连接，成功后才切换引用。验证失败时仍使用旧配置。调用 `rollback_setup` 会恢复原配置和原凭据引用，旧文件保留在凭据目录中。

## 方式二：通过聊天生成配置

切勿将密码、令牌或 API 密钥粘贴到聊天中。聊天会把消息原文写入数据库并发给模型，请使用 WebUI、`.env` 或 `private-input` 录入凭据。

不想手写配置时，可以先只在 `config.toml` 中配置模型（见上文），启动只挂载配置、状态和凭据目录的 `bootstrap` 服务：

```sh
docker compose --profile bootstrap up -d bootstrap
docker compose exec bootstrap mediaagent chat '我要接入另一台主机上的 TMM'
```

从源码构建时，在 `up` 后加 `--build`。

- 回复中的 `session` 用于继续同一段对话（`--session SESSION`）；相同的 `session` 和 `--turn` 可用于重试同一轮，不会重复执行。`steps` 记录这一轮实际调用的工具和创建的任务或提案 ID。
- 聊天可以提出下载器、TMM、Plex、存储、路径证据、自动化、整理目的地和权限的配置提案。聊天不会索要密码或令牌，也不能批准提案。

提案生成后，先检查 `before` 和 `after`，再为尚未提供且未在使用的引用录入凭据，最后批准：

```sh
mediaagent call get_setup_proposal --args '{"proposal_id":"PROPOSAL_ID"}'
mediaagent private-input CREDENTIAL_REFERENCE
mediaagent call approve_setup --args '{"proposal_id":"PROPOSAL_ID"}'
```

批准时 MediaAgent 会验证提案：qBittorrent 登录并读取 API 版本；TMM 检查 HTTP 状态（远端路径是否正确另行核对）；Plex 检查两个分区是否存在；存储检查各根目录可访问。需要撤回时运行：

```sh
mediaagent call rollback_setup --args '{"proposal_id":"PROPOSAL_ID"}'
```

批准后的配置保存在状态数据库中，并覆盖 `config.toml` 中的同类设置。通过提案只能开启 `create_links`、`copy_subtitles`、`scrape_metadata`、`refresh_plex` 和 `auto_execute_tasks`；`migrate_links` 和 `submit_downloads` 只能在 `config.toml` 中开启。

建议的顺序：

1. 首次接入 qBittorrent 时，先只提供 URL 和账号密码，连通后再用选定种子的文件清单核对路径映射（见 [路径与挂载](../guides/paths-and-mounts.md)）。
2. TMM 的 HTTP 连通检查与远端媒体路径验证是分开显示的，路径需要另行核对。
3. 接入媒体存储时，审查实际的 Compose 绑定，停止 `bootstrap`，再启动正常的 `mediaagent` 服务。两者共享状态目录和已批准的配置。

## 检查配置

```sh
mediaagent call setup_status
```

输出包含模型和存储是否已配置、每个集成的凭据是否就绪（`credentials_ready`）、当前的自动化策略、整理目的地、权限、元数据语言及其对应的 TMM 刮削语言（`metadata_language`）。

## 下一步

[第一次整理](first-run.md)
