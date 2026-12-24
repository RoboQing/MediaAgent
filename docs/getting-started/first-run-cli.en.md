# Organize your first movie from the CLI

[中文](first-run-cli.md) · [User guide](../README.en.md)

Start by inspecting a plan, then preview a job and finally try a small live run. The first two steps record plans and jobs without changing the library. Set `sync_downloads = false` under `[automation]` before starting the background service for the first time so you can choose the files.

Prepare a source folder, a library folder, a writable state directory and a TMDB read token. Check your setup.

```sh
mediaagent storage          # Look for online: true on every root
mediaagent call setup_status
```

The CLI uses the first nonempty value of `LC_ALL`, `LC_MESSAGES` and `LANG`. In Docker, these come from the container. Run `mediaagent config set ui.language en` to switch both the web app and CLI to English or `mediaagent config unset ui.language` to restore automatic selection. This leaves metadata languages unchanged. [Language settings](../reference/configuration.en.md#ui)

Regular settings take effect on the next call. After changing deployment settings, restart services that use the file.

## Ask AI for setup help

First add and test a chat model with `mediaagent models add`. The first command below explicitly starts guided setup. On a new installation this delays the initial download sync. To check progress without changing sync behavior, run `mediaagent chat --topic guide "How far along is setup?"`.

```sh
mediaagent call update_guide_state --args '{"values":{"inProgress":true},"initialize":true}'
mediaagent chat --topic guide --propose "Check my current settings and help me finish the next step."
```

Check the suggested paths, service URLs and changes. Follow the prompt to enter credentials separately with `private-input --proposal`. Keep passwords and tokens out of chat. Run the suggested `approve_setup` command to start testing. MediaAgent saves the changes once the tests pass. If they fail, correct your input and approve again or abandon the proposal with `discard_setup`.

Use the printed continuation command to resume the conversation. After connecting a downloader, check the download folder and path mapping separately. Verify your services or skip the rest, then choose the automation mode. After reviewing the current settings, run the command to finish setup and release the initial sync. If the settings changed, resume the conversation, review them again and use the new command.

For a question about one setting, name a page and a field. Only turns with `--propose` can prepare a change.

```sh
mediaagent chat --topic automation --field automation.execution "Will completed downloads be organized immediately?"
mediaagent chat --topic automation --propose "Require approval before organizing."
```

## 1. Inspect a plan

List the media files in a source folder.

```sh
mediaagent scan --source nas1
```

The output contains source file references and their fingerprints. Save the references you want to organize in a list, for example `state/files.json` on the host.

```json
[
  {"root": "nas1", "path": "Film.2024.1080p/Film.2024.1080p.mkv"},
  {"root": "nas1", "path": "Film.2024.1080p/Film.2024.1080p.zh-CN.srt"}
]
```

Use references from the scan. If you have no external subtitles, include just the video. Generate a plan.

```sh
mediaagent plan /config/state/files.json
```

A plan lists each source path and its destination in the library. A typical layout looks like this.

- Movies use `Movies/Title (Year)/Title (Year).mkv`.
- TV episodes use `TV/Title (Year)/Season 01/Title (Year) - S01E01.mkv`.

Include external subtitles in the reference list. They must be in the same directory on the same source and share the video's filename prefix. For an existing series, new episodes follow its folder and season naming conventions. The examples show the defaults from earlier configurations. Choose defaults in **Settings → Libraries** or save an override for a title in job details. [Automation and approval](../guides/automation-and-approval.en.md)

The `plan` command uses filename rules and TMDB verification only. It lists unresolved files and explains why. For these, prepare a manual mapping.

```json
[{"index": 0, "type": "movie", "tmdb_id": 123}]
```

For TV, use `{"index": 0, "type": "tv", "tmdb_id": 456, "season": 1, "episodes": [1]}`. Each file can contain up to two consecutive episodes. Use `{"index": 0, "ignore": true}` to skip a file. The `index` is the position in the file list, starting at zero. Manual mappings also go through TMDB verification.

```sh
mediaagent plan /config/state/files.json --mappings /config/state/mappings.json
```

Inspect and validate the plan at any time.

```sh
mediaagent show PLAN_ID
mediaagent validate PLAN_ID
```

The `validate` command checks destination conflicts and existing copies of the same title in the library.

## 2. Preview a job

With the built-in goal `organize_and_scrape`, the job first tries filename rules and TMDB. This example needs no model. You can supply uncertain mappings by hand.

```sh
mediaagent goal organize_and_scrape --files /config/state/files.json --approval manual --execution dry_run
```

Keep the returned job ID. By default the worker waits 30 seconds between cycles. Processing time depends on the polling interval, the length of the current cycle and the queue. Check the result.

```sh
mediaagent jobs pending           # Jobs awaiting approval or input
mediaagent jobs status JOB_ID     # Job status, plan ID and evidence
mediaagent show PLAN_ID
```

A preview job finishes in `DRY_RUN` once planning succeeds. Check the destination paths with `mediaagent show PLAN_ID`.

If only part of a collection was verified, the plan can proceed with those videos. Check `notes.needs_review` for files left to review and `skipped` for items skipped because of conflicts.

If the job stops at `NEEDS_INPUT`, look at `error` or `decision.question` in `jobs status` to see what it needs. Find the files with `mediaagent jobs show JOB_ID` and [preview a batch of edits before saving](../guides/automation-and-approval.en.md#cli-and-advanced-settings). Once there are videos to organize and the conflict check passes, the job continues in its saved mode, here `DRY_RUN`. Check the plan and make sure `body.task_policy.execution` is `dry_run`. MediaAgent remembers mappings confirmed locally through `jobs resume --mappings` for the same files in future plans.

A free-form `goal` such as `Organize this movie` bypasses filename rules. It needs an identification model, manual mappings or previous confirmations for those files. With neither mappings nor a model the job enters `NEEDS_INPUT`.

## 3. Try a small live run

### Create links

Enable `create_links = true` under `[permissions]`. Check that the library is writable, then regenerate and inspect the plan under the new settings. For links only, set `seed_nfo = false` under `[library]`. The `apply` command runs the plan through the linking step.

```sh
mediaagent plan /config/state/files.json   # Add --mappings /config/state/mappings.json as needed
mediaagent validate PLAN_ID
mediaagent apply PLAN_ID
```

### Scrape metadata and check indexing

A live job with files to organize proceeds from linking to `scrape → refresh → verify`. For connected TMM or Plex services, check permissions before you begin. A missing permission for a configured service stops the job after link creation. For both services, enable all three permissions in `config/config.toml`.

```toml
[permissions]
create_links = true
scrape_metadata = true
refresh_plex = true
```

Pick a list that hasn't been organized yet. Save the job ID. When the job reaches `NEEDS_APPROVAL`, inspect the plan and approve it. To change a title or subtitle, you can [preview and confirm the edits together](../guides/automation-and-approval.en.md#cli-and-advanced-settings).

```sh
mediaagent goal organize_and_scrape --files /config/state/files.json --approval manual --execution apply
mediaagent jobs status JOB_ID
mediaagent show PLAN_ID
mediaagent jobs resume JOB_ID --approve --plan PLAN_ID
```

Approval creates links immediately. The worker checks the NFO scraped by TMM, refreshes Plex and verifies indexing by path and TMDB identity. It skips scraping if TMM is unconfigured and skips refresh and indexing checks if Plex is unconfigured. After the remaining steps succeed, the job reaches `COMPLETED`. Web job details and `mediaagent jobs status JOB_ID` show skipped steps and their reasons. See [Job states and steps](../concepts/jobs.en.md).

### Apply a preview from qBittorrent

The command `mediaagent notify nas1 TORRENT_HASH` creates a job from a completed torrent's file list using matching rules and `[automation]`. Repeated `notify` or `sync` calls reuse the job when the instance, hash, time added and file list are unchanged. To organize those files, check write permissions and run `mediaagent jobs replan JOB_ID --formal`. Inspect the new plan and its ID. Check the destinations before approving.

## Undo a plan

Check the files in the rollback preview, then supply the returned digest in the second command.

```sh
mediaagent call preview_rollback --args '{"plan_id":"PLAN_ID"}'
mediaagent rollback PLAN_ID --digest DIGEST
```

Rollback removes links created by the plan and unchanged seed NFO files written by MediaAgent. The originals stay intact.

## Next steps

- [Process completed downloads automatically](../guides/automation-and-approval.en.md)
- [Convert links or migrate an existing library](../guides/link-conversion-and-migration.en.md)
- [Troubleshoot problems](../guides/troubleshooting.en.md)
