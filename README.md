# MediaAgent

MediaAgent 发现已完成的下载，核对媒体身份，生成可审阅的归档计划，并按策略建链、调用 TMM 和检查 Plex 入库。存量迁移使用硬链接的设备号和 inode 关联源文件，保留现有媒体路径。

## Docker Compose 部署

正式版本可在 GitHub Release 下载 `MediaAgent-deploy-版本.tar.gz`。解压后配置挂载路径、`config.toml` 和 `.env`，使用 `docker compose up -d` 启动。部署包的 Compose 指向按摘要固定的 Linux amd64 镜像。下文同时提供从源码构建的方法。

在 Linux NAS 或 Linux 服务器上准备 Docker Engine 和 Compose。已经运行的 qBittorrent、TMM 和 Plex 独立管理。容器通过配置指定的 URL 访问它们。宿主机端点可使用 `host.docker.internal`，其他容器可使用它们所在网络的可解析地址。

```sh
cp config.example.toml config.toml
cp .env.example .env
mkdir -p state private
chmod 700 private
docker compose config --quiet
docker compose up --build -d
docker compose exec mediaagent mediaagent storage
```

启动前填好 `config.toml` 和 `.env`，让 `state` 和媒体库可由指定 UID/GID 写入。示例绑定两台 NAS、归档和媒体库，按实际存储修改 Compose 和配置，并在实际挂载上创建挂载标记。下载与归档源在容器中只读。TMM 推荐使用 v5.3.5+ HTTP API，Plex 和 TMM 必须看到对应的源与媒体库目录。

下面的操作示例通过 `docker compose exec mediaagent sh` 进入容器后运行。也可用 `docker compose exec mediaagent` 执行单条命令。JSON 文件可放在状态目录，通过 `/config/state` 读取。

### 从 AI 配置开始

如果要先进入聊天，在 `config.toml` 中只配置模型，把模型参数和密钥填到 `.env`。下面以 DeepSeek 的 OpenAI 兼容接口为例。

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

```sh
mkdir -p state private
chmod 700 private
docker compose --profile bootstrap up --build -d bootstrap
docker compose exec bootstrap mediaagent chat '我要接入另一台主机上的 TMM'
```

`private` 目录由 Compose 使用的 UID/GID 管理。用回复中的 `session` 继续对话。聊天默认只提交整理预演，明确指定 `--execution apply` 时会创建待审批任务。相同 `session` 和 `--turn` 可用于重试。`steps` 记录实际工具调用和创建的任务或提案 ID。

聊天可以提出下载器、TMM、Plex、存储、自动化和目的地配置。检查提案的 `before` 和 `after`。对照提案中生成的文件引用，用交互终端录入凭据，再审核并应用配置。值会写入本地 `private`，聊天、MCP 和配置数据库只使用引用。

```sh
mediaagent call get_setup_proposal --args '{"proposal_id":"PROPOSAL_ID"}'
mediaagent private-input CREDENTIAL_REFERENCE
mediaagent call approve_setup --args '{"proposal_id":"PROPOSAL_ID"}'
mediaagent call rollback_setup --args '{"proposal_id":"PROPOSAL_ID"}'
```

首次为 qBittorrent 提案时可以先配 URL 和账号密码，连通后再通过选定种子的文件清单验证映射。TMM 的 HTTP 连通检查与远端媒体路径验证分别显示。接入媒体存储时，审查实际 Compose 绑定，停止 `bootstrap` 后运行正常的 `mediaagent` 服务。两者共享状态目录和已批准的配置。媒体写入、刮削和刷新等权限可通过待审提案或 TOML 配置。

### Docker、主机和 SMB 路径

在有权限的 Docker 宿主机上收集指定容器的挂载记录。例子里的服务名称对应 MediaAgent、qBittorrent 实例 `nas` 和 Plex。

```sh
mediaagent collect-mounts nas mediaagent=mediaagent qbit.nas=qbittorrent plex=plex
```

每条证据包含 `service`、`storage`、`physical` 和 `visible`。同一个存储目录才使用同一个 `storage` 标识。对于宿主机进程或远程 TMM，补充它实际看到的路径。比如 TMM 用 SMB 访问 NAS 媒体库时，记录 `physical = /srv/media/library` 和 `visible = \\nas\Documents\link_plex`。把证据列表传给 `propose_service`，参数为 `kind=mounts`、`name=default`、`settings={"mounts":[...]}`，审查后应用。也可在 TOML 中用 `[[path_evidence.mounts]]` 提供同样的记录。MediaAgent 容器无需挂载 Docker socket。

