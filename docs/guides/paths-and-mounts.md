# 路径与挂载

同一份文件在 MediaAgent 容器、qBittorrent、TMM、Plex 和宿主机中往往有不同的路径。MediaAgent 需要知道这些路径如何对应，才能把下载器报告的文件找到、在媒体库中建出对方能读到的链接，并让 TMM 和 Plex 处理正确的目录。

## 基本原则

- 源目录与媒体库目录的相对位置，必须对 Plex、TMM、MediaAgent 容器和宿主机都一致。符号链接按链接所在服务的视角解析，相对位置不一致时，Plex 或 TMM 会读不到链接指向的文件。
- 下载与归档源在 MediaAgent 容器中以只读方式挂载，只有媒体库可写。
- 挂载重新连接（例如 NAS 重启、SMB 断开）后，应重新检查各服务看到的目录，必要时重启容器。存储标记缺失时，相关操作会暂停。

## 最简单的情况：只配置下载器映射

所有服务看到的路径都相同，或者只有 qBittorrent 的路径不同时，在 `[qbittorrent.实例名]` 中配置 `mappings` 即可：

```toml
mappings = [{ remote = "/downloads", source = "nas1" }]
```

`remote` 是 qBittorrent API 报告的保存路径前缀，`source` 是 `[sources]` 中的源标识。TMM 或 Plex 看到的媒体库位置不同时，分别设置 `[tmm] visible_root` 和 `[plex] visible_root`。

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
mediaagent call propose_service --args '{"kind":"mounts","name":"default","settings":{"mounts":[...]}}'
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

- 硬链接不能跨挂载 ID 建立。即使源和媒体库在同一个 NAS 卷上，分开的 bind mount 也可能导致无法建硬链接。
- 使用硬链接时，源和目标需要处在同一个可写挂载中，MediaAgent 的写入仍只限于媒体库目录。
- 同一挂载上的最终验证在实际执行时完成。

## 高级：PathSpace

需要一次性描述所有存储及其在各服务中的视图时，可以使用 `[pathspace]` 代替 `[sources]` 与 `[library] path`，键名见 [配置参考](../reference/configuration.md#pathspace)。两者同时存在且不一致时，加载配置会报 `configuration` 错误。
