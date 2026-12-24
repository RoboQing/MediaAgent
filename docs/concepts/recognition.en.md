# Identification and verification

[中文](recognition.md) · [User guide](../README.en.md)

MediaAgent checks each proposed movie or episode against TMDB before it can enter a plan. Filename rules and models supply candidates.

## Where matches come from

MediaAgent uses the following order of precedence.

1. **Manually confirmed mappings.** Mappings confirmed in a job with `jobs resume --mappings` carry over to future plans for the same file, identified by its source and fingerprint. A mapping supplied to `mediaagent plan --mappings` applies only to that plan.
2. **Filename rules.** Rules extract a title, year, season and episode, then look up the corresponding TMDB entry.
3. **Model backend.** Files that rules cannot confirm go to a model along with rule suggestions and reasons for uncertainty. Without a model they go to manual review.

A manual mapping list looks like this.

```json
[
  {"index": 0, "type": "movie", "tmdb_id": 123},
  {"index": 1, "type": "tv", "tmdb_id": 456, "season": 1, "episodes": [1, 2]},
  {"index": 2, "ignore": true}
]
```

- `index` is the file's position in the source reference list.
- TV episodes need `season` and `episodes`. Each file can contain up to two consecutive episodes. TMDB must list those seasons and episodes.
- Movies can have an `edition` such as `"Director's Cut"`. The destination filename includes `{edition-...}`.
- The flag `ignore: true` skips that file.

## When rule matches need review

Set `verify` under `[recognition]` to control how MediaAgent handles rule matches.

| Value | Behavior |
|---|---|
| `auto` (default) | Send uncertain results to the model in the cases below |
| `always` | Require model confirmation for every rule result |
| `never` | Accept rule results directly |

The job's `decision.rule_hints` records the reasons for review.

| Reason | Meaning |
|---|---|
| `rule_error` | The season or episode parsed by the rule is missing from TMDB |
| `specials_numbering` | Season 0 (specials) |
| `alternate_numbering` | TMDB lists an alternate order such as absolute or DVD numbering |
| `verification_required` | Every result is flagged when `verify = "always"` |
| `collection_context` | Another file in the same collection needs model review, so this file goes with it |

If even one file in a collection needs model review, the model receives the collection together to help detect numbering offsets. It can query TMDB episode groups to convert a release group's numbering, such as absolute numbering or separate parts of a season, to TMDB seasons and episodes.

## Check model results

- Model mappings also go through TMDB. The model gets one correction attempt for a missing ID, nonexistent episode, more than two episodes per file or similar error. See `decision.correction` for the result.
- When `reviewer` under `[intelligence]` names a separate backend, it must agree with the model's result. A disagreement sends the entire collection to manual review.
- If the model exhausts the tool, turn or time budget, planning retries once. If still incomplete, it waits for manual review.
- If the model verified no titles, the job waits for manual review.

## Partial results

When only part of a collection can be identified, verified files can still proceed. The rest stay in the download folder. The plan lists them in `notes.needs_review` with reasons and explanations. Unresolved files alone do not put the whole batch in `NEEDS_INPUT`. A configured independent reviewer must also agree with partial results.

**Extras.** Logos, menus, NCOP/NCED, PV/CM, previews and TV spots can be skipped as extras when the model identifies them as such and the filename supports that classification. They appear in `notes.skipped_sources`. Without filename evidence, proposed skips appear in `needs_review` with `unverified_supplement`.

**Duplicate versions.** The model may propose skipping an extra version of an episode if it identifies the retained file and both have the same verified identity.

## Adult content

The `include_adult` setting under `[tmdb]` defaults to `false`. It affects TMDB searches and decisions to skip adult titles.

- Regular searches exclude adult entries. Supplementary searches return only identification fields such as ID, title and date for adult candidates, marked `excluded`.
- A filename rule matching such an entry skips it without calling a model.
- When a model proposes skipping a file for `adult_content`, MediaAgent verifies the adult flag with TMDB before accepting the skip.

Skipped files remain in the download folder and appear in `skipped_sources`. A direct `tmdb_id` mapping from a human or model verifies identity, season and episodes without checking the `adult` flag. Such mappings can still enter a plan.

## Destination paths

- Default examples are `Movies/Title (Year)/Title (Year).ext` for a movie and `TV/Title (Year)/Season 01/Title (Year) - S01E01.ext` for TV. Titles and years come from TMDB in the language configured by `[library] language`.
- Only external subtitles in the reference list are matched. A subtitle must be in the same source folder and directory as its video. Without the extension, the subtitle must match the video's basename or start with that basename and a dot, as in `Film.mkv` and `Film.zh-CN.srt`.
- A `[[destinations]]` entry can replace the `Movies` or `TV` folder.
- **Existing series.** New episodes use the existing series folder and season naming. MediaAgent looks for the TMDB ID in `tvshow.nfo`, a `{tmdb-ID}` folder tag, or a title and year together with the original name. If several folders match, it uses the default layout and lists the folders in `notes.ambiguous_existing_works`.

## Duplicate checks

MediaAgent caches title folder information and scans the matching series or movie during verification. The plan lists conflicting versions and paths in `skipped` while confirmed missing episodes can proceed. MediaAgent checks existing files again before writing and sends ambiguous matches for review. If older folders use conventions that make titles hard to identify, run `mediaagent validate PLAN_ID --full-scan` on the plan.

## Identification details in job status

The `decision` field in `mediaagent jobs status JOB_ID` records how the files were identified.

| Field | Meaning |
|---|---|
| `question` | Question for you to answer |
| `rule_hints` | Rule results held for review and the reasons |
| `backend_indices` | File indices sent to the model |
| `verified_mappings` | Verified mappings |
| `file_issues` | Files that failed verification and why |
| `review_status` | Independent review result, one of `agreed`, `disputed`, `not_configured` or `partial` |
| `correction` | Files sent back to the model for correction and the results |
| `deferred` | Files left in the download folder for review |
