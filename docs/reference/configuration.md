# 配置参考

[English](configuration.en.md) · [用户手册](../README.md)

MediaAgent、WebUI 和 CLI 共用一个配置文件。查找顺序是 `--config`、环境变量 `MEDIAAGENT_CONFIG`，再到当前目录的 `config.toml`。Compose 将主机的 `./config` 目录挂载到 `/config/settings`，镜像读取 `/config/settings/config.toml`。为兼容已有部署，镜像默认位置的相对存储路径仍从 `/config` 解析；自定义配置路径则从文件所在目录解析。

用 `mediaagent config show [键] --json` 查看生效值、权限、锁定标记和文件状态，凭据只显示来源状态和更新时间。普通设置用 `config set` 或 `config unset` 保存。设置服务在同一把锁内验证、保留原有注释和排版并原子替换文件。配置提案通过原有的验证与批准流程写入此文件。

每次调用会检查配置文件的修改时间、大小和 inode。检测到变化后，服务会重新读取文件并计算内容摘要。手改有误时，运行中的服务沿用上次有效配置；用 `config check` 查看错误位置，修好文件后恢复保存。网页访问地址（`web.allowed_hosts`）、HTTPS 反向代理开关（`web.https_reverse_proxy`）、模型后端和路由支持在线修改。`web` 的其他选项以及 `state`、`mcp`、`goal_mcp`、`goals` 和 `pathspace` 属于部署配置，需手改并重启。本地可执行文件 `tmm.executable` 也只能手改。管理员可直接保存媒体库根、下载源、挂载标记和服务地址。网页要求近期密码确认，服务在锁内验证目录、标记或服务连接，通过后才写入。公开的环境变量名只能由本地操作员修改。聊天、MCP 和目标引擎仍通过提案申请修改。

新服务可在网页的「下载器」或「Plex 和刮削」或 CLI 中添加，例如 `mediaagent services add qbittorrent nas1 --url https://nas.example --settings '{"category":"tv"}'`。凭据由隐藏提示录入。单实例服务使用名称 `default`，Plex 自动按媒体库文件夹匹配分区，未匹配时可选择分区。旧的 `plex.sections.movie` 和 `plex.sections.tv` 会在首次保存时迁入原配置中相应类型的默认媒体库。库行已有 `plex_section` 时沿用该值。旧的 `web.locked` 分区锁会锁定 `library.libraries`，其他设置仍可独立保存。服务验证失败时保留原配置。添加和移除均可在修改历史中撤回。通过网页移除使用间接地址的服务后，撤回时会核对原环境变量解析出的地址。

`config history` 按时间倒序列出保存、提案、迁移和手改。用 `config revert ID` 撤回可直接编辑的设置，只有当前文件中的相关键仍与记录的结果一致时才能撤回。旧版批准和回滚只有时间与接口，细节未知。提案形式的凭据变更可用 `rollback_setup` 撤回；恢复的服务配置会先验证连接，验证失败时保持当前配置。

旧 Compose 仍从 `/config/config.toml` 启动并保留数据库覆盖值，配置只读。切换到可写目录后，程序在状态目录备份原文件；迁移前后逐项比对，结果一致才启用新文件。

如果其他容器已迁移，共用状态卷的旧挂载容器会报告配置错误并拒绝执行修改操作。更新该容器的挂载后重启。状态目录保留最近一次失败尝试的备份和成功迁移的备份。迁移记录保存成功备份的路径和 SHA-256，供旧提案回滚使用。

应用在替换前再次检查文件指纹并保留当前所有者、组和权限。配置文件为符号链接时只读。
外部编辑器不持有应用的锁；它在最后一次检查与原子替换之间保存，仍可能丢失那次手改。
已确认的写入若在替换 TOML 后、提交 SQLite 前中断，恢复时可按已发布的文件完成提交，即使该会话的确认已在此期间撤销。
状态目录的 `config-backups/` 保留最近 20 份替换前读取的文件，权限为 0600。需要恢复时，可按文件名的时间顺序找到旧版本，与当前文件比较后手动恢复。最后一次读取之后才保存的内容可能只在编辑器历史中。

