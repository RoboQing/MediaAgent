# 首次配置

[English](first-configuration.en.md) · [用户手册](../README.md)

[创建管理员](webui.md#启动并创建管理员)后，网页会带你走完以下四步。已经在用的服务可以接进来。想对照图片操作，请打开[第一次整理](first-run.md)。

## 第一步，连接模型

在「对话模型」选择已有服务，或选「新建…」，填写服务地址、模型名称和服务所需的 API 密钥。用 Ollama 时密钥可留空。点「测试并使用」。通过后可以继续自己设置，或点「让 AI 帮我设置」。使用 AI 时先看它建议改动的项目，密码和密钥只填到私密输入框，别发进聊天。

## 第二步，选整理结果放在哪里

选择**媒体库目录**，然后勾选里面的子库。已经在用 Plex 的话，可以照着 Plex 的设置选。比如 Plex 的电影库在 `media/电影`，这里先选 `media`，再勾选「电影」，类型选「电影」。剧集库同理。

- 空目录会建议新建电影库和剧集库。每种类型可以有多个库，电影和剧集各保留一个默认库。
- 先保留默认的软链接，源文件可以继续做种。想用硬链接，先看[存储怎么放](deploy.md#推荐的存储布局)。
- 核对后点「保存并检查」才会创建新文件夹。提示挂载标记缺失时，先检查原来的硬盘是否已连接。[NAS 挂载步骤](../guides/nas-docker.md)

## 第三步，选原文件在哪里，连接要用的服务

这里要选的是**源目录**，网页里叫「下载目录」。用 qBittorrent 下载的影片和自己放入的影片都可以整理。

| 我在用什么 | 需要做什么 |
|---|---|
| qBittorrent | 展开下载器，登录并点「测试并保存」。核对找到的文件夹，再点「设为下载目录」 |
| 自己存放视频的文件夹 | 直接选择下载目录。以后还可以在「设置 → 媒体库 → 下载目录」添加，取个好记的名字 |
| TMDB | 填入读取访问令牌并测试。识别影片需要它，即使已经连接了 AI 也要设置 |
| Plex | 用它看视频时，核对影片和剧集分区，点「保存媒体库选择」 |
| tinyMediaManager（TMM） | 想用它补海报和影片信息时再连接 |

下载器和 MediaAgent 看到的路径写法可能不同。先对照一部已下载的影片，看两边能否找到同一个文件。[找不到时检查路径](../guides/paths-and-mounts.md)

## 第四步，决定是否自动整理

第一次建议关闭「下载完成后自动整理」，选「只看效果」，点「保存并完成」。这样可以[先选一部电影看结果](first-run.md#审阅第一份整理方案)。

试过之后，想每次看一遍方案再放行，选「人工审阅」。只想处理例外，选「自动整理」。准备自动接手下载时再打开「下载完成后自动整理」，它也会检查以前已完成的下载。自己放入文件的目录要另开扫描。[自动整理与审批](../guides/automation-and-approval.md)

## 从命令行配置

在部署容器内运行以下命令。将模型 ID、实例名和地址换成实际值。密钥由交互提示读取。

```sh
mediaagent models presets
mediaagent models list --preset deepseek
mediaagent models add main --preset deepseek --model MODEL_ID
mediaagent config show
mediaagent config set library.path /data/media
# 只试一个种子时，先执行下一行命令。
# mediaagent config set automation.sync_downloads false
mediaagent services detect
mediaagent services add qbittorrent nas1 --url http://qbittorrent:8080
mediaagent services detect-paths qbittorrent.nas1 --folders
mediaagent services adopt-download-folder /data/downloads --instance nas1 --remote /downloads
mediaagent credentials set qbittorrent nas1 --field password
mediaagent config check
mediaagent call setup_status
```

不用下载器时只需运行 `mediaagent services adopt-download-folder /data/downloads`。连接 Plex 后，可用 `mediaagent call list_plex_sections` 查看媒体库，按名称核对编号。用 `mediaagent library list` 查看本地媒体库名称。下面的命令按库名保存分区选择。请用 `mediaagent call list_plex_sections --json` 返回的 `revision` 和 `endpoint` 分别替换 REVISION 和 ENDPOINT。

```sh
mediaagent call save_plex_libraries --args '{"sections":{"Movies":"1","TV":"2"},"expected_revision":"REVISION","endpoint":"ENDPOINT"}'
```

已有的 `*_env` 引用继续生效。配置文件中只放引用，凭据保存在部署环境或 `private/` 中。更换凭据时先验证再切换，验证失败时保留原引用。聊天中产生的配置提案到「整理」核对差异、录入凭据和批准。请勿把凭据发给模型。[配置文件与撤回](../concepts/configuration.md)

启动容器与挂载、读取首次设置码、忘记密码后的重置，都在 MediaAgent 网页之外完成。可选的 Codex、Claude Code 或 DSH 密钥也由部署管理员在 `.env` 中填写。[AI 后端与 harness](../guides/ai-backends-and-harness.md)

下一步见[第一次整理](first-run.md)。
