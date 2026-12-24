# 识别与核验

[English](recognition.en.md) · [用户手册](../README.md)

识别由 MediaAgent 负责。文件名规则和模型都只提出候选身份，每个候选都要经过 TMDB 核验后才会进入计划。

## 身份从哪里来

按优先级：

1. **人工确认的映射。** 你在任务中通过 `jobs resume --mappings` 确认过的映射会被记住，相同的文件（按源和指纹判断）以后规划时直接采用。在 `mediaagent plan --mappings` 中提供的映射只用于本次计划。
2. **文件名规则。** 规则解析出标题、年份、季集后，在 TMDB 中查找对应条目。
3. **模型后端。** 规则无法确认的文件，连同规则的猜测和风险原因，交给模型复核。未配置模型时转为人工确认。

人工映射的写法：

```json
[
  {"index": 0, "type": "movie", "tmdb_id": 123},
  {"index": 1, "type": "tv", "tmdb_id": 456, "season": 1, "episodes": [1, 2]},
  {"index": 2, "ignore": true}
]
```

- `index` 是文件在源引用清单中的序号。
- 剧集需要 `season` 和 `episodes`；一个文件最多对应两集，且必须连续。TMDB 中不存在的季集会被拒绝。
- 电影可以加 `edition`（如 `"Director's Cut"`），目标文件名会带上 `{edition-...}`。
- `ignore: true` 表示不整理这个文件。

## 规则结果何时需要复核

`[recognition] verify` 控制对规则结果的信任程度：

| 取值 | 行为 |
|---|---|
| `auto`（默认） | 以下情况的规则结果交给模型复核 |
| `always` | 所有规则结果都要经模型确认 |
| `never` | 直接信任规则结果 |

`auto` 下需要复核的情况，以及任务状态 `decision.rule_hints` 中对应的风险原因：

| 风险 | 含义 |
|---|---|
| `rule_error` | 规则解析出的季集在 TMDB 中不存在 |
| `specials_numbering` | 第 0 季（特别篇） |
| `alternate_numbering` | TMDB 为该剧登记了替代编号（绝对集数、DVD 顺序等） |
| `verification_required` | `verify = "always"` 时，所有规则结果都标记此项 |
| `collection_context` | 同一合集中有其他文件需要模型判断，此文件随整个合集一起复核 |

同一合集中只要有一个文件需要模型判断，整个合集都交给模型，以便发现集数偏移。模型可以查询 TMDB 剧集分组，把发布组的编号（例如按绝对集数或按季度分段）换算成 TMDB 的季集。

## 模型结果的核验

- 模型给出的映射同样经过 TMDB 核验。缺少 ID、季集不存在、一个文件超过两集等错误会交回模型修正一次，修正结果记录在 `decision.correction`。
- 配置了独立复核后端（`[intelligence] reviewer`）时，模型的结果要先经复核同意；有异议时整个合集等待人工确认。
- 模型用完了工具、轮次或时间预算时，规划自动重试一次，仍未完成才等待人工确认。
- 模型没有核实任何作品时，任务等待人工确认。

## 部分确认

合集中只有部分文件能确认时：

- 已核实的文件照常整理；
- 其余文件留在下载目录，列入计划的 `notes.needs_review`，附原因和说明，任务不会因此整体停在 `NEEDS_INPUT`；
- 配置了独立复核后端时，部分结果也要先经复核同意。

**附加内容。** 无剧情的附加内容（Logo、Menu、NCOP/NCED、PV/CM、Preview、TV-SPOT 等），模型判为附加内容且文件名可以佐证时直接跳过，记入 `notes.skipped_sources`；缺少文件名佐证的跳过同样列入 `needs_review`，原因为 `unverified_supplement`。

**重复版本。** 同一集的多余版本可以由模型标记跳过，但必须指明保留的是哪个文件，且两者身份一致。

## 成人内容

`[tmdb] include_adult` 默认是 `false`，影响 TMDB 搜索和跳过成人内容的判断：

- 常规搜索排除成人条目，补充查询命中的成人候选只返回 ID、标题和日期等识别字段，并标记 `excluded`；
- 文件名规则恰好对应这类条目时直接跳过，不调用模型；
- 模型请求以 `adult_content` 跳过文件时，MediaAgent 向 TMDB 核实该条目确有成人标记后才接受。

跳过的文件留在下载目录，记录在 `skipped_sources`。人工或模型直接提交 `tmdb_id` 映射时，核验会检查作品身份及季集，但不会检查 `adult` 标记；这类映射仍可进入计划。

## 目标路径

- 默认布局：电影 `Movies/标题 (年份)/标题 (年份).扩展名`，剧集 `TV/标题 (年份)/Season 01/标题 (年份) - S01E01.扩展名`。标题和年份来自 TMDB，语言为 `[library] language`。
- 只匹配引用清单中的外置字幕。字幕须与视频同源、同目录，去掉扩展名后与视频同名或以视频名加 `.` 开头（如 `Film.mkv` 和 `Film.zh-CN.srt`）。
- `[[destinations]]` 可以替换 `Movies` 或 `TV` 这一级目录。
- **加入已有剧集。** 新剧集放进库中该剧已有的目录，沿用原有的季目录命名。已有目录按 `tvshow.nfo` 中的 TMDB 编号、目录名中的 `{tmdb-ID}`，或“标题 (年份)”加原名识别。匹配到多个目录时使用默认布局，并在计划的 `notes.ambiguous_existing_works` 中列出这些目录。

## 查重

归档查重会缓存作品目录信息，任务核验时实时扫描匹配到的剧或电影。冲突的版本及路径记录在计划的 `skipped` 中，一个任务中确认缺失的集仍然可以继续。写入前会重新核验现有文件，有歧义的映射需要复核。旧库中有无法归属到作品的非常规目录时，可以对指定计划运行 `mediaagent validate PLAN_ID --full-scan`。

## 任务状态中的识别记录

`mediaagent jobs status JOB_ID` 的 `decision` 字段记录识别过程，常用的字段有：

| 字段 | 含义 |
|---|---|
| `question` | 需要你回答的问题 |
| `rule_hints` | 每个未被直接采用的规则结果及其风险原因 |
| `backend_indices` | 交给模型判断的文件序号 |
| `verified_mappings` | 通过核验的映射 |
| `file_issues` | 未通过核验的文件及原因 |
| `review_status` | 独立复核结果：`agreed`、`disputed`、`not_configured` 或 `partial` |
| `correction` | 交回模型修正的文件及修正结果 |
| `deferred` | 留在下载目录、等待复核的文件 |