示例见仓库中的 `config.example.toml`。

## 保存权限和凭据更换

| 权限层 | 如何生效 |
|---|---|
| `read_only` | 手动编辑配置文件。部署配置重启后生效 |
| `direct` | 网页或 CLI 验证后直接保存 |
| `confirm` | 网页需重新输入管理员密码，CLI 可用 `config set` 修改并显示敏感设置提示 |
| `propose_only` | 先提交提案，再由管理员批准 |

`permissions.migrate_links`、`permissions.move_files`、`permissions.organize_in_place`、`permissions.submit_downloads`、`permissions.auto_execute_tasks`、`anidb.enabled` 和可编辑的凭据引用属于 `confirm` 层。网页录入凭据、修改这些键、批准相关提案或撤回变更时，都需要当前会话在最近五分钟内验证过管理员密码。退出登录、会话到期、修改或重置密码会使验证失效。聊天和 MCP 只能提出敏感变更。网页通过验证并更换凭据或撤回本集成的凭据更换、提案历史来恢复引用。通用设置接口禁止编辑凭据引用。远程接口锁定某个实例的任一凭据来源时，会锁定该实例的全部凭据字段及来源；本地 CLI 提案仅检查直接修改的锁定键。

已有 qBittorrent、HTTP 模式的 TMM、Plex、TMDB 和资源服务可验证并更换凭据。例如 `mediaagent credentials set qbittorrent nas1 --field password` 只更换密码，保留用户名来源。单实例服务的实例名为 `default`。服务先把新值写入专用的 0600 文件，验证成功后一次更新引用并移除已替换的 `*_env`。验证失败时清理本次创建的文件。旧文件保留，相关设置仍与历史记录一致时可用 `config revert ID` 恢复。私密提案录入和高级 CLI 的 `private-input` 仍可用。私密目录中的凭据引用只允许单个普通文件名，符号链接无效。

中断恢复只在原私密卷上核对日志，保留候选文件和临时副本。`settings_show` 和 `setup_status` 的 `abandoned_references` 列出已放弃的引用名，`unresolved_references` 列出等待原卷的引用名。私密录入在 SQLite 提交后即成功；若旧值副本暂时无法删除，`pending_backup_cleanup` 会列出相关引用，下次成功写入私密值时重试。

提案创建时记录服务配置及实际端点的指纹。审批、回滚和私密录入都会检查漂移，包括 `url_env` 指向的地址变化。状态为 `NEEDS_RECREATION` 时请重新创建提案。旧版没有指纹的提案沿用原有的漂移检查。撤回凭据引用需要原始归属记录；旧记录缺少此信息时，可由操作员在 CLI 显式设置引用。

## 已知限制

手改配置后，即使只是把原先省略的默认值写进文件，排队中的整理方案也可能需要重新生成。如果任务报告 `policy_changed`，请在任务页点「按当前设置重新生成整理方案」，核对文件去向。

## 凭据和地址的写法

所有凭据都用引用给出，不直接写值：

- `名称_env = "变量名"`：从环境变量读取（通常来自 `.env`）；
- `名称_file = "引用名"`：从凭据目录中的同名文件读取。凭据目录为环境变量 `MEDIAAGENT_SECRET_DIR`，默认 `/run/secrets`，Compose 中设为 `/run/mediaagent-secrets`（宿主机的 `private/`）。引用名只能包含字母、数字、`_` 和 `-`。

同时设置时 `_file` 优先。服务地址可由 `url_env` 提供，此时设置页显示变量来源，不能写入被覆盖的 `url`。复用已有凭据并更改实际端点时，CLI 需要 `--confirm-redirect ENDPOINT`，网页需要明确同意将凭据发往新端点并验证管理员身份。

## `[sources]`

