# Troubleshooting

[中文](troubleshooting.md) · [User guide](../README.en.md)

## Where to start

For one movie, open the full job under **Organize → History** and compare the **source file, destination path and status**. If several jobs stop at once, use the health check in Settings to see whether storage and services are online.

| What you see | What to check first |
|---|---|
| Automatic is selected, but a job is waiting | Check pending items. Correct uncertain titles. If you previously saved a correction, check all destinations, then confirm and organize |
| I can see the destination path but the player can't find it | Check whether the file is still a preview or waiting for approval. Only an organized row indicates a verified file in the library. If it's organized, [check the player's paths](paths-and-mounts.en.md) |
| Editing one episode changed another episode and a subtitle | Compare the previous and proposed destinations. Two episodes cannot use the same destination. Pair the subtitle with the correct video in the same folder |
| The download says two episodes remain but this page shows one | Counts cover the entire download, excluding subtitles. Check other pages. After the original job ends, [organize a remaining episode separately](automation-and-approval.en.md#organize-remaining-files) |
| Another job is handling the file | Open the existing job. Manual review reserves its files until completion or cancellation. Canceling preserves files already in place |
| A version change triggers `database_version` | Keep the original directory intact and [prepare a new empty state directory](../getting-started/deploy.en.md#existing-installations). Leave the originals and library in place |

<details>
<summary>Check job details and logs</summary>

- `mediaagent jobs show JOB_ID` displays the file list and suggested actions.
- In `mediaagent jobs status JOB_ID`, `status` and `step` tell you where the job stopped. Check `error` for the problem, `decision` for the [identification process](../concepts/recognition.en.md) and `warnings` for issues such as a metadata language mismatch.
- `docker compose logs mediaagent` shows download sync and scan errors from the worker.
- `mediaagent call setup_status` and `mediaagent storage` let you check the configuration and storage.

Errors include `code` and `message`. See [Error codes](../reference/error-codes.en.md).

</details>

## Settings will not save

- **Pending plans would need regeneration.** Check the number of affected plans. Cancel to keep your edits in the form. If you continue saving, follow the link to the affected jobs. For `plan_impact` in the CLI, see [Confirm changes affecting pending plans](../reference/cli.en.md#confirm-changes-affecting-pending-plans).

  **Check the mode before regenerating.** To inspect destinations first, save **Manual review** under **Settings → Automation**, open the affected job and regenerate its plan with current settings. With **Automatic**, eligible new plans may run immediately. Jobs with manually saved corrections still wait for confirmation.
- **Read-only configuration.** Check the file path, permissions and loading errors in **Settings → System** or run `mediaagent config show --json`. Replace old read-only single-file mounts with [writable directory mounts](../getting-started/deploy.en.md) for every container sharing the state volume. For syntax errors after a manual edit, follow the location from `mediaagent config check`.
- **`configuration_changed`.** Open settings changes in the organization history or run `mediaagent config history`. Check later manual edits, service URLs and credential status. Refresh and review again. Generate a new proposal from the current settings if prompted.
- **Confirm a redirected credential.** Reusing a credential at a changed endpoint triggers `permission_denied` and a confirmation request. Check whether the new address should receive that credential, including any address resolved from `url_env`. In the web app, approve the exact address shown and verify your password. In the CLI, add `--confirm-redirect ENDPOINT` to the original command.
- **Forgotten administrator password.** Run `docker compose exec web mediaagent web reset-password` in the deployment directory and enter a new password at the prompt. This ends all sessions. Sign in again with the same username.

## A plan or destination changed

| Message | Next step |
|---|---|
| `plan_changed` | Keep the current window open and compare your draft with the latest destinations. Someone may have organized the same episode, changed a pairing or replaced a file. Reopen the job and check its file list. In the CLI use `mediaagent jobs show JOB_ID` for the latest version and [preview the batch again](automation-and-approval.en.md#cli-and-advanced-settings) |
| `rollback_changed` | Preview rollback again and check the entries and digest. Running `rollback PLAN_ID` without a digest also returns this code to request confirmation |
| `target_changed` | The destination content, file identity or path mapping differs from expectations. Preserve existing files, check other programs and storage mappings and review the plan |

## Model connection test

With `no_tool_call` the model replied directly to the test. Try again or switch models. With `no_tool_support` the service rejected the tool parameters. Check whether the preset, endpoint and model support tools. Verify the service URL and model name in **Settings → AI assistant**, then test and use the model. A successful test selects the backend for chat.

## Offline storage

For `online: false` in `mediaagent storage`, check the reported reason.

- `storage_unavailable` means an inaccessible folder or missing mount marker. Check the mount on the host and the Compose bind paths. After verifying the correct volume, create the marker file specified in `[mount_markers]` under that root.
- `unsafe_path` indicates a symbolic link or another reparse point in the root or a parent. Mount the actual folder directly.

Affected jobs enter `WAITING_EVENT` and keep retrying until storage returns. Restart containers if needed after reconnecting mounts.

## Hard link failures

The library step of guided setup checks hard links for each source. In this example, `/volume1/downloads` and `/volume1/media` share the `/volume1` prefix but use separate container mounts. If the hard link check shows a cross, expand the technical details to see the mount example. It assumes both folders are under `/volume1/data`. Check your actual layout first.

![The source and library folders use different mounts, blocking hard links](../images/guide-en/04-separate-mounts.png)

The `hardlink_cross_mount` message identifies the source folder, library folder and stage of failure.

- **Different mount IDs during preflight.** Docker treats separate binds as separate mounts even on one host disk. Bind the common parent once with write access, for example `/volume1/data:/data`, then recreate the affected containers.
- **`EXDEV` during linking.** Check for separate mounts first. If you already bind `/data` as a single directory, check for different filesystems. Btrfs blocks links across subvolumes even with the same mount ID. Keep both folders on the same filesystem and Btrfs subvolume. Alternatively choose `link_mode = "symlink"` under `[library]` and give Plex and TMM access to the source.

Run `mediaagent config check` to recheck the root mounts and `mediaagent jobs status JOB_ID` to see the step waiting for input.

- **`NEEDS_INPUT / plan`.** Fix the mounts or switch to symbolic links. Run `mediaagent jobs resume JOB_ID` to replan, then review the result.
- **`NEEDS_INPUT / apply`.** The existing plan records the entries already processed. To continue with hard links, repair the mounts without changing settings or paths, then resume the existing plan with `mediaagent jobs resume JOB_ID`. To switch to symbolic links, preview and undo the original plan in history before changing the link mode and resuming. From the CLI, use `mediaagent rollback PLAN_ID` to preview, then `mediaagent rollback PLAN_ID --digest DIGEST` after checking the files.
- **Interrupted rollback.** Run `mediaagent jobs resume JOB_ID` to keep checking and undoing remaining links from the original plan. At `NEEDS_INPUT / rollback`, check the destinations and retry from job details or preview the rollback again. Changes to unlinked sources still allow rollback of other verified links.
- **Older plan awaiting approval.** After changing storage paths or completing rollback, use the resume command to replan the original job's files. Manual jobs require approval of the new plan. If another job owns the files, its ID appears in the message. Wait until it completes or is rolled back before retrying.

Regenerate standalone plans after a link mode change too. [Paths and mounts](paths-and-mounts.en.md#hard-links)

## Downloader

In this screenshot from the services step, qBittorrent saves to `/downloads` and MediaAgent found matching files under `/volume1/downloads`. A message that no downloads currently use this location means no current work is needed there. A matched folder still needs to be adopted. Check that both paths point to the same files, then set it as a download folder.

![The location reported by the downloader and the matching path in MediaAgent](../images/guide-en/06-download-paths.png)

To change mappings after setup, follow these steps.

1. Check download folders in **Settings → Libraries**. Add any missing local folder, name it, choose its path and save.
2. Under **Settings → Downloaders**, find the qBittorrent instance, expand the advanced manual mapping options and run automatic detection.
3. Compare example files from both sides, select the mappings and save. [Detection and manual mapping](paths-and-mounts.en.md)

- `authentication` means qBittorrent sign-in failed. Check credentials in `.env` or credential files and the qBittorrent Web UI access restrictions.
- `unmapped_download` means the downloader's path cannot be mapped to a source. Check the `qbit.INSTANCE` PathSpace view and source root if configured. Otherwise check the remote prefixes in `mappings`.
- `download_changed` can indicate an incomplete torrent, a changed file list or a new location. Processing retries after completion.
- **Sync created no jobs.** If the first setup is pending, finish it or enable automatic processing of completed downloads. Check the instance's `mappings` or `qbit.INSTANCE` view. Confirm the torrent is complete and contains a video. For background sync, check `sync_downloads` under `[automation]`. Run `mediaagent sync` to inspect results by instance. Existing completion events reuse their original jobs.

## A job has stopped

| Status | Meaning and next step |
|---|---|
| `WAITING_EVENT` | Waiting on a service or an automatic retry. Temporary errors allow up to eight attempts. Offline storage and insufficient model quota keep waiting |
| `NEEDS_INPUT` | Check titles, years, seasons and episodes. Resolve conflicts or skip the affected files. For scraping, fix TMM and retry |
| `NEEDS_APPROVAL` | Review the videos and subtitles, then confirm and organize. The CLI equivalent is `mediaagent jobs resume JOB_ID --approve --plan PLAN_ID` |
| `FAILED` | Fix the reported cause and retry, or run `mediaagent jobs resume JOB_ID` to continue from the failed step |

Check these errors for more detail.

- For `permission_denied`, check whether you are in consultation mode. Live runs need permission to create links. For TMM and Plex, check permission to write posters and metadata and to request Plex refreshes.
- For `policy_changed`, permissions, storage or effective automation settings have changed. For an organization job, [check the current approval mode](#settings-will-not-save), then regenerate the plan using current settings. Queued authorized downloads reuse the job for the same instance and hash. See [Authorized downloads](authorized-downloads.en.md#submit-a-download).
- With `duplicate_media` or `target_conflict`, the title is already in the library or several sources target the same location. The job returns to planning and waits for input.
- For `busy`, another operation is running. The job retries automatically.

## Identification

- If a rule result was not adopted, check `decision.rule_hints` for each file. See [Identification and verification](../concepts/recognition.en.md).
- `decision_budget` means the collection exceeded the model context or the model ran out of tool calls, turns or time. Planning retries once, then waits for manual input. Increase backend limits such as `context_chars` or `max_turns` or split the collection.
- `invalid_decision` means the model failed to return a valid result. Follow the same steps.
- `remote_quota` means the provider has insufficient quota. Identification first tries configured fallback backends. If quota is still insufficient, the job retries no sooner than 30 minutes later. Chat reports an error and stays on the selected backend.

## TMM and Plex

In this example *Inception* is already in the library, but scraping has stopped. TMM did not create the NFO containing the title, year and other metadata before the timeout. Read what happened, then review the possible causes and suggested fixes.

![Scraping timeout with an explanation, retry and skip actions](../images/guide-en/12-scrape-failure.png)

1. Open the TMM data source instructions. Here MediaAgent sees `/volume1/media/Movies`. In TMM, check that a data source contains that same folder using the path visible to TMM. By default MediaAgent scans all data sources.
2. For symbolic links, check that TMM and Plex can follow the links to the original videos. If only some titles lack metadata, check their matches individually in TMM.
3. After fixing the issue, retry (`mediaagent jobs resume JOB_ID`). To refresh and verify Plex first, skip scraping and continue (`mediaagent jobs skip-scrape JOB_ID`). The job records that scraping was skipped.

- `tmm_pending` means TMM is busy or the request was just submitted. MediaAgent checks again automatically. The default timeout is 10 minutes. Change the maximum wait in minutes under **Settings → Media server and metadata**.
- For `scrape_failed` or `scrape_unresolved`, try the scrape test under **Settings → Media server and metadata**. Review its scan scope and file writes before confirming. If a folder already contains metadata, the test can skip it and keep the existing files.
- The `metadata_language` warning indicates a mismatch between the scraped title and `language` under `[library]`. Adjust the scraping language in TMM.
- `plex_pending` means Plex has yet to index all paths. MediaAgent retries automatically. If the job says a step remains, automatic verification has paused. Check Plex section IDs and paths under **Settings → Libraries**. Confirm the suggestions and save. Check whether Plex can read linked source files, then verify again from the job. In the configuration file, check `visible_root` under `[plex]` and the target library's `plex_section`. [Paths and mounts](paths-and-mounts.en.md)

## Other issues

- `Private input requires an interactive terminal` means you must run `private-input` in an interactive terminal. Avoid `-T` and piped input.
- `missing_dependency` can indicate missing 7-Zip for `.7z` archives, ffprobe for embedded subtitles or MCP dependencies. The official image includes these. For a custom installation, run `python -m pip install ".[mcp,recognition]"` from the project root in your Python virtual environment. Install system programs too, for example `sudo apt-get update` and `sudo apt-get install ffmpeg 7zip` on Debian systems offering these packages. Verify that `ffmpeg`, `ffprobe` and `7z` or `7zz` are on the runtime user's `PATH`.
- For `database_version`, keep the original state directory and use the corresponding version to inspect its records. To try this version, [start with a separate empty state directory](../getting-started/deploy.en.md#existing-installations).
