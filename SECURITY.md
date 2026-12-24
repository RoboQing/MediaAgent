# 安全政策

[English](SECURITY.en.md) · [用户手册](https://github.com/RoboQing/MediaAgent/blob/main/docs/README.md)

## 支持的版本

| 版本 | 是否提供安全修复 |
|---|---|
| 0.2.x | 是 |
| 0.1.x | 是 |
| 更早的开发版本 | 否 |

安全修复以新的补丁版本发布。请使用 GitHub Release 中最新稳定版的部署包或镜像。

## 报告漏洞

请不要在公开的 issue、讨论区或拉取请求中报告安全漏洞。

请通过 GitHub 的私有漏洞报告功能提交：在本仓库的 **Security** 页面点击 **Report a vulnerability**。报告只有你和维护者可以看到。

> 维护者需要在仓库的 **Settings → Code security → Private vulnerability reporting** 中开启该功能。如果页面上看不到 **Report a vulnerability** 按钮，说明它尚未开启；请先开一个不含任何细节的 issue，请维护者提供私下联系的方式。

报告中请尽量包括：

- 受影响的版本和部署方式（部署包、源码构建、启用了哪些 Compose 服务）；
- 问题描述和可能的影响；
- 复现步骤或概念验证；
- 你建议的修复方式（如果有）。

请不要在报告中附带真实的凭据、令牌或个人媒体文件。

## 处理流程

维护者收到报告后会确认是否可以复现，评估影响范围，在私有分支中修复，并在发布修复版本后公开安全公告。需要时会与你协商公开时间，并在公告中致谢（除非你希望匿名）。

## 范围

以下问题属于安全问题，例如：

- 绕过鉴权访问 MCP、目标 MCP 或 WebUI；
- 模型输出、外部服务响应、文件名或 NFO 内容能够让 MediaAgent 执行未经批准的写入，或越过配置的存储范围读写文件；
- 应由 `.env` 或 `private-input` 提供的集成凭据被泄露到日志、数据库、聊天记录或模型输入中；
- 未经人工批准就覆盖、替换或删除了文件。

请勿把凭据粘贴到聊天中。聊天消息原文会保存在状态数据库并发送给模型，请用 WebUI 的提案凭据卡片、`.env` 或终端的 `mediaagent private-input` 录入凭据。

信任边界的说明见 [安全模型](docs/concepts/security-model.md)。能够在宿主机上运行 Docker 命令或读取部署目录的人本身就是管理员，此类访问不视为漏洞。
