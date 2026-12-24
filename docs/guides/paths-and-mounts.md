# 路径与挂载

[English](paths-and-mounts.en.md) · [用户手册](../README.md)

## 我需要填几个目录

先在 NAS 上找两个位置。**源目录**里能找到原文件，**媒体库目录**里能看到整理后的电影库和剧集库。两边请分开放。用下载器时，它保存影片的文件夹就是一个源目录。自己放文件的文件夹也可以作为源目录。

举个例子，下载器能找到 `/downloads/沙丘.2021.mkv`，MediaAgent 能找到 `/volume1/downloads/沙丘.2021.mkv`。如果是同一个文件，只要在「设置 → 下载器」里对应好这两个名称。看到的路径不同，也不用搬动文件。

| 遇到的情况 | 先检查哪里 |
|---|---|
| 下载完成了，MediaAgent 找不到原文件 | [核对下载器的保存位置](#检测-qbittorrent-路径映射) |
| 已整理，Plex 里没出现 | [核对 Plex 能看到的媒体库目录](#检测-plex-媒体库根目录) |
| Plex 里能看到电影，播放时打不开 | 用软链接时，播放器所在的服务器还要能沿链接读到源文件。看下面的挂载方式 |
| 想用硬链接，但检查不通过 | [把两个目录的共同上级一次挂载进容器](../getting-started/deploy.md#推荐的存储布局) |

## 连接下载器和媒体服务器

只整理自己放进源目录的文件，可以跳过下载器。只想让播放器自行扫描，可以跳过媒体服务器。

| 在设置里选择 | 连接时准备什么 | 能做什么 |
|---|---|---|
| qBittorrent | Web UI 地址和登录信息 | 接收完成任务，按分类和标签筛选，提交已授权的下载 |
| Transmission | Web 地址，常用端口 9091。启用登录时填用户名和密码，否则选免登录 | 读取已完成任务中选中的文件 |
| Deluge | Web 地址，常用端口 8112。先在 Deluge Web 里连上下载服务，再填 Web 密码 | 读取已完成任务中选中的文件 |
| Plex | 地址和访问令牌 | 刷新指定库，检查影片是否出现 |
| Jellyfin 或 Emby | 服务器地址和 API 密钥，常用端口 8096 | 刷新指定库，检查影片是否出现 |

1. 在「设置 → 下载器」添加连接，给每台下载器起一个不同的名字。让它完成一部影片，再检测保存位置。核对文件名、大小和源目录后保存。Transmission 和 Deluge 不能按分类或标签筛选，依赖这些条件的任务不会自动放行。
2. 在「设置 → 媒体服务器和刮削」选一台媒体服务器。到「媒体库」按类型对应好各个库。空库暂时没有样本可供检测，可以先在服务器上扫描一部现有影片。
3. 先用一部影片试整理。在任务里检查最终路径和收录结果。如果播放器能看到影片却打不开，请检查播放器对该路径的读取权限。

切换服务器前先解除旧库关联，再填写新密钥并重新选库。检查地址时，容器里的 `localhost` 指向容器自身。

命令行也可以连接。把下面的地址换成自己的地址。密码和密钥按提示输入，免登录的 Transmission 才加 `--anonymous`。

```sh
mediaagent services add transmission home --url http://transmission:9091
mediaagent services detect-paths downloader.home --folders
mediaagent services add jellyfin default --url http://jellyfin:8096
mediaagent services detect-paths server --sections
```

## 基本原则

- 下载目录和媒体库最好放在同一个存储卷和同一个上级目录下，并让各服务用相同路径挂载，见[推荐的存储布局](../getting-started/deploy.md#推荐的存储布局)。不在一起时只能使用符号链接，并需要按本页核对各服务的路径。
- **软链接**指向源目录里的视频。要通过软链接打开视频的程序都要能看到源目录和媒体库目录，并且两个目录的相对位置要与 MediaAgent 看到的一致。源目录可以只读，媒体库目录需要可写。移动或删除原视频会让软链接失效。
- **硬链接**要求两个目录在同一个文件系统里。把它们的共同上级目录一次性可写挂载给 MediaAgent。播放器只需要能读到媒体库里的文件。
- 挂载重新连接（例如 NAS 重启、SMB 断开）后，应重新检查各服务看到的目录，必要时重启容器。存储标记缺失时，相关操作会暂停。

## 最简单的情况：只配置下载器映射

所有服务看到的路径都相同，或者只有 qBittorrent 的路径不同时，在 `[qbittorrent.实例名]` 中配置 `mappings` 即可：

```toml
mappings = [{ remote = "/downloads", source = "nas1" }]
```

`remote` 是 qBittorrent 报告的保存路径前缀，`source` 是 `[sources]` 中的源标识。Plex 看到的媒体库位置不同时，可以设置 `[plex] visible_root`。要让 TMM 只刮削指定目录，请[验证数据源路径](#验证-tmm-刮削路径)。

## 检测 qBittorrent 路径映射

在「设置 → 下载器」展开 qBittorrent 实例的「高级 · 手动路径映射」，点「自动检测路径映射」。在引导中添加并验证下载器后，会自动检测一次。CLI 先查看建议：

```sh
mediaagent services detect-paths qbittorrent.nas1
```

检测最多取最近 50 个已完成种子，每个查看前 30 项，用文件路径和大小核对下载源。每条建议列出两端的示例路径。至少 3 个不同的视频匹配才标为「可信」，小于 1 MiB 的视频和路径中有样片标记的文件不计入这 3 个。

核对示例后，勾选建议填入表格，再点「保存」。也可以手填，每行输入一个下载器路径前缀，选择对应的下载源。CLI 在原命令后加 `--apply` 只保存可信且无冲突的建议。要替换可疑映射，或让更长的前缀改变现有文件的去向，先核对受影响的路径，再加 `--replace-suspect`。

- **冲突。** 同一路径可能匹配多个下载源，或与其他前缀重叠。按示例核对挂载，再手填正确的一行。旧配置中重复的前缀可以继续读取，保存映射前要合并重复行。
- **未找到。** 先确认至少有一个已完成的下载，并确认 MediaAgent 能在下载源中读到它，再检测或手填。
- **结果不完整。** 达到取样上限、超时或下载源不可读时，只显示已核对的部分。检查挂载和读取权限后重试，仍达上限时手动核对其余路径。

## 检测 Plex 媒体库根目录

在「设置 → 媒体库」核对各媒体库的 Plex 分区，再到「媒体服务器和刮削」点击「检测 Plex 媒体库路径」，也可以运行：

```sh
mediaagent services detect-paths plex
```

MediaAgent 从每个分区最多读取两页，每页最多 100 个条目，两个分区合计最多核对 400 个文件。对每条 Plex 路径，从长到短尝试其中的相对路径，至少保留一级目录和文件名。比如 Plex 收录了 `/video/旧片/春天/正片.mkv`，本地媒体库中有大小相同的 `旧片/春天/正片.mkv`，这个文件对应的前缀就是 `/video`。

所有匹配文件都指向同一前缀时，页面和命令会显示匹配文件数。在网页点击「采用检测结果」后点击「保存」。使用 CLI 时加上 `--apply` 即可保存。更改 Plex 地址或令牌后，请先保存连接，再核对新连接的检测结果。如果两端路径相同，可清除原有的 `plex.visible_root`。每次整理任务都会再次核对 Plex 是否已收录本次整理的文件。

如果出现多个前缀，按列出的文件示例检查挂载。分区为空时，可先整理一个条目，等 Plex 收录后再检测。若已有条目却没有匹配文件，核对路径和大小。指向媒体库根目录以外的软链接不会计入匹配，这时可以手填根目录。达到读取上限仍未找到匹配文件，或读取超时，会提示结果不完整。核对分区、连接和本地挂载后重试，或在连接设置中手填根目录。检测会逐一核对所选分区以及按文件夹匹配到的分区。只配置了一个分区时，也可以单独检测。

## 验证 TMM 刮削路径

在「设置 → 媒体服务器和刮削」的 tinyMediaManager 卡片点「测试刮削」，先看确认框里的影响范围。**测试可能实际写入资料文件和图片。** 默认情况下，TMM 会更新相应类型的全部数据源，给还没有资料的条目补资料。指定一个视频只决定用哪个文件核对结果。此测试需要 HTTP 连接和刮削元数据权限。

想把处理范围限定在新放入的文件夹，请展开「高级」里的「只刮削新放入的文件夹（可选）」，按 TMM 中的电影、剧集数据源填写路径，点「确认数据源路径」。验证会实际测试刮削。看到「已确认」后，后续任务才会按文件夹更新。命令行可以用 `mediaagent services confirm-tmm-path` 验证已保存的路径。

```sh
mediaagent services test-scrape
```

默认选已整理且缺少匹配 NFO 的视频。没有条目时先完成一次整理，目录正被任务使用时等任务结束。CLI 可加 `--item '媒体库内的视频相对路径'` 指定视频。生成或更新匹配的 NFO 表示路径可用。若指定视频原有的 NFO 未更新，本次测试无法判断，可换一个缺少 NFO 的视频。

整理任务提交的目标全部缺少匹配 NFO 时，网页的任务详情和 `mediaagent jobs status JOB_ID` 会提示检查路径。HTTP 模式最多列出 5 个实际提交的目录。将它们与 TMM 的数据源逐项对照，修正 `tmm.visible_root` 或 TMM 的 PathSpace 视图，再用 `mediaagent jobs resume JOB_ID` 继续。只有部分条目缺少 NFO 时，先核对这些条目的身份和刮削结果。

## 收集 Docker 挂载证据

服务较多、路径关系复杂时，可以在有权限的 Docker 宿主机上收集各容器的挂载记录：

```sh
mediaagent collect-mounts nas mediaagent=mediaagent qbit.nas=qbittorrent plex=plex
```

第一个参数是存储标识，后面每项为 `服务名=容器名`。上例中服务名对应 MediaAgent、qBittorrent 实例 `nas` 和 Plex；qBittorrent 的服务名写成 `qbit.实例名`。命令只调用 `docker inspect` 读取挂载列表，不读取容器环境变量，并会去掉配置、状态、凭据和证书相关的挂载。MediaAgent 容器本身不需要挂载 Docker socket，这条命令应在宿主机上运行。

每条证据包含四个字段：

| 字段 | 含义 |
|---|---|
| `service` | 服务名，如 `mediaagent`、`qbit.nas`、`plex`、`tmm` |
| `storage` | 存储标识。只有同一个存储目录才使用同一个标识 |
| `physical` | 存储上的实际路径 |
| `visible` | 该服务看到的路径 |

## SMB、UNC 和宿主机进程

对于宿主机上的进程或远程的 TMM，`collect-mounts` 无法获取挂载信息，需要手动补充它实际看到的路径。例如 TMM 通过 SMB 访问 NAS 上的媒体库：

```json
{"service": "tmm", "storage": "nas", "physical": "/srv/media/library", "visible": "\\\\nas\\Documents\\link_plex"}
```

即 `physical = /srv/media/library`，`visible = \\nas\Documents\link_plex`。

## 提交证据

把证据列表作为配置提案提交，审查后批准：

```sh
mediaagent call propose_service --args '{"kind":"mounts","name":"default","settings":{"mounts":[{"service":"tmm","storage":"nas","physical":"/srv/media/library","visible":"\\\\nas\\Documents\\link_plex"}]}}'
mediaagent call approve_setup --args '{"proposal_id":"PROPOSAL_ID"}'
```

也可以在 `config.toml` 中用 `[[path_evidence.mounts]]` 提供同样的记录：

```toml
[[path_evidence.mounts]]
service = "tmm"
storage = "nas"
physical = "/srv/media/library"
visible = '\\nas\Documents\link_plex'
```

已批准的挂载提案优先于配置文件中的 `path_evidence`。

## 核对路径

```sh
mediaagent call inspect_paths
```

给出每个根目录在 MediaAgent 中的实际路径、所在挂载（挂载 ID 和文件系统）、各服务的候选路径，以及每个源到媒体库能否建硬链接、符号链接在对方服务中能否解析。

运行时的 `sync` 需要 `[qbittorrent.实例名] mappings` 或 `[pathspace]` 中的 `qbit.实例名` 视图。有该视图时优先用视图翻译文件路径，否则用 `mappings` 中最长的匹配前缀。只有挂载证据的实例不会因此参与同步。

要验证挂载证据推导出的路径，可以选一个具体种子：

```sh
mediaagent call inspect_qbit_paths --args '{"instance":"nas","torrent_hash":"HASH"}'
```

`inspect_qbit_paths` 从 `inspect_paths` 获取候选，需要能把 MediaAgent 的源根目录与 `qbit.实例名` 关联起来的 PathSpace 视图或挂载证据。它在种子清单的前 30 项中选取已完成文件，按候选路径在本地核对文件大小，匹配到 3 项即停止。单独配置的 `mappings` 可以支持运行时同步，却不会生成这些候选；此时 `candidates: []` 不能用来判断同步失败。

## 用样本文件验证 Plex 和 TMM 的路径

候选路径是否真能读到同一份文件，需要在 Plex 或 TMM 的实际运行环境中取样：

```sh
mediaagent path-sample /plex/看到的/绝对路径/视频.mkv
```

这条命令不需要配置文件，只要在那个环境中能运行 `mediaagent` 命令。它读取文件首尾各 8 KiB 计算摘要，输出包含 `path`、`size` 和 `sample_sha256` 的收据。把收据交给 MediaAgent 核对：

```sh
mediaagent call verify_path_sample --args '{"root":"library","file":"媒体库中的相对路径.mkv","consumer":"plex","receipt":{"path":"...","size":123,"sample_sha256":"..."}}'
```

核对通过后，`inspect_paths` 会在对应候选上显示验证记录。检查软链接时，用该服务视角中的链接路径作样本。

## 硬链接

`hardlink_cross_mount` 表示预检发现挂载 ID 不同，或实际建链时系统返回 `EXDEV`。即使在同一个 NAS 卷上，把下载源和媒体库分别绑定到容器也无法在两者之间新建硬链接。将共同的上级目录整体可写挂载，例如 `/volume1/data:/data`。若已使用单一绑定，仍需确认两端位于同一文件系统，Btrfs 上还须位于同一子卷。也可以在 `[library]` 中设置 `link_mode = "symlink"`。MediaAgent 对媒体文件的写入仍限于媒体库目录。[推荐的存储布局](../getting-started/deploy.md#推荐的存储布局)

`mediaagent config check` 和设置引导的服务步骤按下载源根目录检查挂载。整理和转换计划会按实际源文件和目标目录检查，已核实为同一文件的硬链接可继续复用。容器无法读取挂载信息时，MediaAgent 在实际建链时报告跨挂载错误。

## 高级：PathSpace

需要一次性描述所有存储及其在各服务中的视图时，可以使用 `[pathspace]` 代替 `[sources]` 与 `[library] path`，键名见 [配置参考](../reference/configuration.md#pathspace)。两者同时存在且不一致时，加载配置会报 `configuration` 错误。
