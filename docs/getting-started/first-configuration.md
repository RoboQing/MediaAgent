# 首次配置

容器启动后，先按 [WebUI 入门](webui.md) 创建管理员。首次登录时，如果对话没有可用的模型后端，或下载源和媒体库都未配置，网页会打开引导（`#/setup`）。如果已经配置，但密钥、模型连接或存储验证失败，可从设置页重新进入引导。

1. **模型。** 在「对话模型」核对服务地址、API 密钥状态和模型名称。已有一个后端时会自动选中，由部署的 `.env` 提供的值会标明来源。切换后端时，在同一个选择框选中它。添加后端时，选「新建…」并填写这三项。点击「测试并使用」，通过后即可进入下一步。
2. **媒体库。** 在文件夹浏览器中确认媒体库目录。引导会按已有文件夹列出建议，显示检测到的作品数量。勾选要使用的文件夹，核对内容类型与名称。空目录会建议建立电影库和剧集库。同一类型有多个库时，选择新作品放入哪个库。核对整理方式及每个下载目录的挂载检查，点击「保存并检查」后才会创建新文件夹。首次选择或更换硬盘时会准备挂载标记。原标记缺失时，请重新挂载原卷。[NAS 挂载步骤](../guides/nas-docker.md)
3. **连接服务。** 打开这一步会自动检查服务。展开一行，填写地址和凭据，点击「测试并保存」。连接 qBittorrent 后核对两个程序看到的下载文件夹，点击「设为下载目录」。不用下载器也可以直接选择下载目录。Plex 会列出影片和剧集媒体库，核对后点击「保存媒体库选择」。可以稍后补设服务，缺少 TMDB 时无法识别和整理影片。[路径检测与测试刮削](../guides/paths-and-mounts.md)
4. **审批方式。** 选择「整理前先审批」「直接整理」或「仅演练」。按需开启「下载完成后自动整理」，点「保存并完成」。保留预选项直接完成时，配置保持原样。选择实际整理时，核对下方的 Plex、TMM 或字幕权限。已有规则单独指定的处理方式会列在下方，可点「让这些规则也按上面的选择」一起更改。展开「高级」可调整「默认审批方式」和「默认执行方式」，也可以设置扫描时间和文件操作权限。

引导进度和跳过的服务步骤保存在服务端。离开前按提示处理草稿，换浏览器也可以继续。日常在「对话」查资料和提需求，到「整理」审阅任务与提案，在「设置」调整参数、验证连接或撤回配置变更。

待整理的下载目录可在「设置 → 媒体库 → 下载目录」中添加。为每个文件夹取一个名称，再选择位置。只读目录也可以使用。「高级」中可手动输入路径、查看 Compose 片段或核对 TMM、Plex 看到的文件。

## 从命令行配置

在部署容器内运行以下命令。将模型 ID、实例名和地址换成实际值。密钥由交互提示读取。

```sh
mediaagent models presets
mediaagent models list --preset deepseek
mediaagent models add main --preset deepseek --model MODEL_ID
mediaagent config show
mediaagent config set library.path /srv/storage/library
# 只试一个种子时，先执行下一行命令。
# mediaagent config set automation.sync_downloads false
mediaagent services detect
mediaagent services add qbittorrent nas1 --url http://qbittorrent:8080
mediaagent services detect-paths qbittorrent.nas1 --folders
mediaagent services adopt-download-folder /srv/storage/nas1/downloads --instance nas1 --remote /downloads
mediaagent credentials set qbittorrent nas1 --field password
mediaagent config check
mediaagent call setup_status
```

不用下载器时只需运行 `mediaagent services adopt-download-folder /srv/storage/nas1/downloads`。连接 Plex 后，可用 `mediaagent call list_plex_sections` 查看媒体库，按名称核对编号。用 `mediaagent library list` 查看本地媒体库名称。下面的命令按库名保存分区选择。请用 `mediaagent call list_plex_sections --json` 返回的 `revision` 和 `endpoint` 分别替换 REVISION 和 ENDPOINT。

```sh
mediaagent call save_plex_libraries --args '{"sections":{"Movies":"1","TV":"2"},"expected_revision":"REVISION","endpoint":"ENDPOINT"}'
```

已有的 `*_env` 引用继续生效。配置文件中只放引用，凭据保存在部署环境或 `private/` 中。更换凭据时先验证再切换，验证失败时保留原引用。聊天中产生的配置提案到「整理」核对差异、录入凭据和批准。请勿把凭据发给模型。[配置文件与撤回](../concepts/configuration.md)

启动容器与挂载、读取首次设置码、忘记密码后的重置，都在 MediaAgent 网页之外完成。可选的 Codex、Claude Code 或 DSH 密钥也由部署管理员在 `.env` 中填写。[AI 后端与 harness](../guides/ai-backends-and-harness.md)

下一步见[第一次整理](first-run.md)。