`inspect_paths` 给出每个服务的候选路径和 MediaAgent 内的挂载 ID。`inspect_qbit_paths` 用指定种子抽样核对远程文件名和大小。在 Plex 或 TMM 的实际运行环境执行 `mediaagent path-sample ABSOLUTE_VIDEO_PATH`，再将收据传给 `verify_path_sample`，可核对候选路径能否读到同一份视频。检查软链接使用该服务视角中的链接路径作样本。硬链接在不同挂载 ID 上无法建链。同一挂载的最终验证在实际执行时完成。

## 下载与归档

```sh
mediaagent sync
mediaagent jobs list
mediaagent serve
mediaagent jobs pending
mediaagent show PLAN_ID
mediaagent jobs resume JOB_ID --approve
mediaagent jobs status JOB_ID
```

配置 qBittorrent 分类和每个实例的远端路径映射。同步可反复运行，文件清单相同的完成事件共享同一任务。若下载完成钩子已在运行 Compose 的宿主机上执行，可调用 `docker compose exec -T mediaagent mediaagent notify nas1 %I`。常驻服务会定期同步补漏。配置 `scan_sources` 可扫描专用投递目录。把扫描源设为稳定的投递位置，活跃下载目录使用 qBittorrent 完成状态。

`mediaagent scan` 输出源引用和指纹。也可准备引用清单 `[{"root":"nas1","path":"Film.2024.mkv"}]`，通过 `mediaagent plan files.json` 规划。人工纠错文件使用 `[{"index":0,"type":"movie","tmdb_id":123}]` 或剧集字段 `season` 和 `episodes`。人工纠错由 TMDB 验证。通过本地 `mediaagent jobs resume JOB_ID --mappings mappings.json` 确认的映射会保存，供相同文件后续规划复用。`mediaagent goal "整理这一季" --files files.json` 提交自然语言目标，配置模型后端后可处理未决映射。

识别由 MediaAgent 负责。人工确认过的映射直接采用。文件名规则只提出候选，候选还要经过 TMDB 核对。以下情况不直接采用规则结果：

- TMDB 中不存在规则解析出的季集
- 第 0 季（特别篇）
- TMDB 为该剧登记了替代编号（绝对集数、DVD 顺序等）

这些候选会连同规则猜测和风险原因交给模型后端复核。未配置后端时转为人工确认。同一合集中只要有一个文件需要后端判断，整个合集都交给后端，以便发现集数偏移。后端可以查询 TMDB 剧集分组，把发布组的编号换算成 TMDB 季集。

合集中只有部分文件能确认时，已核实的文件照常整理，其余文件留在下载目录，并列入计划 `notes.needs_review`（附原因和说明），任务不再因此整体停在 `NEEDS_INPUT`。无剧情的附加内容（Logo、Menu、NCOP/NCED、PV/CM、Preview、TV-SPOT 等）在后端判为附加内容且文件名可佐证时直接跳过，记入 `notes.skipped_sources`；缺少佐证的跳过同样列入 `needs_review`，原因为 `unverified_supplement`。配置了独立复核后端时，部分结果也要先经复核同意；复核有异议时整个合集仍等待人工确认。后端没有核实任何作品时，任务照旧等待人工确认。后端给出的映射未通过 TMDB 核验（如缺少 ID、季集不存在、一个文件超过两集）时，MediaAgent 把核验错误交回后端修正一次，`decision.correction` 记录修正结果。后端耗尽工具、轮次或时间预算时，规划自动重试一次，仍未完成才等待人工确认。模型服务返回 HTTP 402（余额或额度不足）时，任务以 `remote_quota` 等待 30 分钟后重试，不消耗重试次数，充值后自动继续；配置了备用后端时先切换到备用后端。TMDB 默认不整理成人条目，需要时设置 `[tmdb] include_adult = true`。关闭时搜索结果只列出成人条目的 ID 和标题并标记 `excluded`：文件名规则恰好对应这类条目时直接跳过，不调用后端；后端认出这类条目时停止搜索并以 `adult_content` 跳过，MediaAgent 向 TMDB 核实该条目确为成人条目后才接受。跳过的文件留在下载目录，记录在 `skipped_sources`。`[recognition] verify` 有三个取值：`auto` 为默认；`always` 让所有规则结果都经后端确认；`never` 直接信任规则。任务状态的 `decision.rule_hints` 记录每个文件未被直接采用的原因。

