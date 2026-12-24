# 链接转换与存量迁移

[English](link-conversion-and-migration.en.md) · [用户手册](../README.md)

已有的媒体库如果是用硬链接从下载目录建起来的，可以把它们逐批转换为符号链接；反过来，也可以把符号链接转换为硬链接。转换保留现有的媒体库路径，Plex 和 TMM 不需要重新匹配。

## 工作原理

- **硬链接 → 符号链接**（`--to symlink`，默认）：MediaAgent 扫描各源目录，用文件所在设备号和 inode 找到与媒体库文件共享同一份数据的源文件，然后在同一目录内把库文件原子替换为指向该源文件的符号链接。
- **符号链接 → 硬链接**（`--to hardlink`）：把库中的符号链接原子替换为指向其目标的硬链接。源和媒体库需要在同一个可写挂载中（见 [路径与挂载](paths-and-mounts.md#硬链接)）。

源文件始终由原来的位置管理，转换不会改动它们。

以下条目不会转换，而是列入计划的 `skipped` 并注明原因：

| 原因 | 含义 |
|---|---|
| `existing_symlink` | 已经是符号链接 |
| `not_shared` | 不是硬链接（链接数为 1），找不到对应源文件 |
| `inode_unavailable` | 文件系统没有提供可用的 inode |
| `no_source` | 源目录中没有共享同一 inode 的文件 |
| `ambiguous_source` | 有多个源文件共享同一 inode，无法确定 |

## 权限与审批

在「设置 → 自动整理 → 高级 → 允许的操作」中开启「更改已有文件的链接方式」并确认管理员密码，或运行 `mediaagent config set permissions.migrate_links true`。转换需要人工批准。

在「媒体库」搜索条目、检查链接、选定目标和转换方向，生成计划。逐项核对来源、目标路径和链接方式，在审阅页验证后确认执行。已执行的转换可预览并撤回。CLI 分别使用 `mediaagent call library_search`、`mediaagent check`、`mediaagent migrate`、`mediaagent validate PLAN_ID` 和 `mediaagent apply PLAN_ID`。

## 转换前先准备回滚

硬链接转为符号链接后，`rollback` 需要从原来的源文件重新创建硬链接。执行正向转换前，先让 MediaAgent 在**同一个可写挂载**内看到源和库，例如绑定它们的共同父目录。即使两个目录位于同一 NAS 卷，分开的 bind mount 也会让回滚因跨挂载建链（`EXDEV`）而失败。

## 步骤

1. **备份。** 备份 Plex、TMM 和实体媒体，记录试点条目的 Plex ID、匹配结果和观看进度。暂停自动扫描、清空回收站、重命名，以及会移动或删除源文件的操作。
2. **暂停常驻任务。** 运行 `docker compose stop mediaagent`。迁移期间用 `docker compose run --rm --no-deps mediaagent` 执行单条命令，例如：

   ```sh
   docker compose run --rm --no-deps mediaagent migrate --to symlink --limit 20
   ```

   `--limit` 控制每批条目数（默认 100），`--target 媒体库相对路径` 可以多次使用，只转换指定条目。检查输出的 `items` 和 `skipped`。修改权限后需要重新生成转换方案。
3. **执行。** 开启 `migrate_links` 后：

   ```sh
   mediaagent validate PLAN_ID
   mediaagent apply PLAN_ID
   ```

4. **验证。** 运行 `mediaagent check`，列出库中的符号链接及其是否可读（`ok` 或 `broken`，支持 `--limit` 和 `--offset` 分页）。用 Plex 账户实际测试可读性、字幕、播放、转码和观看状态。批量转换前，先对这一小批运行 `mediaagent rollback PLAN_ID` 查看撤回预览，核对后用 `mediaagent rollback PLAN_ID --digest DIGEST` 执行。保持源文件在原处，核对库路径、旁挂文件，以及恢复的硬链接与源文件的设备号和 inode。
5. **逐批推进。** 确认试点能完整回滚后，再生成新计划并逐批转换。存储标记缺失时，相关操作会暂停。没有源、源不唯一、已经是软链接以及其他异常的条目保持原样。全部验证完成后，运行 `docker compose up -d` 恢复常驻任务。

源与媒体目录的相对位置必须对 Plex、TMM、容器和宿主机一致。挂载重新连接后，应重新检查各服务看到的目录，必要时重启容器。

## 通过 harness 提出转换

AI harness 可以在目标会话中提出某些条目的转换（`goal_propose_conversion`），但只生成计划。你需要用 `mediaagent goals approve GOAL_ID PROPOSAL_ID` 批准这一具体提案后才会执行；目标为预演时，批准后只做核验。见 [AI 后端与 harness](ai-backends-and-harness.md)。
