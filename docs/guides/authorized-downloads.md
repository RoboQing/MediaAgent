# 授权下载

[English](authorized-downloads.en.md) · [用户手册](../README.md)

MediaAgent 可以从一个你信任的资源服务获取已授权的资源，提交给指定的 qBittorrent 实例，下载完成后自动进入整理流程。该功能默认关闭。

## 资源服务接口

预装的 **MediaAgent Catalog** 会使用以下两个接口。如果你的服务使用其他路径或字段名，可以[更换资源目录插件](plugins.md)。切换后请测试连接并重新搜索，已有的待批准下载提案需要重新生成。

| 接口 | 返回 |
|---|---|
| `GET /search?q=...&limit=...` | `{"items": [...]}`，每项可含 `id`、`title`、`size`、`quality` |
| `GET /items/{id}` | 一个对象，包含 `id`、`authorized`、`size`、`quality` 和 `magnet` |

详情接口负责确认资源真实、合法地获得授权，并给出准确的文件大小（字节）。MediaAgent 只接受满足以下条件的候选：

- `authorized` 为 `true`，且 `id` 与请求一致；
- `size` 为正整数且不超过 `max_bytes`，`quality` 在允许的列表中；
- `magnet` 只含一个十六进制 BitTorrent v1 信息哈希（`xt=urn:btih:` 加 40 位十六进制），除 `xt` 和 `dn` 外不含其他参数。Tracker 请在受信任的 qBittorrent 实例上配置。

## 配置

```toml
[resource_source]
url = "https://resources.example.invalid"
token_env = "RESOURCE_SOURCE_TOKEN"   # 可选，以 Bearer 令牌发送

[download_policy]
instance = "nas1"                 # qBittorrent 实例
save_path = "/downloads"          # qBittorrent 看到的保存路径，需能映射到某个源目录
max_bytes = 50000000000
reserve_bytes = 10000000000       # 提交后需保留的剩余空间
qualities = ["1080p", "2160p"]
timeout_hours = 168               # 等待下载完成的上限

[permissions]
submit_downloads = true
```

在「设置 → 下载器」配置资源源、下载器和下载策略，再到「自动整理 → 高级 → 允许的操作」的「开启前需确认」分组中开启「添加新的下载任务」，保存时确认管理员密码。CLI 可用 `mediaagent config set permissions.submit_downloads true`。

## 从已完成的下载建整理任务

「下载」显示下载器中已有的种子。可按实例、状态和下载源筛选，也可输入关键词或保存路径片段后搜索。选择已完成的种子，检查文件、路径映射和大小，再按当前策略创建整理任务。有对应任务时可直接打开。CLI 依次运行以下命令。

```sh
mediaagent call list_downloads --args '{"instance":"nas1","state":"completed"}'
mediaagent download-files nas1 HASH
mediaagent notify nas1 HASH
```

要在命令行缩小范围，可以运行 `mediaagent call list_downloads --args '{"instance":"nas1","source":"downloads","save_path":"Movies"}'`。`source` 是下载源的名称，`save_path` 可以只填路径的一部分。两个筛选条件都作用于下载器的当前页。即使这一页没有匹配项，也可以加 `"offset":100` 查看接下来的 100 条。

## 提交

向下载器添加新资源时，网页可在对话中请已配置的 harness 提出授权下载，再到「整理」审阅目标提案。下载浏览页用于已有种子。直接按资源 ID 提交的 CLI 如下。

```sh
mediaagent call search_resources --args '{"query":"关键词"}'
mediaagent call submit_downloads --args '{"resource_id":"example"}'
```

`search_resources` 也对 MCP 客户端开放，`submit_downloads` 可由本地 CLI 或已登录的 Web 接口调用。

提交时先检查 `submit_downloads` 权限，向资源服务查询详情并按上述条件核验候选。任务记录资源 ID、实例、信息哈希、大小、策略版本以及后续整理的审批和执行方式。直接提交时，整理策略为 `dry_run` 仍可能实际下载种子。worker 每次处理下载步骤或等待步骤时，都重新检查权限和策略版本，按哈希查询种子，并确认策略中的保存路径能映射到在线源中的本地目录。策略版本变化时报 `policy_changed`。同一实例和种子哈希再次提交会复用原任务及其授权。如果原任务已经取消，MediaAgent 会给出它的任务编号。先核对这条记录和下载器中的状态，系统不会重新提交种子。若确认仍要执行原授权请求，请恢复生成它时的生效策略，再用 `mediaagent jobs resume JOB_ID` 重试失败的任务。

- **新种子。** 在 `download` 步骤查不到该哈希时，worker 再取一次资源详情，重新核验授权、资源 ID、大小上限、允许的质量和磁力链接格式。它只要求信息哈希和大小与入队记录一致（变化时报 `download_changed`），并检查本地剩余空间至少为资源大小加 `reserve_bytes`。通过后才向 qBittorrent 提交此次返回的磁力链接，使用策略的保存路径及实例配置的分类。
- **已存在的种子。** worker 不再查询资源服务、比较候选大小或检查剩余空间，也不重复添加。它核对分类（仅当实例配置了 `category`）以及实际保存路径映射后的源标识和位置。分类或映射后的位置不符时报 `download_denied`。随后检查完成状态及文件清单，满足条件后进入 `plan`。
- **仍在等待。** worker 将下次检查安排在至少 30 秒后，实际时间还取决于轮询间隔、当前轮次和队列长度。在 `download_wait` 中即使查不到种子也只等待，不重新提交。达到 `timeout_hours` 时仍未完成则以 `download_timeout` 失败。等待期间不调用模型。

## 通过 harness 提出下载

AI harness 可以在目标会话中按资源 ID 提出下载（`goal_propose_download`），提出时就会按下载策略检查候选。批准时再次核对资源和权限。切换资源目录或更改下载策略后，请重新搜索并生成提案。通常由你在网页审阅后批准，也可以使用 `mediaagent goals approve GOAL_ID PROPOSAL_ID`。只有 `autonomous` 模式下，目标允许自动执行且当前权限仍然有效，才会自动批准。选「只看效果」的目标即使获批也不会提交下载。
