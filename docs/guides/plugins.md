# 让 MediaAgent 按你的习惯工作

[English](plugins.en.md) · [用户手册](../README.md)

只整理电影和剧集，可以直接用默认设置。想让几台电脑都跳过同样的花絮，或连接自己的授权资源服务，再到**设置 → 系统 → 插件**。

## 先试试跳过拍摄花絮

1. 找到预装的 **Behind the Scenes**，点「启用」。它会匹配名为 `Behind the Scenes` 的文件夹。
2. 到「设置 → 自动整理 → 忽略规则」，选一个源目录试用。检查正片和花絮各自的结果。个人规则先匹配，之后依次检查已启用的插件，第一条命中就停止。
3. 新任务会保留跳过原因。跳过的文件仍留在源目录。如果只剩下要跳过的文件，任务会请你核对。误跳过时可在审阅中恢复。

停用插件后，新任务不再使用它。已有任务保留当时的判断。想把某个视频加回待审任务，在文件清单点「撤销跳过」，核对片名和去向。整批都被跳过时，请按提示逐项核对。若这是一次「只看效果」的任务，还可以点「按当前设置重新生成整理方案」，重新生成后仍是演练。[人工审阅和自动执行](automation-and-approval.md)

## 安装别人分享的插件

插件是一个小的 JSON 文件。它可以列出要忽略的文件，或说明怎样从你指定的服务读取资源。安装前请核对分享者、插件标识和每条规则。

1. 展开「添加或更新插件」，选择文件或粘贴清单，点「预览插件」。预览不会访问服务。
2. 检查文件夹名、文件名后缀，或将要访问的搜索和详情路径。点「确认安装」。如需验证管理员身份，按页面提示操作。
3. 安装后仍是停用状态。确认影响范围再启用。若同一时间有人修改了设置，刷新设置后重新预览。

**更新、停用或移除**都在这里完成。同一标识的新版本必须保留类型并提高版本号。更新后需要重新启用。停用保留内容，移除会同时停用。要退回旧版本，在系统页的设置历史里核对变更后撤回。预装插件可停用，随应用更新。

[正式版附件](https://github.com/RoboQing/MediaAgent/releases/latest)里有两个预装插件的独立 JSON 文件，文件名中带有各自的版本号。核对下载文件请用同名 `.sha256`。界面里的清单摘要按解析后的内容计算，文件换行和缩进不会影响它。校验值只能核对内容，仍要确认来源可信。

## 自己写一个忽略插件

复制下面的内容到「插件清单」。它跳过 `Making of` 文件夹里的视频，也跳过 `Film-interview.mkv`，保留 `Film.mkv`。

```json
{
  "api": 1,
  "id": "home.extras",
  "name": "Home video extras",
  "version": "1.0.0",
  "kind": "ignore",
  "contributes": {
    "rules": [
      {"kind": "folder", "value": "Making of"},
      {"kind": "suffix", "value": "-interview"}
    ]
  }
}
```

- `folder` 匹配完整文件夹名，`suffix` 匹配去掉扩展名后的末尾。两种规则均忽略大小写，每个插件可写 1 到 32 条。规则适用于所有源目录。只对一个来源生效时，请使用个人忽略规则。
- 给自己的插件换一个标识，例如 `family.interviews`。用句点连接两到四段，每段以小写英文字母开头，可包含数字和连字符。`mediaagent.` 留给预装插件。
- 以 UTF-8 保存为 `.json`，每个文件最多 16 KiB，可装 24 个自定义插件。只分享 JSON 文件，避免附带配置、令牌和媒体清单。[下载示例](../../examples/plugins/custom-ignore.json)

## 接入自己的资源目录

预装的 **MediaAgent Catalog** 使用[授权下载的默认接口](authorized-downloads.md)。没有配置资源服务时不会发起搜索。已有自己的服务，可以从[自定义目录示例](../../examples/plugins/custom-catalog.json)开始，改成服务实际使用的路径和字段名。

| 示例中的字段 | MediaAgent 会怎样使用 |
|---|---|
| `search` | 在管理员设置的服务地址下请求 `GET /v1/find?term=Film&count=5`，读取 `results` 数组 |
| `item` | 通过 `GET /v1/detail?resource_id=a1` 核实详情。也可只写 `{"path":"/items/{id}"}`，用路径传标识 |
| `fields` | 把服务的 `resource_id`、`name`、`bytes`、`resolution`、`uri` 分别读作资源标识、标题、字节数、清晰度和下载链接 |

路径只允许同一服务下的固定路径段。服务地址和令牌在「设置资源服务」里单独填写。**切换目录后，请先测试连接**。同一时间只能使用一个目录。停用或移除当前目录后，需自己选择下一个目录。更换目录后，请重新搜索并审阅未批准的下载提案。

插件接口 1 只接收上述两种声明，无本机脚本入口。自定义计算可以在你维护的服务端完成。详情必须由服务明确返回布尔值 `authorized: true`。MediaAgent 仍会核对下载策略、文件大小、标识、权限和目标位置。插件不能代替用户批准、修改凭据或直接操作文件。

<details>
<summary>使用命令行安装同一份清单</summary>

```sh
mediaagent plugins preview custom-ignore.json
mediaagent plugins install custom-ignore.json --digest DIGEST --revision REVISION
mediaagent plugins list
mediaagent plugins enable home.extras --revision NEW_REVISION
```

把 `DIGEST` 和 `REVISION` 替换为预览返回的 `digest` 和 `revision`。启用时使用安装完成后最新的 `revision`。更新时先预览，再把 `install` 改为 `update`。文件或设置有变化时需要重新核对。

要用当前规则重新计算整个待审方案，运行 `mediaagent jobs replan JOB_ID --plan PLAN_ID`，填入任务和原方案的标识。

</details>