新剧集会放进库中该剧已有的目录，沿用原有的季目录命名。已有目录按 `tvshow.nfo` 的 TMDB ID、目录名中的 `{tmdb-ID}`，或“标题 (年份)”加原名识别。匹配到多个目录时使用默认布局，并在计划的 `notes` 中列出这些目录。

归档查重缓存作品目录信息，任务验证时实时扫描匹配到的剧或电影。冲突版本及路径记录在任务计划的 `skipped` 中。一个任务中确认缺失的集仍然可以继续。写入前重新验证现有文件，歧义映射需要复核。旧库中无法归属到作品的非常规目录可以对指定计划按需运行 `mediaagent validate PLAN_ID --full-scan`。

开启建链、刮削和刷新授权并设为 `managed` 后，运行时按任务阶段继续执行。TMM 通过 CLI 或 HTTP 更新及刮削新增项，随后检查 NFO 身份。HTTP 任务入队后由持久任务轮询状态，完成前暂停后续步骤。

建链时，MediaAgent 在作品目录写入只含 TMDB ID 的种子 NFO，交给 TMM 已核实的身份，TMM 按 ID 刮削，不再按目录标题重新搜索。已有 NFO 不会被替换，种子 NFO 不计为刮削结果，回滚时删除未改动的种子 NFO。不使用 TMM 时，可用 `[library] seed_nfo` 控制。

刮削未完成时，MediaAgent 最多再提交两次，重试时让 TMM 重读 NFO。仍然失败时，任务以 `NEEDS_INPUT` 保留在刮削步骤，供人工修正后用 `jobs resume` 继续。