| 键 | 类型 | 说明 |
|---|---|---|
| 任意标识 | 路径 | 一个源根目录。标识用于源文件引用 `{"root": 标识, "path": 相对路径}`。`library` 和 `uploads` 为保留标识 |

源、媒体库和状态目录不能相同或互相包含。

## `[ui]`

| 键 | 默认 | 说明 |
|---|---|---|
| `language` | `"auto"` | 网页和命令行共用的界面语言。可选 `auto`、`zh`（中文）、`en`（英文） |

默认自动选择。网页在浏览器的 `Accept-Language` 中按优先级选择支持的语言。命令行依次取 `LC_ALL`、`LC_MESSAGES`、`LANG` 中首个非空值，例如 `en_US.UTF-8`。在容器内运行时以容器环境为准。没有匹配语言时显示中文。

要固定语言，到「设置 → 系统 → 界面语言」选择并保存，或运行 `mediaagent config set ui.language en`。用 `mediaagent config show ui.language` 查看当前选项，`mediaagent config unset ui.language` 恢复自动选择。只改界面语言不会修改 `library.language`、`tmdb.language`、文件名、已保存的对话和待审阅方案。脚本应读取 `--json` 的字段和错误码，供人阅读的说明会随语言变化。

## `[library]`

| 键 | 默认 | 说明 |
|---|---|---|
| `path` | — | 媒体库根目录 |
| `link_mode` | `"symlink"` | `symlink` 软链接、`hardlink` 硬链接、`copy` 独立副本、`move` 逐次审阅后移走原件 |
| `metadata` | `"tmm"` | `builtin` 用 TMDB 写入资料，`tmm` 使用已连接的 tinyMediaManager，`off` 关闭写入 |
| `language` | `[tmdb] language`，再无则 `en-US` | 整个库的元数据语言，形如 `zh-CN`。用于 TMDB 查询、目标命名和核对 TMM 的刮削语言 |
| `seed_nfo` | 有非空 `[tmm]` 时为 `true`，否则为 `false` | 建链时按需补写 `movie.nfo` 或 `tvshow.nfo`，含标题、年份和已核实的 TMDB 编号，保留已有 NFO |

## `[recognition]`

| 键 | 默认 | 说明 |
|---|---|---|
| `verify` | `"auto"` | 规则识别结果何时交给模型复核：`auto`、`always` 或 `never`。见 [识别与核验](../concepts/recognition.md) |

## `[anidb]`

需要核对难以识别的动画时，可选择启用 AniDB。调用 `probe_source_media` 并设置 `include_anidb` 时，每次只能指定一个已授权的源视频。查询会在本地读取视频，向 AniDB 提交文件大小和哈希，用返回的发行版和分集标题辅助核对 TMDB 季集。需要 AniDB 账户和个人 UDP API 密钥。

| 键 | 默认 | 说明 |
|---|---|---|
| `enabled` | `false` | 允许按需查询 AniDB，开启时需要确认 |
| `local_port` | `19001` | 客户端绑定的本地 UDP 端口，范围为 1025 至 65535 |
| `username_env` / `username_file` | — | AniDB 用户名引用 |
| `password_env` / `password_file` | — | AniDB 密码引用 |
| `api_key_env` / `api_key_file` | — | 个人 UDP API 密钥引用 |

## `[state]`

| 键 | 默认 | 说明 |
|---|---|---|
| `path` | `"state"` | 状态目录，存放数据库 `mediaagent.sqlite3`、锁文件和暂存附件 |

## `[web]`

