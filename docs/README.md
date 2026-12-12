# MediaAgent 文档

文档目前只有简体中文版，英文版之后提供。已有部署请先阅读[更新日志与升级步骤](../CHANGELOG.md)。

## 入门

按顺序阅读即可完成第一次整理。

- [部署](getting-started/deploy.md)：准备条件、部署包与源码构建、目录与挂载、Compose 服务
- [首次配置](getting-started/first-configuration.md)：模型、下载器、TMDB、TMM 与 Plex、凭据录入，以及通过聊天生成配置
- [第一次整理](getting-started/first-run.md)：图解首次设置、核对影片与查看演练结果；另见[命令行演练、实际执行与撤回](getting-started/first-run-cli.md)
- [WebUI 入门](getting-started/webui.md)：首次登录、三块导航和[WebUI 与 CLI 对照](getting-started/webui.md#webui-与-cli-对照)

## 指南

- [群晖和 Unraid 部署](guides/nas-docker.md)
- [路径与挂载](guides/paths-and-mounts.md)：Docker、宿主机与 SMB/UNC 路径，`collect-mounts`，`path-sample`，硬链接
- [自动化与审批](guides/automation-and-approval.md)：运行模式、审批与执行方式、权限、触发规则、整理目的地、TMM 刮削
- [链接转换与存量迁移](guides/link-conversion-and-migration.md)：硬链接与符号链接互转，分批迁移已有媒体库
- [字幕](guides/subtitles.md)：查找缺字幕的视频、上传与匹配字幕、执行字幕计划
- [授权下载](guides/authorized-downloads.md)：资源服务接口、下载策略与提交
- [AI 后端与 harness](guides/ai-backends-and-harness.md)：模型 API、聊天、MCP、harness 目标
- [故障排查](guides/troubleshooting.md)

## 概念

- [配置文件、锁定与撤回](concepts/configuration.md)
- [任务状态与步骤](concepts/jobs.md)
- [识别与核验](concepts/recognition.md)
- [安全模型](concepts/security-model.md)

## 参考

- [CLI 命令](reference/cli.md)
- [能力与 MCP 工具](reference/capabilities.md)
- [配置](reference/configuration.md)
- [错误码](reference/error-codes.md)

CLI 命令和能力两页由 `scripts/gen_reference.py` 根据代码生成，修改命令参数或能力后重新运行该脚本；测试会检查仓库中的页面是否与代码一致。