`[library] language`（如 `zh-CN`）是整个库的元数据语言，未设置时使用 `[tmdb] language`。TMDB 查询和目标命名都使用它。TMM 的刮削语言应与它一致，`setup_status` 的 `metadata_language` 给出对应的 TMM 设置。刮削后的标题与该语言不一致时，任务状态记录 `metadata_language` 警告。Plex 检查条目路径和 TMDB GUID，真实播放、转码与观看进度在试点验收中检查。TMM 和 Plex 配置依据各自文档和实际版本。[TMM CLI](https://www.tinymediamanager.org/docs/commandline) · [Plex 媒体迁移](https://support.plex.tv/articles/201154537-move-media-content-to-a-new-location/)

## 存量迁移

1. 备份 Plex、TMM 和实体媒体，记录试点条目的 Plex ID、匹配和观看进度。暂停自动扫描、清空回收站、重命名和移动或删除源文件的操作。
2. 用 `docker compose stop mediaagent` 暂停常驻任务。迁移期间用 `docker compose run --rm --no-deps mediaagent` 执行单条命令，例如 `docker compose run --rm --no-deps mediaagent migrate --to symlink --limit 20`。检查 `items` 和 `skipped`，改动权限后重新生成计划。
3. 开启 `migrate_links` 后，运行 `mediaagent validate PLAN_ID` 和 `mediaagent apply PLAN_ID`。迁移在同目录原子替换，源文件仍由原来的位置管理。
4. 运行 `mediaagent check` 检查符号链接，用 Plex 账户测试实际可读性、字幕、播放、转码及观看状态。需要撤回时运行 `mediaagent rollback PLAN_ID`。回滚依赖源文件仍在，回滚后核对同设备和 inode。
5. 试点通过后逐批执行。存储标记缺失时暂停相关操作。保留无源、源不唯一、已有软链及其他异常项。验证完成后运行 `docker compose up -d` 恢复常驻任务。

源与媒体目录的相对拓扑必须对 Plex、TMM、容器和宿主机一致。挂载重新连接后应重新检查服务所见目录，必要时重启容器。

## Agent 接入

`docker compose exec -T mediaagent mediaagent mcp` 提供 STDIO，`mediaagent call CAPABILITY --args JSON` 调用共享能力服务。MCP 可提交目标和计划，人工批准通过 CLI。API 后端支持 Ollama 的 OpenAI 兼容端点、OpenAI 兼容 API 和 Anthropic。高层目标可交给独立容器中的 DSH、Codex 或 Claude Code。官方客户端通过当前 Goal 的 MCP 会话查证并提议子任务，会话结束或超时后令牌失效。

### 用官方 harness 派发目标

在 `config.toml` 启用示例的 `[goals]`、所选的 `[goals.backends.*]` 和 `[goal_mcp]`。将包含 `goal-mcp` 主机名的服务证书放在 `tls/cert.pem`，私钥放在 `tls/key.pem`，签发 CA 放在 `tls/ca.pem`。在 `.env` 填写所选模型的密钥和独立 runner 密钥（至少 32 个字符）。DSH 自定义地址使用 `DSH_MESSAGES_BASE_URL`，对应 Anthropic Messages 接口。

```sh
docker compose --profile goals --profile dsh up --build -d
docker compose exec mediaagent mediaagent goal '整理附件中的下载，列出待决定的文件' --harness dsh --files /config/state/refs.json --execution dry_run
docker compose exec mediaagent mediaagent goals status GOAL_ID
```

`refs.json` 接受源文件引用，例如 `[{"root":"nas1","path":"Season 1/E01.mkv"}]`。状态中的 `children` 列出已提交的任务，`pending` 列出需要处理的文件、任务和提案。对于选择 `apply` 的目标，通过 `mediaagent jobs resume JOB_ID --approve` 批准整理任务，通过 `mediaagent goals approve GOAL_ID PROPOSAL_ID` 批准具体的转换、字幕或下载提案。预演目标获准后仍保持预演。

HTTP 客户端可选用 `mcp` Compose 配置文件组。将证书和私钥分别放到本地 `tls/cert.pem` 和 `tls/key.pem`，让容器 UID 可以读取，并按示例启用 `[mcp]` 和 `MEDIAAGENT_MCP_TOKEN`。运行 `docker compose --profile mcp up -d` 后，通过 TLS 连接 `/mcp` 并发送 `Authorization: Bearer <token>`。端口默认仅发布到宿主机回环地址，通过隧道连接或按部署网络调整端口绑定。

## 字幕

`subtitle_inventory` 分页列出指定库目录缺少的外置简中或繁中字幕。对具体视频可用 `probe_subtitle_tracks` 核对内嵌轨。通用中文轨标签需要结合轨道名称判断简繁。通过 `discover_subtitles` 查找下载目录中的字幕和压缩包，也可把本地文件从标准输入上传。

```sh
docker compose exec -T mediaagent mediaagent attach-subtitle subtitles.7z --stdin < subtitles.7z
```

把返回的 `root` 和 `path` 保存到引用清单，在 `mediaagent chat '把这些字幕匹配到现有剧集' --files refs.json` 中使用。聊天可检查多个压缩包，按真实库内视频路径生成字幕预演计划。人工确认季集、语言和片源版本后，开启 `[permissions] copy_subtitles = true` 并生成计划，通过 `mediaagent call apply_subtitle_plan --args '{"plan_id":"PLAN_ID"}'` 执行。现有同名字幕内容不同时会保留原文件。输出如 `剧名.S01E01.zh-CN.ass` 和 `剧名.S01E01.zh-TW.ass`。只复制独立字幕文件，下载内容和压缩包继续保留在原处。

## 授权下载

默认关闭下载提交。配置 `resource_source` 和 `download_policy` 后，通过本地 CLI 调用 `mediaagent call submit_downloads --args '{"resource_id":"example"}'`。受信任的资源服务应提供 `GET /search?q=...&limit=...`（返回 `{"items":[...]}`）以及 `GET /items/{id}`（返回 `id`、`authorized`、`size`、`quality` 和 `magnet`）。详情服务负责真实、合法的授权和准确的文件大小。当前提交接口只接收带十六进制 v1 信息哈希的磁力链接，跟踪器在受信任的 qBittorrent 实例上配置。服务验证配置指定的实例、目录、剩余空间和质量后提交，下载等待期间无需调用智能后端。

## 许可证

MediaAgent 自有代码采用 Apache License 2.0。版权声明见 [NOTICE](NOTICE)，许可条款见 [LICENSE](LICENSE)。集成服务及镜像内的第三方软件依各自条款提供。