| 键 | 默认值 | 用途 |
|---|---|---|
| `bind`、`port` | `"127.0.0.1"`、`8080` | 网页服务监听的地址和端口 |
| `allow_insecure_http` | `false` | 显式允许在非回环地址监听 HTTP。示例配置在容器内开启 HTTP，Compose 默认向 NAS 所有网络接口发布 8080 端口 |
| `allowed_hosts` | 空列表 | 额外登记的精确主机名或 IP，可附端口。Host 和写请求的 Origin 默认接受局域网 IP、单标签主机名和 `.local` 名称。使用代理域名时登记浏览器实际使用的地址 |
| `https_reverse_proxy` | `false` | 通过 HTTPS 反向代理访问。启用后，已登记的访问地址使用 HTTPS Origin，所有会话 Cookie 带有 Secure 标记 |
| `locked` | `[]` | TOML 键路径列表，如 `["permissions.migrate_links"]`。网页和提案不可改动这些键；操作员 CLI 修改可直接保存的锁定键时会提示 |
| `tls_certificate`、`tls_key` | 无 | 服务直接提供 HTTPS 时成对设置，使用容器内可读的证书和私钥路径 |

网页启动、首次登录和远程访问见 [WebUI 入门](../getting-started/webui.md)。

## `[uploads]`

以下选项均为可选的正整数。暂存目录为 `<state>/subtitle-uploads`，旧版字幕引用继续有效。

| 键 | 默认值 | 说明 |
|---|---|---|
| `max_file_bytes` | 67108864（64 MiB） | 单个附件的字节上限 |
| `max_total_bytes` | 1073741824（1 GiB） | 暂存区的总字节上限 |
| `retention_days` | 30 | 暂存天数，按文件修改时间计算 |

旧版暂存附件计入总额度。worker 从启动后的第一轮起清理到期附件，`consult` 模式也会清理。仍被可继续的任务、待执行字幕计划、未结束的 Goal 或近期活跃的聊天会话引用的附件会保留。旧聊天记录可能只记录了工具名，未保存它检查的附件；这类会话活跃期间会暂缓清理。

## `[mount_markers]`

存储表单可一起修复多个来源、媒体库和挂载标记。应用在同一事务内核验整个候选配置并保存。`pathspace.roots.<根>.marker` 已指定时，对应标记由部署配置提供。

| 键 | 说明 |
|---|---|
| 源标识或 `library` | 该根目录下的标记文件名。文件不存在时视为存储离线 |

## `[plugins]`

在**设置 → 系统 → 插件**预览并安装清单，随后单独启用。设置历史保留原内容，更新正在使用的插件会先将它停用。

| 键 | 默认值 | 作用 |
| --- | --- | --- |
| `installed` | `[]` | 自定义插件的完整清单，最多 24 个。预装插件由应用提供。 |
| `catalog` | `"mediaagent.catalog"` | 选择一个授权资源目录插件。填 `"off"` 停用。服务地址和凭据由管理员另行配置。 |
| `filters` | `[]` | 按顺序列出启用的忽略插件标识。先看个人规则，再取首个匹配的插件。 |

## `[preferences]`

`ignore` 是新方案按顺序检查的忽略规则列表。默认启用样片（`sample`）、预告片（`trailer`）和花絮目录（`extras`）。设为 `[]` 会关闭个人规则和默认规则。若要检查每一部视频，还需在「设置 → 系统 → 插件」停用忽略插件。每个视频只记录第一个匹配的规则。已有方案保留原来的文件选择，重新生成方案才会重新检查。

```toml
[preferences]
ignore = [
  {kind = "sample"}, {kind = "trailer"}, {kind = "extras"},
  {kind = "folder", value = "幕后访谈", source = "downloads"},
  {kind = "suffix", value = ".花絮"}
]
```

`folder` 按完整文件夹名匹配，`suffix` 按扩展名前的结尾文字匹配。两者都忽略大小写。自定义规则的 `source` 可指定一个已有源名，留空时请省略这个键。最多 64 条规则。每条自定义规则的 `value` 为 1 至 64 个字符，支持文字、数字、内部空格、点、短横线和下划线，至少含一个文字或数字。无需填写路径、通配符或正则表达式。

