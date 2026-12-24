# 更新日志

## v0.8.0

现在可以把一套忽略规则分享给另一台电脑，或让 MediaAgent 读懂你已有的授权资源服务。直接整理电影、剧集时，照常选择源目录和媒体库目录即可。

- **先试一个**。到「设置 → 系统 → 插件」启用预装的 Behind the Scenes，在忽略规则里试用。跳过的视频保留在原处，任务记录会说明命中的规则。
- **自己写插件**。用一个 JSON 文件定义文件夹、后缀或授权资源接口。预览后安装，启用后生效。更新后需要重新启用。两个预装插件也分别提供下载和校验文件。
- **保留决定权**。插件提供规则或读取资源，MediaAgent 负责检查服务响应、核对授权、请求审阅和操作文件。插件不能运行本机脚本。内容或设置发生变化时，需要重新核对。

[试用插件和编写示例](https://github.com/RoboQing/MediaAgent/blob/v0.8.0/docs/guides/plugins.md)

Share ignore rules or connect an authorized catalog with a JSON plugin. Preview, install and enable plugins in Settings. The host keeps control of permissions, approvals and file operations. Both preinstalled manifests are available separately with checksums. [Plugin guide and examples](https://github.com/RoboQing/MediaAgent/blob/v0.8.0/docs/guides/plugins.en.md).

## v0.7.0

现在可以选择把 MediaAgent 装在电脑上，或者在 NAS 上把下载器和媒体服务器一起装好。

- **Windows 和 Mac**。打开托盘菜单，用首次设置码创建管理员。在电脑上选择源目录和媒体库目录，默认复制，内置 TMDB 可以补资料。退出程序后任务和设置会保留。
- **自己挑一部电影**。在「下载」从源目录勾选视频和字幕。没有下载器也能只看效果，或创建任务，审阅后再整理。
- **NAS**。部署包默认只启动 MediaAgent。按需要选装 qBittorrent、Jellyfin 和 Plex。已有服务可以继续使用。
- **升级**。保留原配置、凭据、状态目录和媒体数据。替换应用或容器前先退出并备份。桌面安装包未使用发行者证书签名，macOS 版本未公证。

[电脑安装指南](https://github.com/RoboQing/MediaAgent/blob/v0.7.0/docs/getting-started/desktop.md) · [NAS 选装服务](https://github.com/RoboQing/MediaAgent/blob/v0.7.0/docs/guides/nas-docker.md)

Install the local desktop app on Windows or macOS, or choose optional qBittorrent, Jellyfin and Plex containers for your NAS. Desktop packages lack a publisher certificate and macOS notarization. [Desktop setup](https://github.com/RoboQing/MediaAgent/blob/v0.7.0/docs/getting-started/desktop.en.md) · [NAS guide](https://github.com/RoboQing/MediaAgent/blob/v0.7.0/docs/guides/nas-docker.en.md).

## v0.6.0

这次可以在两块盘之间复制视频和字幕，不装 tinyMediaManager 也能试写海报和影片资料。

- **保留原件**。先看哪些整理方式能用，再选择硬链接、软链接或独立副本。复制后会核对内容。
- **移动或改名**。移动只用于本地自管文件，需要逐次批准。媒体库里的文件可以在原文件夹内改名，字幕、图片和手工 NFO 由你逐个选。
- **补全资料**。用内置 TMDB 预览一部影片的资料与海报。已有手工资料会保留。TMM 用户继续沿用原设置。
- **撤回保护**。遇到存储离线、目标被重建或无法证明归属，保留文件并请你核对。旧版本的计划如果缺少文件归属记录，也可能需要人工处理。

[选择整理方式、试写和撤回](https://github.com/RoboQing/MediaAgent/blob/v0.6.0/docs/guides/placement.md)

Copy across disks, review local moves individually or rename selected library files in place. Preview built-in TMDB metadata and artwork without TMM. Undo preserves files when ownership is unclear, including older plans that lack evidence. [Placement and metadata guide](https://github.com/RoboQing/MediaAgent/blob/v0.6.0/docs/guides/placement.en.md).

## v0.5.0

现在可以从 Transmission 或 Deluge 已完成的任务中挑一部影片整理，在 Jellyfin 或 Emby 的对应媒体库里检查收录。

- **接手下载**。可同时连接多台下载器，每台独立检测保存位置。只处理选中且已经完成的文件。提交下载、分类和标签筛选仍需 qBittorrent。
- **找到整理好的影片**。选择一台 Plex、Jellyfin 或 Emby，给每个电影库和剧集库选好对应关系，整理后按库刷新并核对文件。
- **换连接**。切换服务类型时重新输入凭据。切换媒体服务器前先解除旧库关联，再在新服务器中选库。

[连接下载器和媒体服务器](https://github.com/RoboQing/MediaAgent/blob/v0.5.0/docs/guides/paths-and-mounts.md#连接下载器和媒体服务器)

Pick up selected files from completed Transmission or Deluge downloads. Refresh a matching Plex, Jellyfin or Emby library and verify that the video appears. Submission, categories and tags still require qBittorrent. [Connect your services](https://github.com/RoboQing/MediaAgent/blob/v0.5.0/docs/guides/paths-and-mounts.en.md#connect-a-downloader-and-a-media-server).

## v0.4.0

这次可以把经常重复的整理选择记下来。在新任务里，先看哪些文件会被跳过，再看每一集会放进哪个库、叫什么名字。

- **只收正片**。默认识别样片、预告片和花絮目录。任务里能看到跳过的理由和随片字幕，一次改回不会改动长期规则。
- **记住这部剧的季号**。修正一集后，可以查看同批哪些文件也会匹配，再决定要不要记住。每集都会用自己的集号重新核验，遇到冲突会请你审阅。
- **把动画电影单独放一个库**。可以从动画、纪录片、儿童、综艺、华语预设开始，试算熟悉的作品。已有剧集继续放在原来的目录里。
- **预览文件名**。电影与剧集可以分开设置，也能加入画质。可在保存前查看视频和配套字幕的完整路径。

这些设置只影响新方案。已经整理好的文件和待批准的方案保留原样。已有部署请先备份配置和状态目录，使用 v0.3.3 或更早版本的用户请先阅读 [v0.3.5 升级说明](https://github.com/RoboQing/MediaAgent/releases/tag/v0.3.5)。

[设置整理偏好](https://github.com/RoboQing/MediaAgent/blob/v0.4.0/docs/guides/automation-and-approval.md) · [命令行用法](https://github.com/RoboQing/MediaAgent/blob/v0.4.0/docs/reference/cli.md)

### English

Preview which videos and subtitles will be skipped, remember a series correction for later episodes, route titles to libraries using TMDB metadata and try filename templates on a real job. Preferences apply to new plans. Existing files and pending plans keep their locations.

[Set up your preferences](https://github.com/RoboQing/MediaAgent/blob/v0.4.0/docs/guides/automation-and-approval.en.md) · [CLI reference](https://github.com/RoboQing/MediaAgent/blob/v0.4.0/docs/reference/cli.en.md)

## v0.3.5

本次发布合并了 v0.3.4 的整理流程改进和 v0.3.5 的双语支持。第一次使用可以从[图解入门](https://github.com/RoboQing/MediaAgent/blob/v0.3.5/docs/getting-started/first-run.md)开始。

### 安装前请注意

**从 v0.3.3 或更早版本升级时，请使用新的空状态目录。** 本版无法直接打开旧数据库。启动时遇到不兼容的数据库会停止，原目录保留。请先备份整个部署目录，用独立的状态目录试用。原来的管理员、任务记录和撤回依据不会自动带过来，已有影片、字幕和海报无需搬动。[已有部署怎么试用](https://github.com/RoboQing/MediaAgent/blob/v0.3.5/docs/getting-started/deploy.md#已有部署怎么试用)

### 审阅和整理

- 在一份方案里修改片名、季集、子库和字幕配对，查看同一批文件的去向。点一次「确认并整理」就会开始。只点「保存识别结果」会让任务继续等你，重启后也一样。
- 日常使用选「人工审阅」或「自动整理」。第一次试用可以选「只看效果」，以后在「高级」里也能找到。[设置自动整理](https://github.com/RoboQing/MediaAgent/blob/v0.3.5/docs/guides/automation-and-approval.md)
- 两个人可以同时核对不同集。有人先整理了同一集、替换了源文件，或改过同一份方案时，会在写入前拦住过期的提交。
- 首页、下载详情和整理记录按实际放置结果显示进度。下载页的剩余数量按整条下载统计，可以只整理其中一集和配套字幕。
- 命令行支持用 `jobs resume --preview-review` 预览整批修改，核对后带上返回的 `--review-token` 和 `--approve` 执行。

### 界面、下载与部署

- 网页和命令行可以使用中文或英文。默认跟随浏览器或系统，也可以在「设置 → 系统」统一选择。切换语言后，片名、文件去向和已经审阅的方案保持不变。[English guide](https://github.com/RoboQing/MediaAgent/blob/v0.3.5/docs/README.en.md)
- 在「下载」按下载源和保存路径找到种子。为视频找字幕时优先查看匹配的片名、年份和季集，也能手动浏览所有字幕。
- 在命令行创建或查看整理方案时，就能看见同一批里重叠的集数或媒体库里已有的剧集。服务状态现在会区分哪些服务已经配置。
- 新安装时在 `.env` 指定 `MEDIAAGENT_STORAGE`，运行 `docker compose up -d` 同时启动网页和后台。默认挂载的媒体父目录可写，8080 端口会发布到主机所有网络接口。请将访问范围限制在可信网络内。[部署手册](https://github.com/RoboQing/MediaAgent/blob/v0.3.5/docs/getting-started/deploy.md)说明了只读下载目录、同机容器网络和 8080 端口的访问范围。
- 需要隐藏输入的命令发现终端无法关闭回显时会停止，避免把密码或密钥直接显示出来。

### Before upgrading

Keep your old state directory and back up your deployment. Version 0.3.5 needs an empty state directory if you are coming from v0.3.3 or earlier. Your media and sidecar files can stay in place. Previous accounts, jobs and rollback records stay with the old installation.

Review and edit a plan before confirming it in one step. The web app and CLI now support English and Chinese. New Compose installations start the worker and web app together, mount the media parent folder read-write and expose port 8080 on all host interfaces. Limit access to a trusted network. [Installation and upgrade guide](https://github.com/RoboQing/MediaAgent/blob/v0.3.5/docs/getting-started/deploy.en.md) · [First movie](https://github.com/RoboQing/MediaAgent/blob/v0.3.5/docs/getting-started/first-run.en.md)

## v0.3.3

### 修复

- 使用软链接时，若无法核实 Plex 能否访问下载目录，健康检查不再一直显示"检查结果不完整"。

## v0.3.2

### 首页与整理

- 首页改为工作台：先列需要处理的事和下一步（未识别、待批准、需核对、失败、存储离线），再列最近三条实际整理结果（源文件 → 媒体库位置），最后是健康检查。命令行可用 `mediaagent overview` 查看同样的摘要。
- 「待确认」「整理记录」和下载详情使用同样的文件行：片名、源文件 → 目标、状态、原因和下一步。已整理的文件只能查看。`mediaagent jobs show` 显示相同的内容。
- 新的「修正识别」弹窗：搜索片名，选择版本（如 2021 年或 1984 年的《沙丘》）或修改季集，先预览目标路径再保存。从待确认、整理记录、任务页和下载详情打开的是同一个弹窗。命令行可用 `jobs resume --preview` 预览。
- 待确认和整理记录中可在简要任务窗口里审阅方案、批准或重试。已放置但刮削失败的文件也可以直接重试。

### 下载

- 下载详情按下载器实例和下载分组，显示已整理、剩余和需核对的数量。未整理完的下载默认展开。
- 一次下载只整理了一部分时（例如部分集数被跳过或任务被取消），可以选出一个剩余视频「单独整理」。新任务沿用原任务的审批方式，同一个文件不会同时属于两个未完成的任务，已放置的文件不会再放一次。命令行用 `mediaagent download-files` 查看并创建。
- 下载完成后按种子哈希、添加时间和文件列表识别同一次下载，修改标签或分类不会再生成重复任务。

### 健康检查与设置

- 新的健康检查：启动时、定期和出错后自动检查，首页和设置页显示同一份问题清单，每项附「去设置」。命令行用 `mediaagent health`。
- qBittorrent 的保存位置按实际影响分类说明；读不到的位置会说明原因和修法。自动发现、无需密码的下载器可以直接保存。
- Plex 分区按路径匹配，有多个候选时说明区别，命令行也能选择。
- 保存设置前，若会让待批准的整理方案失效，网页和命令行都会先列出受影响的方案并要求确认。
- 设置历史并列显示变更前后的值，凭据只显示状态。
- 「高级」中的部分设置改了名称，例如「默认审批方式」「每轮检查的下载目录」「添加新的下载任务」。需要确认才能开启的三项权限归入「开启前需确认」。

### 让 AI 帮我设置与问 AI

- 引导第一步的对话模型验证通过后，可以点「让 AI 帮我设置」用对话完成第 2–4 步。设置总览和每个设置页都有「问 AI」。
- AI 先检测现有情况，只问缺少的内容。每项修改是一张单独的卡片，列出变更前后的值、影响和测试方式；点「批准并测试」，测试通过后才保存。
- 密码、令牌和 API 密钥只在私密输入框（命令行为隐藏回显的 `mediaagent private-input --proposal`）中填写，不会发送给模型。AI 不能代替你批准、不能直接写配置，也不能操作媒体文件。
- 命令行可用 `mediaagent chat --topic guide --propose` 完成同样的流程。

### 已知问题

#### 任务列表与首页

- 失败任务分多页时，刷新可能跳到旧任务，错过刚转为待审批的任务或页尾新增的失败任务。
- 首页的问题列表自动更新后，切回窗口时修复链接可能失去键盘焦点，排在前面的新链接可能要点两次。
- 一个任务中有多个文件同时出问题时，首页和待确认显示的下一步可能不是最需要先处理的那个。打开任务可查看全部文件。
- 设置页中模型显示的「可用」来自上次检测，服务临时中断时可能与连接状态不一致。

#### 下载清单与单独整理

- 旧方案中尚未执行的文件，可能让迁移或撤回后的链接状态显示不准。
- 下载清单可能漏掉关联任务中已跳过的文件，与任务详情显示不一致。
- 下载器返回的文件信息有误时，清单可能不显示仍在处理这次下载的任务。
- 已跳过的文件后来显示为「已整理」时，可能看不到原来的跳过原因。
- 单独整理时若沿用已有链接，任务完成后文件旁可能没有「查看任务」入口。
- 整理任务因视频缺失而失败时，同一下载中正常的视频也可能计入「需核对」。
- 字幕缺失或字幕目标已被占用时，下载详情的「需核对」数量可能偏少。
- 某个下载器无响应时，其他下载器的更新可能延迟约 30 秒。

#### 下载器与 Plex 设置

- qBittorrent 重复列出同一下载时，可能漏报缺失的字幕。添加时间为空时，可能漏报无法读取的视频。
- 文件较多时，若 qBittorrent 对同一文件给出相反的勾选状态，可能误报下载路径有问题。
- 重新检查下载位置时，若部分请求超时，先前的目录建议可能消失。
- 添加下载器时，切回分类已锁定的名称再保存其他设置，可能清空先前填写的分类。
- 两个媒体库的目录同名时（如 `Archive/Movies` 和 `Movies`），即使跳过其中一个，也可能为两者推荐或确认同一个 Plex 分区。
- 升级前若为子目录单独挂载过 Plex 路径，整理其他目录时可能刷新错分区。
- 接受 Plex 建议路径后，若重新检查失败，离开页面可能丢失尚未保存的选择。
- 通过提案更换媒体库目录后，Plex 可能跳过自动匹配。撤回手动选择的分区后，原先跳过的媒体库可能又会自动匹配。
- 更换 Plex 服务器或调整分区后，撤回媒体库或存储提案可能恢复已失效或指向其他媒体库的分区编号。
- 更换 Plex 服务器后放弃草稿，页面可能仍带着旧服务器的建议分区。请重新检测后再保存。

#### 让 AI 帮我设置与问 AI

- 更换过的旧密码或令牌，若留在更新前缓存的检查结果里，在下次完整检查前可能出现在发给模型的设置摘要中。更换凭据后请在「健康检查」中点「重新检查」。
- 若服务把自己的会话 cookie 写进返回的路径，个别情况下 cookie 可能出现在设置对话里。正常的 qBittorrent、Plex 和 TMM 不会这样做。
- 编辑下载器表单时，若该下载器的其他字段由 AI 提案改过，未修改的字段可能要刷新后才显示新值。
- 下载器返回格式异常的文件进度时，检测可能显示「没有匹配」而不是读取失败。

#### 健康检查与修复

- 升级前若换了下载目录却沿用原名称，首次复查完成前，新目录可能显示旧目录的问题和首次发现时间。
- 不同配置共用同一状态目录时，同时检查可能让部分问题暂时从报告中消失。
- 手动检查超时后，可能要等到下次定期检查才会重试。多个下载器响应慢时，排在后面的可能连续多次超时。
- 旧版路径映射互相冲突时，下载路径问题可能要等到定期检查才会显示。
- 手动确认时，若另一任务正在整理同一批文件，跨挂载警告可能延迟到下次定期检查。
- 只有媒体库、没有下载目录时，修复提示可能只建议调整挂载。请先添加下载目录。
- 同一下载器使用多个存储时，修复链接可能打开另一个存储的设置。
- 删除多条映射中的一条后，旧报告可能漏掉补建建议。检查结果过期时，也可能提示重复添加已有映射。
- 修好部署中指定或锁定的路径映射后，若复查失败，报告可能仍提示修改映射。
- 下载目录名称含不换行空格时，复制终端里的修复命令可能报错。可用 `mediaagent health --json` 查看原名。
- 检查网络存储时，若挂载响应慢，关闭网页服务可能需要更长时间。

## v0.3.1

### 媒体库

- Plex 分区现按媒体库选择。首次保存设置时，旧 `plex.sections` 中的编号会自动迁入相应类型的默认媒体库。
- 一个媒体库目录可包含多个自行命名的电影库与剧集库。引导可识别现有文件夹，在保存后创建新文件夹。设置页支持选择默认媒体库，任务详情可按作品保存例外。
- 旧配置首次写入时自动登记原电影库、剧集库及有明确类型的去向，保留原文件位置、字幕和 NFO。有无类型规则或两类作品共用目标文件夹时，继续按原顺序读取旧规则。Plex 按库的路径匹配并刷新，演练可提前核对整理方案中的目标。
- 在「媒体库」中选择「整理方式」（硬链接或软链接）时，可以查看各下载目录的挂载条件和推荐的 Compose 布局。

### WebUI

- 各页共用导航，可直接打开「整理」「下载」和「媒体库」。侧栏与「首页」显示相同的连接状态，手机使用底部导航。
- 首次整理指南新增了网页截图，可用脚本重新生成。
- 三种审批方式按名称执行：「仅演练」只生成方案，任务页可点「按此方案正式整理」；「整理前先审批」等待批准；「直接整理」无需批准。修改审批方式后，未写入文件的任务可「按当前设置重新生成整理方案」。工作台和任务页只显示审批方式名称，等待中的状态不再显示为红色。
- AI 未能完成识别时，任务页显示问题、可能原因和解决方法，可直接搜索片名手动选择。剧集文件行显示「改为其他剧集」。
- 连接 TMM 后无需填写 TMM 的数据源路径。MediaAgent 请 TMM 更新全部数据源、刮削尚未刮削的条目，再到媒体库中核对 NFO。TMM 媒体库较大时，可在「Plex 和刮削 → 高级 → 只刮削新放入的文件夹（可选）」填写 TMM 中显示的数据源路径。点「确认数据源路径」会先做一次测试刮削，生成 NFO 后才显示「已确认」。刮削一直没有结果时，任务会说明 TMM 的数据源需要包含存放媒体库的文件夹，并列出它在 MediaAgent 和 Plex 中的位置。TMM 正忙时，「测试刮削」会说明哪个任务在使用、提供打开该任务的链接，并排队自动执行。
- 等待 TMM 刮削超过时限（默认 10 分钟，可在「Plex 和刮削 → 高级」中修改）后，任务转为「需要你确认」，说明原因并释放文件夹，不再挡住其他任务和「测试刮削」。等待中或刮削失败的任务可点「跳过刮削，继续」，继续刷新 Plex 并核验，完成时注明「未刮削」。
- Plex 中有多个媒体库可能对应时，媒体库卡片和引导第三步会列出候选供选择。选择之前，首页显示「还差一步」提示；整理时刷新同类型的全部 Plex 媒体库，收录后自动确认。
- 在设置页或首次引导中保存草稿时，如果同一项已在别处修改，页面会保留草稿并显示当前值供核对。服务地址或凭据引用已更改时，需要重新填写凭据。有未保存的修改时，切换模型或后端前需要先保存或放弃这些修改。媒体库目录离线时也可单独保存语言设置。
- 设置总览显示各项当前状态，可进入「媒体库」「自动整理」「下载器」「Plex 和刮削」「AI 助手」「账户与安全」或「系统」。同页修改可一次保存，离开有未保存修改的页面时会提示确认。媒体库和下载目录各有保存按钮。少用的选项收在「高级」中。「账户与安全」支持添加、移除访问地址，也可开启「通过 HTTPS 反向代理访问」。
- 通过网页首次创建管理员时，本机和远程访问均需填写一次性设置码。设置码见网页服务最近一次启动的容器日志或终端输出。
- Compose 默认将网页服务的 8080 端口发布到所有网络接口。在局域网任一台电脑打开 `http://NAS的IP:8080` 即可登录。要恢复仅限本机访问，将网页服务的端口映射改回 `127.0.0.1:8080:8080`，再运行 `docker compose --profile web up -d web`。
- 在「设置 → 下载器」中，可用已完成的下载检测 qBittorrent 路径映射。核对文件示例后，勾选建议或直接编辑表格，再保存。在「设置 → Plex 和刮削」中，可按名称选择 Plex 分区，并用已收录的文件检测媒体库根目录。
- Plex 媒体库尚未收录文件时，可按两端的文件夹名称给出建议路径。第一次整理并刷新 Plex 后会自动核对；结果不同时，页面会列出检测到的路径供选择。
- TMM 卡片新增「测试刮削」，确认后用一个已整理的视频检查 NFO。任务提交的目标都缺少匹配的 NFO 时，任务详情会提示核对 TMM 数据源。未配置 TMM 或 Plex 时，任务会跳过对应步骤并说明原因。
- 首次引导会记住进度和跳过的服务步骤。模型保存时的工具调用测试计入验证结果，可展开「高级：按用途选择模型」调整路由。连接测试详情可展开查看。创建管理员后，首次会话的前 5 分钟内无需重复输入密码。
- 「设置 → AI 助手」和引导第一步合并为一张「对话模型」卡片：核对服务地址、API 密钥和模型名称，点「测试并使用」，测试通过后才保存并切换对话后端。已有一个后端时自动选中。来自 `.env` 的值只显示变量名和是否已设置，缺少变量时会提示设置哪个变量并重启。从环境变量改为保存的密钥，在「高级 → 更换密钥」中操作。
- 引导第二步只需选择媒体库：点「选择文件夹」，在浏览器中进入文件夹、查看视频示例，再点「保存并检查」，不用手输路径。首次选择时会自动创建挂载标记；再次保存同一文件夹只做核验，不改写原有配置。原标记不见时会提示重新挂载原来的卷。下载目录在第三步设置，也可在「设置 → 媒体库」中修改。CLI 可用 `mediaagent storage browse [PATH]` 查看同样的文件夹列表。
- 引导第三步「连接服务」会自动检查 qBittorrent、Plex、TMM 和 TMDB。展开服务即可测试并保存凭据，核对下载目录或选择 Plex 媒体库。不用下载器也可以选择下载目录，稍后再配置服务。
- 引导第四步和「设置 → 自动整理」均可选择「审批方式」，三个选项是「整理前先审批」「直接整理」「仅演练」，另有「下载完成后自动整理」开关，其余设置在「高级」中。首次引导对尚未设置的审批方式推荐「整理前先审批」，按已验证的服务预选整理后操作，点「保存并完成」时保存。已保存的选项会保留，切换审批方式时也会保留各项整理后操作的选择。规则单独指定的处理方式会列出来，可一键改为跟随上面的选择。选择会整理文件的选项时，可以勾选整理后通知 Plex 刷新、用 TMM 写入海报和影片信息、复制字幕。界面中的「计划」改称「整理方案」，「预演」改称「演练」。
- 引导第三步按媒体库文件夹名称预选唯一对应的 Plex 媒体库，选项显示名称和路径的最后两级；预选尚未保存时页面会提示。qBittorrent 需要登录时，服务行显示「登录」按钮；MediaAgent 看不到的下载位置会说明是否需要处理。「整理方式」直接列出硬链接和软链接及各自的影响。模型未设置单价时状态点不再显示为黄色，设置总览仍提示「未设置单价，无法统计花费」。
- 首次设置完成后，页面说明已有下载会自动创建整理任务，可点「查看整理进度」打开「整理 → 进行中和历史」。「待处理」和「进行中和历史」在页面可见时自动更新、按创建时间排序；鼠标或焦点停在列表中时不插入新行，改为显示「有 N 条更新」。打开「整理 → 浏览」时导航仍高亮「整理」。
- 没有识别结果时，文件行的操作显示为「选择影片」或「选择剧集」。「暂定路径」改称「建议路径」，「TMDB ID」改称「TMDB 编号」并链接到 TMDB 页面。页面第一次出现「刮削」时附简短说明。「推荐的存储布局」在页面内展开。
- 对话中按 Enter 发送，Shift+Enter 换行。输入法选词时按 Enter 不会发送，思考结束后显示「已思考」。
- 任务页、工作台和下载页改用中文状态和白话说明。失败或等待的任务会说明原因和修法，「去设置」直接打开对应的设置项，原始错误码收在「技术详情」中。识别结果正确时，点「确认识别」或「全部确认」即可，不必重新填写。取消任务和撤回在页面内确认。点击后展开的内容在按钮下方打开。缺少识别模型的任务，添加模型后可在任务页点「重试」。
- 对话中提到设置时使用网页上的名称，例如「设置 → 自动整理 → 审批方式」，不再直接给出配置键；`mediaagent chat` 只在需要运行 `config set` 时附上键名。对话页的执行方式默认跟随设置，改选只对本次对话生效。AI 的查询步骤默认折叠，「没有找到」等结果用中性文字显示，只有导致本轮失败的步骤标红。
- 下载详情可以查看关联的整理任务。审阅文件时可以跳过视频或撤销跳过，有正片时会默认跳过样片、花絮及其配套字幕。若源视频被替换，须重新核对该文件的映射和跳过决定。

### CLI 与配置

- 用 `mediaagent services detect` 查看服务连接状态。用 `mediaagent services adopt-download-folder PATH` 添加下载目录，加上 `--instance NAME --remote PATH` 可同时保存 qBittorrent 的下载路径对应关系。
- 用 `mediaagent services detect-paths qbittorrent.nas1` 或 `mediaagent services detect-paths plex` 查看路径建议，核对后加 `--apply` 保存。用 `mediaagent services test-scrape` 测试 TMM 的 HTTP 刮削。这些命令都支持全局参数 `--json`。[路径与挂载](docs/guides/paths-and-mounts.md)
- 不加 `--json` 时，任务相关命令改为中文文字输出；脚本请使用 `--json`。用 `mediaagent jobs confirm JOB_ID` 按原样确认识别结果，`--plan` 传入 `jobs show` 返回的审阅版本。
- 用 `mediaagent services confirm-tmm-path` 测试并确认 TMM 数据源路径，加 `--clear` 恢复为扫描全部数据源。用 `mediaagent jobs skip-scrape JOB_ID` 跳过等待中或失败的刮削。`config set tmm.visible_root` 写入的路径在确认前不生效。
- 用 `mediaagent jobs show JOB_ID` 查看待复核的文件。设置变化后，受影响的待批准整理方案会过期。在任务详情点「按当前设置重新生成整理方案」，或运行 `mediaagent jobs replan JOB_ID`，核对新整理方案后再批准。
- 全局选「仅演练」时，可在任务详情点「按此方案正式整理」，或运行 `mediaagent jobs replan JOB_ID --formal`。只有这个任务改为「整理前先审批」。核对后点「批准」或运行 `mediaagent jobs resume JOB_ID --approve --plan PLAN_ID` 才执行，建链仍需开启「创建媒体链接」。
- 建硬链接前会检查下载源和目标目录的实际挂载，跨挂载时任务暂停并提示修复。即使同在一个 NAS 卷，也要把共同的上级目录整体可写挂载到容器。使用默认软链接时下载源可以只读。[推荐的存储布局](docs/getting-started/deploy.md#推荐的存储布局)
- 模型后端只选了预设时，会使用该预设的服务地址。认证失败时，任务状态会指出请求的主机。添加或测试 TMM、批准 TMM 提案时会短暂等待忙碌的服务，若仍忙可稍后重试。
- 只有一个模型后端且没有设置默认后端和用途路由时，对话和识别都使用这个后端。添加第二个后端时，原来使用第一个后端的用途保持不变。`mediaagent config show` 显示对话使用的后端和选择依据。

### 安全变更

- 网页批准时同时核对整理方案和执行方式。演练任务获准后仍只记录演练。直接运行 `mediaagent apply PLAN_ID` 时，只要关联任务中有一个要求演练，就会拒绝建链。
- 设置历史隐藏服务地址中的私密路径。检测 Plex 路径时会过滤含访问令牌的分区信息和文件路径。

### 从 v0.3.0 升级

沿用原配置、挂载和状态目录，按原部署方式更新镜像并重建容器即可。配置格式沿用 v0.3.0，配置文件和数据库均无需手工迁移。启动时会自动新增表和字段，并为旧任务中已记录的源文件替换补上复核标记。

v0.3.0 中填写的 TMM 媒体库位置升级后显示「未验证」，确认前按全部数据源刮削。需要只刮削新放入的文件夹时，在「Plex 和刮削 → 高级」中点「确认数据源路径」。

v0.3.0 已完成引导的部署沿用原同步设置。若升级后才首次创建 Web 管理员，且没有任务和自动化设置，手动同步和轮询都会等待确认。完成引导，或打开「下载完成后自动整理」（CLI：`mediaagent config set automation.sync_downloads true`）即可解除等待。

### 已知限制

- 已部分整理的任务取消后，从下载页再次整理同一下载可能仍会打开已取消的任务。如果原任务由「添加下载」规则创建，重新整理时更改已放置视频的识别结果，可能将视频和配套字幕再放置一次。请核对剩余视频的片名或集数，用文件管理器将剩余视频和配套字幕复制到媒体库对应的文件夹。
- 从 v0.3.0 升级的任务，请先重新生成整理方案，核对字幕对应的影片，再批准新方案。重新生成后，管理员仍可用 `mediaagent apply PLAN_ID` 执行旧方案。旧方案会按当时记录的对应关系放置字幕，可能把字幕放到另一部影片旁。
- 管理员直接运行 `mediaagent apply PLAN_ID`、`mediaagent scrape PLAN_ID` 或 `mediaagent refresh PLAN_ID` 时，命令会直接执行相应操作，无需等待任务获准。
- 用 `mediaagent goal --files` 提交文件时不会套用下载或分类规则。请用 `--approval` 明确指定审批方式。
- 在不区分大小写的卷上，如果同一文件夹的路径写法只有字母大小写不同，「测试刮削」可能无法识别该文件夹已被整理任务占用。
- 整理执行中断后，取消因此等待的另一个任务时，文件行可能把已放置的视频列为未放置。按提示手工复制前，请先在媒体库中确认该文件尚不存在。
- 文件放置中断后，任务页可能把尚未放入媒体库的文件标为「已整理」。
- Plex 分区编号超过 2^53 时，网页比较可能把两个不同的编号视为相同。
- 首次添加自动发现的免登录 qBittorrent 时，需要先修改实例名称或分类才能保存，也可在首次设置中添加。
- 媒体库离线且未配置挂载标记时，撤回可能显示已完成，上线后链接却仍在。撤回前确认媒体库在线且能读到目标文件，并为媒体库设置挂载标记。
- 手动删除旧整理方案的硬链接后，若新整理方案在同一路径重建了指向同一文件的链接，撤回旧方案可能删掉新链接。先核对两份方案的目标，已有重用时避免撤回旧方案。
- v0.3.0 的下载任务若在完成前改过分类，重新生成整理方案时会按下载完成时的分类匹配规则。批准前核对执行方式和审批方式。
- 若同一文件在两个任务中被映射到不同影片，重新生成或恢复 v0.3.0 任务时可能采用后一次映射。批准前逐项核对影片和目标路径，必要时修正映射。
- 路径映射刚保存就继续编辑，可能提示该行已被其他人修改。刷新后核对已保存的行，再继续编辑。
- 保存设置前暂不提示哪些待批准整理方案会过期。修改权限、存储或整理策略后，到「工作台 → 待处理」核对受影响的任务并重新生成整理方案。v0.3.2 将增加保存前提示。
- 在 `.env` 中更换模型密钥（变量名不变）并重启后，引导仍沿用上次的测试结果。更换后请在「对话模型」卡片点「测试并使用」重新测试。
- 配置文件只读时，无法在「对话模型」卡片测试已有后端。可在容器中运行 `mediaagent models test 后端名` 测试。
- 媒体库本身是一个挂载、且配置目录位于其中时，文件夹浏览器不会列出这个媒体库。保存和核验不受影响，需要更换时可在「高级」中手填路径。
- 网页首次创建管理员后，用 CLI 把 `automation.sync_downloads` 设为 `false` 不会解除首次同步的等待。请完成引导，或打开「下载完成后自动整理」。
- 在设置页为 Plex 选了「没有剧集库」（或「没有影片库」）后，若在引导第三步重新保存 Plex，且 Plex 中恰有一个该类媒体库，会重新选中它。保存后请核对媒体库选择。
- qBittorrent 已有上级目录的路径对应时，服务卡片无法为其中单独挂载的子目录再添加对应。
- 下载器报告的路径中含有与密码相同的文字时，该文件夹会被隐藏并说明原因。
- 把免登录的 qBittorrent 改到需要登录的地址时，引导中的服务卡片不显示账号和密码。请在「设置 → 下载器」中为该下载器填写凭据。
- 在下载页创建整理任务后，任务状态不会自动更新。请打开任务或刷新页面查看。
- 在「改成另一部影片」中不改内容直接提交时，会丢掉识别出的版本标签（如导演剪辑版）。只需确认时请用「确认识别」。
- 部分跳过原因（如重复版本）在文件行中仍显示英文代码。`jobs confirm`、`jobs resume` 和 `jobs approve` 不加 `--json` 时仍输出原始记录。
- 跳过同一集的保留版本后，另一个版本可能仍按重复版本跳过，任务中这一集没有文件被整理。请对另一个版本撤销跳过并确认。
- 设置较多（多个模型后端、下载器和路径映射）时，聊天可能无法一次读取全部设置。请直接询问具体的设置项。
- 聊天中影响回答的查询失败后，步骤仍收在「查看 AI 做了哪些查询」中，展开后只显示「未完成」。
- 默认接受单标签主机名（如 `nas`）和 `.local` 名称。若电脑的 DNS 搜索域由不受信任的一方控制，这些名称可能被用于 DNS 重绑定。
- 会话 Cookie 不区分端口：同一 NAS IP 上的其他 Web 服务可能收到 MediaAgent 的会话 Cookie。如对同机服务不放心，请用独立域名通过 HTTPS 反向代理访问。
- 打开「通过 HTTPS 反向代理访问」不会注销之前通过 HTTP 登录的会话。打开后请修改一次管理员密码，所有旧会话会随之退出。
- 访问地址带默认端口（如 `media.example.com:443`）时，与不带端口的请求不匹配。登记域名时请不要加 `:443`。
- 同时新增下载目录后，若剧集在 TMDB 上的片名已变、原文件夹又没有编号或 NFO，新的一集可能放进新文件夹。请核对整理方案中的目标。
- 旧版无类型的去向规则把作品送到某个命名媒体库的文件夹时，Plex 可能刷新默认媒体库的分区。
- 在媒体库卡片中手填的 Plex 分区，要到下次检测时才与 Plex 核对。
- 升级后，撤回旧版的存储提案或 Plex 分区修改可能不成功。
- 引导第三步为检测到的下载路径选好本地文件夹、尚未点「设为下载目录」时，切换步骤不会提示未保存。
- 在引导中点「重新检查」Plex 失败时，已选但未保存的 Plex 分区会丢失，需要重新选择。
- 重新进入引导并保存媒体库后，媒体库语言不再跟随 TMDB 语言。需要时在「设置 → 媒体库」中分别设置。
- 在 `.env` 中更换服务地址（变量名不变）并重启后，网页上尚未保存的凭据会发往新地址。更换前请先保存或放弃网页上的凭据修改。
- 别处保存的值与草稿相同时，保存仍会要求核对。
- 网页上有未保存的修改时，不要用 CLI 修改同一服务、模型或媒体库根目录；先保存或放弃网页修改。
- 引导第三步中另一张服务卡片有未保存的修改时，在同一张卡片中连续保存可能反复提示核对。先保存或放弃另一张卡片的修改。
- 使用临时测试文件夹确认 TMM 数据源路径后，TMM 中会留下一条测试条目，请在 TMM 中删除。
- 按全部数据源刮削时，「重试」只刮削尚未刮削的条目。TMM 已按错误影片刮削的条目请在 TMM 中重新刮削。
- 确认 TMM 数据源路径，或刮削后查询 Plex 媒体库位置时，若 TMM 或 Plex 响应较慢，同时进行的批准、重试或跳过可能提示忙碌，稍后重试即可。
- 同时含电影和剧集的整理方案在等待刮削超时后，可能只重新提交其中一类。请在任务页点「重试」。
- 「有 N 条更新」按钮可能遮住列表最下方一行，滚动或点击按钮即可。

## v0.3.0

### WebUI

- 登录页提示忘记密码时如何在容器终端重置。
- 首次登录后可按引导配置模型、存储、服务及自动化权限。在「对话」管理会话、上传附件，点任务或提案的「去处理」进入工作台。
- 「工作台」集中显示待处理、任务进度、历史与审计。审阅逐文件计划后可改映射、批准或取消。批量批准前会列出所选任务中按 `apply` 执行的任务数，撤回前可查看文件清单。
- 「工作台 → 浏览」可从已完成的下载建整理任务、搜索媒体库和转换链接、匹配并执行字幕计划、检查及移除暂存附件。
- 「设置」可管理模型预设、用途路由、服务连接、存储、整理规则和权限。用量页按天、模型或用途查看 token 和估算费用，可覆盖单价并关闭联网拉价。

### CLI 与配置

- 网页保存、CLI 的 `config set`、`config unset` 和获准的配置提案共用一个设置服务，保留 TOML 注释。`config show` 查看生效设置，`config check` 定位手改错误，`config history` 和 `config revert` 查看与撤回变更。
- 新增模型和服务可以用 `models add` 和 `services add`，密钥由隐藏提示读取。`models list` 取模型列表，`models test` 测试工具调用，`credentials set` 验证并更换凭据。
- 可用 `sessions list` 管理聊天会话，`audit` 查审计，`usage` 查费用。整理审批支持用 `--plan` 指定审阅过的计划，撤回可用 `--digest` 绑定预览清单。部署包附供 AI 工具读取的 `AGENTS.md`。
- 加全局参数 `--json` 时，CLI 的结果和错误各输出一行 JSON，参数错误也返回 `invalid_arguments`。不加时输出不变。
- 动画识别可选 AniDB 加密查询，为有歧义的单个视频提供识别依据。需要配置账号和个人 UDP API 密钥。[识别与核验](docs/concepts/recognition.md)

### 安全变更

- 在设置页直接修改高风险权限、服务地址、存储根或凭据，需要近期管理员密码确认。管理员在工作台批准只改存储根的提案时，服务核验目录，无需再次确认密码。涉及 `confirm` 层的键时仍需近期密码确认。`[web] locked` 可以锁定指定键。复用凭据连接新端点时需明确确认最终地址。
- 私密文件的状态查询、读取和审批均检查文件身份，拒绝符号链接和非普通文件。为带指纹的新提案录入凭据、批准或撤回时，会核对服务配置和端点。v0.2 旧提案没有端点指纹，沿用原有检查。
- 网页批准时核对已审阅的计划 ID。计划变化后需重新审阅。本地管理员用 CLI 批准时，传 `--plan` 可绑定已审阅的版本，省略时批准任务当前的计划。预演任务获准后仍不写库。撤回按预览摘要确认，并在逐项删除前检查文件身份。

### 从 v0.2.x 升级

1. 在原部署目录停止所有共用状态目录的容器。先备份 `config.toml`、`.env`、`compose.yaml`、`state/` 和 `private/`，保留文件权限。把新部署包校验并解压到另一个目录。
2. 在原部署目录运行 `mkdir config && mv config.toml config/`。核对 `config/` 和 `config/config.toml` 的属主和组。例如运行 `sudo chown 1000:1000 config config/config.toml`，将 `1000:1000` 换成容器的实际 UID/GID，并确保该用户可写配置目录。保留原来的状态库、凭据、下载和媒体库路径。
3. 更新 `compose.yaml`，采用新包的镜像摘要。将所有服务原来的单文件绑定改为可写目录 `./config:/config/settings`。保留原项目名、其他挂载、端口和 profiles。用 `docker compose config --quiet` 检查后，运行 `docker compose pull`，按原有 profiles 运行 `docker compose up -d`。
4. 首次使用可写目录启动时，服务将原文件备份到 `state/config.toml.v0.2.bak`，把 v0.2 已批准且仍生效的提案写入 `config/config.toml`。只有逐项比对的生效值一致时才完成迁移并记录历史，旧数据保留。发现差异时中止迁移，保持只读并报告原因。迁移成功后保留上述备份。迁移失败且没有待恢复事务时，备份改名为 `state/config.toml.v0.2.failed.bak`。按提示核对原配置与相应备份后再重试。
5. 在工作台检查配置提示、存储状态和配置历史，或在容器中运行 `mediaagent config check` 和 `mediaagent config history`。仍使用旧挂载时继续读取 v0.2 的覆盖值；若另一个容器已迁移，旧挂载会报错，请统一挂载并重建容器。

### 已知限制

- 外部程序仍可能恰好在撤回检查文件身份之后、删除之前替换同一路径。这个窗口从 v0.2 起就存在。撤回期间暂停会改动同一批文件的其他程序。
- 费用为估算，缺单价或用量时只累计已知部分。没有预算和超支自动停用。harness 的费用在外部工具查看。智谱需手填模型 ID。
- 文件编辑器与设置服务并发保存时，最后一次指纹核对到替换文件之间仍有窗口。若手改被覆盖，可检查 `state/config-backups/` 和编辑器历史。即使只是把默认值显式写入，排队的计划也可能需要重新生成。部分设置（如 `tmdb.include_adult`）不参与策略版本比较。
- 共用状态卷的容器应一起升级。混用新旧挂载时，计划核验缓存与账户写入仍有竞态。Compose 部署请在容器内操作 CLI。
- 私密目录依赖宿主机权限保护。有权在主机替换整个私密目录的用户也能读取凭据。写入已经确认并替换 TOML 后若发生中断，恢复时仍可能在原确认失效后补交数据库记录。
- 正在执行的一轮聊天可能继续使用轮换前的密钥。模型服务商也可能在返回内容中回显它收到的密钥。更换环境变量里的凭据后，引导无法辨别变量值的变化，请在服务页重新测试连接。
- 待处理提案很多时，分页查询仍有开销。定时扫描间隔上限为 366 天。

## v0.2.1

这是一个安全修复版本，建议所有 v0.2.0 用户升级。`config.toml` 和 `.env` 无需修改。

**从 v0.2.0 升级：**

1. 在原部署目录停服，备份 `state` 和 `private`（以及自定义的 Compose 文件）。
2. 下载并校验 `MediaAgent-deploy-v0.2.1.tar.gz`，解压到单独目录。
3. 新版 `compose.yaml` 只更新了镜像摘要。把新文件中各服务的 `image:` 行替换到你的 `compose.yaml`，或像 v0.2.0 升级步骤第 3 步那样把自定义内容合入新文件。
4. 沿用原来的项目名、`-f` 文件和 profiles，运行 `docker compose pull`，再运行 `docker compose up -d`。

从 v0.1.0 直接升级时，请按下文 v0.2.0 的升级步骤操作，下载的部署包换成 v0.2.1 版。

### 安全修复

- **WebUI 不再能在批准前覆盖正在使用的凭据。** v0.2.0 中，对同一地址的服务发起配置提案（例如只改分类）后，在聊天凭据卡片中填写的值会立即替换线上的密码或令牌，批准时的验证拦不住错误的值，回滚也恢复不了旧值。现在 WebUI 只能写入提案新分配的凭据文件；同一字段在提案待批准期间可以重新填写，其他已有凭据需要新建提案才能更换。
- 每个需要新凭据的提案都使用从未用过的新引用名，服务迁走后再迁回原地址也不会复用旧文件。
- 终端 `private-input` 与 WebUI 录入、提案批准使用同一把锁，批准过程中录入会返回 `busy`，稍后重试即可。
- 凭据中包含换行等控制字符时，在发出请求前直接报错，错误信息不再带出凭据原文。

### 改进

- 镜像同时提供 amd64 和 arm64 版本，ARM 架构的 NAS 和运行 64 位 Linux 的树莓派可以直接使用部署包。
- 新增 `propose_credential_rotation`：在聊天中说明要更换 qBittorrent、TMM 或 Plex 的凭据，助手会提出更换申请，MCP 和 CLI（`mediaagent call`）也可以直接调用。批准时先用新凭据验证连接，成功后才切换；回滚恢复原来的凭据。
- 对 `config.toml` 中配置的服务只修改分类等公开设置时，沿用原有的凭据来源（`*_env` 或 `*_file`）和 `url_env`，不再要求重新填写凭据。地址比较不区分主机名大小写，也忽略默认端口和末尾的 `/`。
- 聊天中的凭据卡片只显示仍需填写的字段，页面重新获得焦点或提交失败后自动刷新状态。

### 已知限制

- 网页上暂时无法批准提案，也没有单独更换凭据的入口；批准仍需运行 `mediaagent call approve_setup`。完整的网页设置与审批将在 v0.3.0 提供。

## v0.2.0

### 重要变更（升级前必读）

从 v0.1.0 升级时，请先停服备份，在 worker 启动前核对原数据库、存储挂载和旧任务。具体命令见[升级步骤](#升级步骤)。

- **启动前保存要长期保留的附件。** 旧版暂存的字幕也计入 `state/subtitle-uploads/` 的总额度。默认单文件上限 64 MiB、总量 1 GiB，超过 30 天的附件按修改时间清理。升级后的第一轮就可能清理，`consult` 模式也会运行清理。启动前请另存原件，按需调整 `[uploads]`。仍被可继续的任务、待执行字幕计划、未结束的 harness 目标或近期活跃聊天引用的附件会保留。近期活跃的旧聊天若调用过附件工具却未记录输入，会暂缓清理。
- **新建整理任务默认预演。** 任务、匹配的触发规则和生效的 `[automation]` 都省略 `execution` 时，新任务使用 `dry_run`。旧任务沿用已保存的 `body.task_policy`。缺少该字段的旧任务先取生效的 `[automation].execution`，该值也缺省时才按 `apply` 处理。
- **要沿用批准后建链的行为，先查生效配置。** 按升级步骤运行 `mediaagent call setup_status`。已批准的自动化提案会覆盖 TOML 同名键。若需默认实跑，在已有的 `[automation]` 段设置 `execution = "apply"`。新增或修改生效的 `execution` 后，旧建链计划或排队的授权下载可能报 `policy_changed`。请在任务页点「按当前设置重新生成整理方案」，核对文件去向。下载请求按实例和种子哈希去重，重复提交会返回原任务；确认原授权仍适用并恢复原策略后，可以重试失败的请求。
- **检查脚本的自动执行权限。** 在 `managed`、`autonomous` 模式下，普通或 harness 目标的最终策略为 `auto` + `apply` 且不同于该触发器的有效默认策略时，需要 `[permissions]` 中的 `auto_execute_tasks = true`。默认已是这组策略时无需覆盖权限。`plan` 模式允许提交这类目标，实际整理仍等人工批准。
- **整理预演的范围。** 直接调用 `submit_downloads` 现在会在提交时保存后续整理策略。即使整理选了 `dry_run`，授权下载仍可能向 qBittorrent 添加种子。
- **迁移字幕上传脚本。** `attach-subtitle` 已弃用，仍校验字幕后缀并拒绝空文件。`mediaagent upload` 支持文件或 `--stdin`，可暂存空文件和其他后缀，成功时同样返回 `root` 和 `path`。将引用用于字幕计划时仍要通过字幕校验。

#### 脚本和集成需要注意

- 解析 CLI/MCP JSON 时请允许新增字段。完整任务对象新增 `updated`，旧记录缺值时返回 `created` 的值。`storage` / `storage_status` 的每个根保留 `online`，并新增 `status`（`online`、`offline`、`not_configured`）。
- `get_setup_proposal` 和 `list_setup_proposals` 返回的每个提案新增 `credentials` 数组，每项含 `field`、`reference`、`provided`。`propose_service` 创建提案时仍返回原格式。
- 首次打开 v0.1.0 数据库时自动增加 `web_admin`、`web_sessions` 两张表，以及可空的 `jobs.updated` 和 `audit.interface` 两列。历史审计行的 `interface` 为 `NULL`，`PRAGMA user_version` 仍为 2。
- `attach-subtitle` 暂存失败时，stderr 的弃用提示之后才是错误 JSON，请解析最后一行。单文件或暂存区总额度超限均返回 `upload_too_large`（v0.1.0 单文件超限为 `invalid_subtitle`）。
- Web 登录凭据或设置码错误返回 `authentication`（401），改密时当前密码错误返回 `invalid_password`（403），登录或首次设置尝试过频返回 `rate_limited`（429）。资源目录返回非对象，或 `search_resources` 收到的 `items` 缺失、不是列表或含非对象项时，返回 `remote_error`。
- 直接导入 Python 服务类的脚本请改用 `from mediaagent.app.service import Service`。已有 CLI 命令和参数、MCP 工具名和参数、配置键均保留。

### 升级步骤

1. 进入 NAS 上的原部署目录。下文所有 Compose 命令都要沿用原项目名（包括原来的 `-p`）、`-f` 文件及其顺序和 `--env-file`。先运行 `docker compose --profile '*' ps`，确认列出的是原来的容器，再停服备份。

   以下示例使用默认目录。请把自定义 Compose 覆盖文件、环境文件和证书加入归档清单。配置、状态或凭据使用其他路径或符号链接时，备份其实际内容。停服后，确认原数据库的其他写入方也已停止。

   ```sh
   (
     set -eu
     docker compose --profile '*' stop
     backup_dir=$(mktemp -d ../MediaAgent-v0.1.0-backup.XXXXXX)
     set -- state private config.toml .env compose.yaml
     if [ -d tls ]; then set -- "$@" tls; fi
     test -s state/mediaagent.sqlite3
     tar -czf "$backup_dir/deployment.tar.gz" "$@"
     tar -tzf "$backup_dir/deployment.tar.gz" >/dev/null
     tar -tzf "$backup_dir/deployment.tar.gz" state/mediaagent.sqlite3
     printf '备份成功：%s\n' "$backup_dir/deployment.tar.gz"
   )
   ```

   任一命令失败即停止升级。只在看到“备份成功”、核对归档含原数据库及所需配置和凭据后继续。

2. 从[本版 Release](https://github.com/RoboQing/MediaAgent/releases/tag/v0.2.0)下载 `MediaAgent-deploy-v0.2.0.tar.gz` 和同名的 `.sha256` 文件，放在原部署目录。先校验，再解压到单独目录。

   ```sh
   bundle_dir=$(mktemp -d) &&
     sha256sum -c MediaAgent-deploy-v0.2.0.tar.gz.sha256 &&
     tar -xzf MediaAgent-deploy-v0.2.0.tar.gz -C "$bundle_dir"
   ```

3. 校验和解压成功后，把新版部署文件复制到原部署目录。对照备份，把自定义挂载、读写权限、网络和端口合并到新版 `compose.yaml`，检查所有启用的服务都指向原来的目录。保留新版各服务的镜像摘要。

   ```sh
   cp "$bundle_dir/MediaAgent/compose.yaml" "$bundle_dir/MediaAgent/config.example.toml" .
   ```

   保留原 `.env` 和 `config.toml`。对照新版 `config.example.toml` 核对 `[automation]` 的执行方式以及要使用的 `[web]` 设置。若保留示例的默认端口映射，将示例的整个 `[web]` 段合入配置后再启用网页。按需设置 `[uploads]` 的 `max_file_bytes`、`max_total_bytes` 和 `retention_days`。

4. 保持常驻服务停止，沿用原 profiles 检查配置并拉取镜像。下面的一次性容器先检查原数据库是否存在，再打开它。若使用自定义状态或凭据目录，请将示例路径替换为原部署在容器内的实际路径。

   ```sh
   (
     set -eu
     docker compose config --quiet
     docker compose pull
     docker compose run --rm --no-deps --entrypoint sh mediaagent -ec \
       'test -s /config/state/mediaagent.sqlite3 && test -w /config/state && test -w /run/mediaagent-secrets'
     docker compose run --rm --no-deps mediaagent storage
     docker compose run --rm --no-deps mediaagent call setup_status
     docker compose run --rm --no-deps mediaagent jobs list --limit 100 --offset 0
   )
   ```

   - 对照原部署核对数据库、源目录、媒体库及挂载标记。空的状态目录会让应用新建数据库。`storage` 即使发现离线目录也能正常退出，请逐项确认预期的根都存在，且 `online` 为 `true`。
   - 查看 `setup_status` 返回的生效自动化策略和权限。用熟悉的任务 ID 核对历史记录，检查未结束任务的 `body.task_policy`。超过 100 条时，将 `jobs list` 的 `--offset` 依次改为 100、200 等继续查看。
   - 确认旧任务可以继续执行，并已备份要保留的附件、核对 `[uploads]` 保留期。启动后的第一轮就可能同步下载、推进旧的 `apply` 任务并清理到期附件。

5. 以上核对全部通过后，用原部署的 profiles 恢复服务。

   ```sh
   docker compose up -d
   ```

   可选：启用 WebUI，读取最近一次启动日志中的设置码。在 NAS 本机打开 `http://127.0.0.1:8080`。从其他电脑访问时，先按 [WebUI 入门](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/getting-started/webui.md)建立 SSH 隧道，再在该电脑打开同一地址。确认管理员已创建后再启用 HTTPS 反向代理。

   ```sh
   docker compose --profile web up -d web
   docker compose logs web
   ```

6. 用新任务验证预演。选择一个能识别、尚未入库的视频，按[第一次整理](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/getting-started/first-run.md)将其 `root` 和 `path` 存成非空清单。使用新文件名（下例为 `state/upgrade-preview.json`），保留原有清单。以下命令需要允许创建任务的模式，`dry_run` 只约束本次验证任务。

   ```sh
   docker compose exec mediaagent mediaagent goal organize_and_scrape --files /config/state/upgrade-preview.json --approval auto --execution dry_run
   ```

   将 `JOB_ID` 换成新任务的 ID。等待处理并运行以下命令，确认状态为 `DRY_RUN`。

   ```sh
   docker compose exec mediaagent mediaagent jobs status JOB_ID
   ```

   若为 `NEEDS_INPUT`，先看 `error` 或 `decision`。若视频与库中内容冲突，请换一个尚未入库的视频重新预演。若需要人工映射，准备好映射文件后运行：

   ```sh
   docker compose exec mediaagent mediaagent jobs resume JOB_ID --mappings /config/state/mappings.json
   ```

   手工补映射后，即使原先选择自动批准，也可能进入 `NEEDS_APPROVAL`。此时核对计划和 `body.task_policy.execution`，确认是本次 `dry_run` 任务后再批准，检查返回状态为 `DRY_RUN`。

   ```sh
   docker compose exec mediaagent mediaagent jobs resume JOB_ID --approve
   ```

### 新功能

- **WebUI。** 启用 Compose 的 `web` profile 后，从 NAS 本机或 SSH 隧道按页面提示创建管理员，以用户名和密码登录。“概览”显示执行策略、最近任务、服务连接和存储空间。“AI 助手”支持上传附件、实时查看工具进度和断线后续接进度。配置提案需要密码或令牌时，在专用凭据卡片录入，凭据值直接写入私有目录。服务配置仍需编辑 `config.toml`。“设置”页目前提供配置指南，网页设置向导和其他业务页面将在后续版本开放。
- **CLI 与配置。** `mediaagent web` 启动网页服务，`mediaagent web reset-password` 在交互终端重置管理员密码，`mediaagent upload` 暂存通用附件，供聊天、harness 目标或字幕计划按引用使用。`[web]` 设置监听地址、端口、允许的主机和 TLS，`[uploads]` 设置附件大小、总量和保留期。
- **普通 MCP 新增 4 个只读工具。** `list_downloads` 列出下载器中的种子及关联任务，`list_setup_proposals` 列出配置提案及状态，`list_goals` 列出 harness 目标及待决事项数，`inspect_uploads` 检查附件内容、预览文本或列出压缩包成员。
- **聊天助手和目标 MCP。** 聊天助手新增 `list_downloads`、`suggest_mounts`、`inspect_uploads`，并可用已有的 `get_setup_proposal` 查看配置提案。已认证的目标 MCP 会话也可调用 `inspect_uploads` 和 `get_setup_proposal`。
- **本地 operator 和 Web 接口。** 两者均可用 `start_chat` 开始后台对话、用 `get_chat_turn` 读取进度与回复、用 `web_overview` 查看概览、用 `approve_jobs` 逐项批准任务。这四项能力仅向这两个接口开放。`run_worker_once` 仅供本地 operator 运行一轮后台调度。[能力与 MCP 工具](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/reference/capabilities.md)
- **审计。** 能力调用产生的审计记录标明接口（CLI、MCP、Web、聊天、识别或目标会话）。Web 账户操作的审计接口统一记为 `web`，包括从 CLI 执行的 `web reset-password`。提交提案返回对象 ID 时，记录可关联到该对象。历史记录仍可读取。

### 改进与修复

- **任务与审批。** 批量审批会重新核对每项任务是否仍待审批，单项读写失败也会继续处理其余任务。
- **挂载建议。** `suggest_mounts` 挑选媒体库样本时可使用指向授权存储的符号链接。它生成的 Compose 建议将源目录标为只读、媒体库设为可写，并转义路径中的 `$`。硬链接需要共享可写挂载时，会提示人工核对。

### 安全

- WebUI 对管理员密码使用带随机盐的 scrypt 哈希。首次设置码只在尚无管理员时生成，写入服务启动日志，创建账户后失效。是否需要输入设置码取决于服务看到的直连地址，回环连接可免填。登录尝试按来源地址限速，修改或重置密码会注销所有会话。
- Compose 默认只将 WebUI 端口发布到宿主机的 `127.0.0.1:8080`。服务校验 `Host`，非 GET 请求还校验 `Origin` 和 CSRF 令牌。内容安全策略（CSP）限制资源来源为本站并禁止页面被嵌入。
- 新增[安全政策](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/SECURITY.md)，说明支持的版本和私下报告漏洞的方式。

### 文档

[中文文档首页](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/README.md)收录了从部署到第一次整理的操作步骤，以及路径挂载、自动化与审批、链接迁移、字幕、授权下载和故障排查指南。可按需查阅 [CLI 命令](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/reference/cli.md)、[能力与 MCP 工具](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/reference/capabilities.md)、[配置键](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/reference/configuration.md)和[错误码](https://github.com/RoboQing/MediaAgent/blob/v0.2.0/docs/reference/error-codes.md)。

## v0.1.0

首个公开版本。
