# 首次配置

容器启动后，先按 [WebUI 入门](webui.md) 创建管理员。首次登录时，如果对话路由未指向 `model_api` 后端，或下载源和媒体库都未配置，网页会打开引导（`#/setup`）。如果已经配置，但密钥、模型连接或存储验证失败，可从设置页重新进入引导。

1. **模型。** 选择预设，在密钥框中输入密钥，获取模型列表并选定模型。智谱需要手填模型 ID。测试工具调用，验证并保存，确认「对话」路由使用这个后端。
2. **存储。** 从容器能看到的路径中选下载源和媒体库，填写源标识和挂载标记后一起验证。没有看到共享目录时，先在 Compose 或 NAS 中添加挂载并重建容器。页面可以生成 Compose 片段，需要核对宿主机路径。在 TMM 或 Plex 环境中另做路径抽样属于可选检查。[NAS 挂载步骤](../guides/nas-docker.md)
3. **服务。** 如果只试一个种子，先在容器中运行 `mediaagent config set automation.sync_downloads false`，再添加下载器。默认开启同步，常驻服务可能会将其他已完成的种子入队。按需添加 qBittorrent、TMDB、TMM、Plex 或资源源，每项可稍后设置。下载器填写实例名和地址，核对下载器路径前缀到源标识的映射；Plex 填写电影与剧集分区 ID。凭据在私密表单中填写，验证连接后保存。
4. **自动化与权限。** 初次试用保留预演，按需选择触发条件、审批方式及权限。开启链接转换、提交下载或允许任务覆盖策略自动执行时，网页会要求管理员确认密码。

可以稍后继续。离开前按页面提示处理草稿；再次进入时按当前配置和验证状态继续。日常在「对话」查资料和提需求，到「工作台」审阅任务与提案，在「设置」调整参数、验证连接或撤回配置变更。

## 从命令行配置

在部署容器内运行以下命令。将模型 ID、实例名和地址换成实际值。密钥由交互提示读取。

```sh
mediaagent models presets
mediaagent models list --preset deepseek
mediaagent models add main --preset deepseek --model MODEL_ID
mediaagent config set intelligence.routing.chat main
mediaagent config set sources.nas1 /srv/storage/nas1/downloads
mediaagent config set library.path /srv/storage/library
# 只试一个种子时，先执行下一行命令。
# mediaagent config set automation.sync_downloads false
mediaagent services add qbittorrent nas1 --url http://qbittorrent:8080 --settings '{"mappings":[{"remote":"/downloads","source":"nas1"}]}'
mediaagent credentials set qbittorrent nas1 --field password
mediaagent config check
mediaagent call setup_status
```

已有的 `*_env` 引用继续生效。配置文件中只放引用，凭据保存在部署环境或 `private/` 中。更换凭据时先验证再切换，验证失败时保留原引用。聊天中产生的配置提案到「工作台 → 待处理」核对差异、录入凭据和批准。请勿把凭据发给模型。[配置文件与撤回](../concepts/configuration.md)

启动容器与挂载、读取远程首次设置码、忘记密码后的重置，都在 MediaAgent 网页之外完成。可选的 Codex、Claude Code 或 DSH 密钥也由部署管理员在 `.env` 中填写。[AI 后端与 harness](../guides/ai-backends-and-harness.md)

下一步见[第一次整理](first-run.md)。