**记住作品和目标季。** `corrections` 默认为 `[]`，最多 256 条。建议在审阅视频时[预览并保存规则](../guides/automation-and-approval.md#让下一集跟着这次修正走)。保存只影响新方案。下面的两条规则放在同一个 `[preferences]` 表内。

```toml
corrections = [
  {source = "downloads", pattern = "Show.2023.S01E{episode}", type = "tv", tmdb_id = 123, title = "示例剧集", year = 2023, season = 2},
  {source = "downloads", pattern = "Dune.2021", type = "movie", tmdb_id = 438631, title = "沙丘", year = 2021}
]
```

- `source` 是已有源目录的名称。若把同名来源改到另一个目录，请先检查该来源的规则。
- `pattern` 匹配去掉扩展名的完整文件名，忽略大小写，保留年份、原季号和其他标记。剧集用 `{episode}` 表示从文件名读取的单集或连续两集，目标季 `season` 为 0 至 99。电影无此字段。不能用通配符匹配整批影片。
- `title` 和 `year` 用于显示。整理时会按 `type` 和 `tmdb_id` 重新核验作品及季集。命中多条、与忽略规则或已确认的文件身份冲突时，需要人工核对。选库另见 `library.exceptions`。

**按作品资料选库。** `categories` 为空时按原来的媒体库例外和默认库选择。最多 64 条，按顺序使用第一条符合类型和条件的规则。每条的 `library` 必须是已登记的库名，至少指定以下一项。每组最多 32 个不重复的值。同组匹配任一值，不同组需同时匹配。

- `genres` 使用 TMDB 类型编号，例如动画是 `[16]`。
- `countries` 使用两位大写地区代码，例如 `["JP"]`。
- `languages` 使用原始语言的两位小写代码，例如 `["zh", "cn"]`。

**只改文件名。** `movie` 默认是 `{title} ({year}){edition}`，`tv` 默认是 `{title} ({year}) - S{season}{episodes}`。保留 `{title}` 或 `{tmdb_id}`，剧集还需保留季和集。可选 `{quality}` 显示视频宽高。不要写目录和扩展名。

假设已有名为 `Anime` 的剧集库。试算时换成真实的 TMDB 编号和任务编号，保存时用刚看到的版本替换 `REVISION`。每次保存后版本都会变化。

```sh
mediaagent library categories
mediaagent library categories --preset animation --library Anime --kind tv --tmdb-id 19
mediaagent library categories --preset animation --library Anime --save --revision REVISION
mediaagent library naming tv --template '{title} - S{season}{episodes} [{quality}]' --job JOB_ID --index 0
mediaagent library naming tv --template '{title} - S{season}{episodes} [{quality}]' --save --revision REVISION
```

替换或删除分类用 `--at N` 或 `--remove N`，从 1 开始。自定义条件可用 `--genres`、`--countries`、`--languages`。命名可用 `--reset` 重设。以上修改都需加 `--save --revision REVISION` 才写入。[选库和命名示例](../guides/automation-and-approval.md#动画想单独放一个库)

## `[automation]`

| 键 | 默认 | 说明 |
|---|---|---|
| `mode` | `"plan"` | `consult`、`plan`、`managed` 或 `autonomous` |
| `approval` | 按模式 | 默认审批方式：`manual` 或 `auto`。未设置时 `managed`、`autonomous` 为 `auto`，其他为 `manual` |
| `execution` | `"dry_run"` | 默认执行方式：`dry_run`（只预演）或 `apply`（批准后建链）。从 v0.2.0 起生效。v0.1.0 默认 `apply`，试用时请显式设为 `dry_run` |
| `sync_downloads` | `true` | 常驻服务是否每轮轮询 qBittorrent |
| `triggers` | `[]` | 按事件和来源设置整理规则，最多 64 条。多条规则同时匹配时，按第一条处理。 |
| `schedules` | `[]` | 定时扫描，最多 64 条，见下 |
| `scan_sources` | `[]` | 每轮检查的下载目录，填写源标识列表 |
| `scan_min_age` | `60` | 扫描前等待文件稳定（秒），跳过最近修改过的文件 |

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
| `every_seconds` | 扫描间隔，最短 60 秒，最长 366 天（31,622,400 秒） |

详见 [自动化与审批](../guides/automation-and-approval.md)。

## `[permissions]`

均为布尔值，默认 `false`。`consult` 模式下全部视为关闭。

| 键 | 允许 | 可通过提案开启 |
|---|---|---|
| `copy_files` | 复制视频和配对字幕 | 否 |
| `move_files` | 移动本地原件，每次单独批准 | 否 |
| `organize_in_place` | 逐项预览后在子媒体库同一目录改名 | 否 |
| `create_links` | 在媒体库创建链接，也可回滚这些链接 | 是 |
| `copy_subtitles` | 复制补充字幕到媒体库 | 是 |
| `scrape_metadata` | 用内置 TMDB 写入资料和海报，或请求 TMM 刮削 | 是 |
| `refresh_plex` | 刷新已连接的 Plex、Jellyfin 或 Emby 媒体库 | 是 |
| `migrate_links` | 更改已有文件的链接方式 | 否 |
| `submit_downloads` | 为已授权的资源添加新的下载任务 | 否 |
| `auto_execute_tasks` | 目标任务可单独选择直接整理，在 `managed`、`autonomous` 模式下用 `auto` + `apply` 覆盖对应触发器的有效默认策略 | 是 |

## 命名媒体库

一个媒体库目录可以包含多个电影库和剧集库。用 `library.libraries` 列出各库，`library.defaults.movie` 和 `library.defaults.tv` 指定默认库，`library.exceptions` 保存例外。名称用于引用，文件夹是媒体库目录下的相对路径。每种内容类型至少需要一个媒体库。省略默认选择时，使用列表中该类型的第一项。

```toml
[library]
path = "/data/media"
libraries = [
  { name = "电影", type = "movie", folder = "Movies" },
  { name = "电视剧", type = "tv", folder = "TV Shows" },
  { name = "动画", type = "tv", folder = "Anime", plex_section = 3 },
]
defaults = { movie = "电影", tv = "电视剧" }
exceptions = [{ library = "动画", type = "tv", tmdb_id = 19 }]
```

例外最多 64 条，从上到下使用第一条匹配项。可按作品编号和下载目录标识匹配。类型来自目标媒体库。Plex 按文件夹路径匹配分区，未匹配时可在库上填写正整数分区编号 `plex_section`。

旧配置中的 `destinations` 在读取时沿用原目录，首次写入设置时将电影与剧集默认库、已有去向和 Plex 分区转换为媒体库设置。如果旧规则没有指定内容类型，或电影和剧集共用同一目标文件夹，原规则列表会以只读方式保留。保存媒体库布局后，仍先按原顺序匹配这些规则，再使用新布局。迁移不修改已有影片、字幕、海报和 NFO。

## `[qbittorrent.实例名]`

| 键 | 说明 |
|---|---|
| `type` | `qbittorrent`（默认）、`transmission` 或 `deluge`。每个实例独立设置 |
| `url` / `url_env` | 下载器 Web 地址，Transmission 支持直接填写 RPC 地址 |
| `username_env` / `username_file`，`password_env` / `password_file` | qBittorrent 和 Transmission 可以同时省略两项以免登录。Deluge Web 只需密码 |
| `mappings` | 路径映射列表，每项 `{ remote = "qBittorrent 报告的保存路径前缀", source = "源标识" }`。通过配置提案提交时最多 32 项 |
| `category` | 可选。仅 qBittorrent 支持。只处理该分类的种子，授权下载也提交到该分类 |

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
| `pending_wait_minutes` | `10` | 等待刮削资料的最长时间（分钟），须为正整数 |

命令行方式（未设置 `url` 和 `url_env` 时）：

| 键 | 默认 | 说明 |
|---|---|---|
| `executable` | — | TMM 可执行文件路径 |
| `timeout` | `600` | 每次运行的超时（秒） |

## `[plex]`

| 键 | 说明 |
|---|---|
| `type` | `plex`（默认）、`jellyfin` 或 `emby`。同一时间连接一台媒体服务器 |
| `url` / `url_env` | 媒体服务器地址 |
| `token_env` / `token_file` | 该服务器的访问令牌或 API 密钥引用 |
| `visible_root` | 服务器看到的媒体库根路径 |

## `[intelligence]`

| 键 | 说明 |
|---|---|
| `default` | 默认后端名称 |
| `routing` | 按用途指定后端：`chat`、`recognition`（单个文件）、`complex_collection`（多个视频的合集） |
| `fallback` | `{ 主后端 = ["备用后端", ...] }`，识别任务在后端不可用或额度不足时依次尝试。聊天始终使用指定的聊天后端 |
| `reviewer` | 可选的独立复核后端，必须与规划用的后端及其备用后端都不同 |

每种用途优先使用显式路由，然后使用 `default`。两项都未填写时，只有一个后端就自动选用，有多个则需要选择。添加第二个后端时，原先依赖唯一后端的用途会通过 `default` 继续使用第一个后端。在网页选择「测试并使用」会将对话切换到新后端。用 `mediaagent config show` 查看对话后端及其选择依据。

`[intelligence.backends.名称]`：

| 键 | 默认 | 说明 |
|---|---|---|
| `type` | — | `model_api` |
| `provider` | 见下文 | 模型接口，可选 `openai`、`ollama` 或 `anthropic` |
| `url` / `url_env` | 按预设或接口 | 接口地址或提供地址的环境变量名称 |
| `key_env` / `key_file` | — | API 密钥引用。Ollama 可省略密钥 |
| `model` / `model_env` | — | 模型 ID |
| `preset` | — | 提供商预设。省略地址时提供默认地址和默认接口 |
| `request_timeout` | `30` | 单次请求超时（秒） |
| `context_chars` | `16000` | 上下文字符上限 |
| `max_tokens` | `1500` | 每次回复的 token 上限 |
| `max_turns` | `6`（聊天 `10`） | 每次判断的轮次上限 |
| `max_tool_calls` | `12`（聊天 `24`） | 每次判断的工具调用上限 |
| `deadline` | `120` | 每次判断的总时长上限（秒） |

设置了 `url` 或 `url_env` 时，接口由 `provider` 决定，省略时使用 `openai`。例如，自定义网关同时设置了 `preset = "anthropic"` 和 `url`，若要使用 Anthropic 接口，还需设置 `provider = "anthropic"`。两个地址字段都省略时，使用预设的地址和默认接口；若也未选预设，则使用 `provider` 对应的默认地址，接口默认为 `openai`。

用 `mediaagent models presets` 查看预设。运行 `mediaagent models list --preset deepseek` 临时输入密钥并列出模型。智谱返回 `status: not_supported` 和空列表，可以直接手填模型名称。OpenRouter 列表支持匿名读取。下面的命令在终端隐藏读取密钥，先验证工具调用，再把整段配置保存为一条历史记录。

```sh
mediaagent models add main --preset deepseek --model deepseek-chat
mediaagent config set intelligence.routing.chat main
mediaagent models list main
mediaagent models test main
mediaagent credentials set model main
```

新增后端时，服务为密钥创建独立文件，配置和历史只保存引用。测试失败会清理本次候选文件。网页新增使用 `POST /api/models/add/{name}`，正文包含 `preset` 或 `provider`、`model`、`key`，可选 `url` 和 `limits`。临时模型列表使用 `POST /api/models/list`，同样接受预设或接口、地址和密钥。两个端点都要求登录、CSRF 令牌及近期密码确认。换密钥使用 `POST /api/credentials/model/{name}`，正文包含 `key` 和页面的 `expected_revision`。若配置已发生变化，服务会在连接测试前拒绝本次更换。「测试并使用」新增时还会传入 `use_for_chat: true` 和页面的 `expected_revision`。选择已有后端时向同一凭据更新端点提交 `settings`（只含改动的 `url`、`model`、`preset`）、`expected_revision` 和可选的新密钥。后端验证候选配置后，在同一次写入中选择对话路由。

已绑定密钥的后端修改接口、地址或模型时会重新测试。网页重定向密钥前需核对并允许发送至显示的端点并确认密码，CLI 必须显式传入 `--confirm-redirect ENDPOINT`。连接结果的 `code` 为 `ok`、`auth_failed`、`model_not_found`、`no_tool_call`（模型直接回答）、`no_tool_support`、`unreachable` 或 `invalid_response`，`message` 按界面语言显示说明。配置中的路由和备用名称必须存在。路由更新在下一次调用时生效。

## 模型用量与单价

`[pricing]` 中的 `fetch` 默认为 `true`。在 `pricing.overrides` 中按提供商和模型保存覆盖单价。

`mediaagent usage --by model` 按提供商和模型汇总，`--by purpose` 区分聊天、识别和复核。日期按 UTC 计算，起止日都计入。最近 180 天保留逐请求明细。读取或记录用量时，每个 UTC 日最多归档一次，较早的请求按日汇总。每轮请求单独计数，包括失败和未报告 token 的请求。汇总的 `input_tokens` 包含缓存读写，另列 `cache_read_tokens`、`cache_creation_tokens`。某列全部缺失时返回 `null`。`estimated_cost` 是有价格和用量部分的美元小计，`unknown_price` 和 `unknown_tokens` 表示有遗漏。「首页」可从 `usage_summary` 的 `today` 和 `month` 读取对应汇总。

```toml
[pricing]
fetch = true

[pricing.overrides."deepseek/deepseek-chat"]
input = 0.30
output = 1.20
cache_read = 0.03
```

覆盖键使用用量报告中的“提供商/模型”，单价单位均为美元／百万 token。可分别填写 `input`、`output`、`cache_read`、`cache_write`。覆盖值优先，有用量但缺少单价的分项列在 `unknown_price_components` 中，其余分项照常计费。Ollama 默认免费。

价格来自 OpenRouter 公开模型列表。仅管理员读取用量或单价、或调用 `refresh_model_prices` 时才检查缓存。每 24 小时最多请求一次，刷新失败保留上次有效价格。设置 `fetch = false` 可关闭联网并只使用自定义单价和 Ollama 默认单价。通过实际接口地址识别提供商，自定义代理可在 `custom/模型名` 下填写单价。无法匹配时显示未知价格。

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
| `MEDIAAGENT_STORAGE` | Compose 挂载到 `/data` 的宿主机目录，其中包含 `downloads` 和 `media` |
| `MEDIAAGENT_UID`、`MEDIAAGENT_GID` | Compose 中容器的运行用户，默认 1000 |
| `PYTHON_IMAGE` | 从源码构建时使用的 Python 基础镜像 |
| `MEDIAAGENT_DSH_RUNNER_KEY`、`MEDIAAGENT_CODEX_RUNNER_KEY`、`MEDIAAGENT_CLAUDE_RUNNER_KEY` | 各 harness 的 runner 密钥 |
| `DSH_MESSAGES_BASE_URL` | DSH 使用的 Anthropic Messages 接口地址，留空为官方地址 |
| `MEDIAAGENT_GOAL_MCP_URL` | 须与 `[goals] mcp_url` 完全一致，默认 `https://goal-mcp:8765/mcp` |
| `CODEX_HARNESS_VERSION`、`CLAUDE_HARNESS_VERSION`、`DSH_HARNESS_VERSION` | 构建 harness 镜像时使用的版本 |
| `CODEX_HARNESS_MODEL`、`CLAUDE_HARNESS_MODEL` | Codex、Claude Code 使用的模型 |
| `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`ANTHROPIC_API_KEY`、`ANTHROPIC_BASE_URL`、`DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL` | 传给对应 harness 容器的模型凭据和地址 |

其他变量名（如 `TMM_API_KEY`、`QBIT_NAS1_USER`）由配置中的 `*_env` 键决定。

在「设置 → AI 助手 → 高级」中点击「立即刷新价格」可以立即重新请求价格。关闭价格拉取时，手动刷新也不会访问 OpenRouter。
