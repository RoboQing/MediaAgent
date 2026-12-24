# Automation and approval

[中文](automation-and-approval.md) · [User guide](../README.en.md)

Want MediaAgent to plan each completed download and wait for you to check it? Open **Settings → Automation**, enable automatic processing of completed downloads, choose **Manual review** and save.

These choices are independent. The first determines when MediaAgent picks up files from your **source folder**. The second controls when it writes to your **library folder**. You can also pick one movie yourself and let MediaAgent organize it automatically.

## When to start

| What you want | What to set |
|---|---|
| Start when qBittorrent finishes | Connect the downloader, set the download folder and enable automatic processing of completed downloads. The worker also checks **previously completed downloads** |
| Watch a folder you fill yourself | Under the advanced file check options, select the source folders to scan each cycle or schedule a folder and interval |
| Choose files yourself every time | Turn off processing of completed downloads, clear both scan lists and save. Disable any separate completion hook in qBittorrent |

**To try it once**, disable download processing and folder scanning. Under **Advanced**, choose **Preview only**. Check any rule specific to this download also uses preview, then save. In **Downloads**, expand a completed item and create a job under the current policy. Existing jobs keep their original mode.

**Use a folder you fill yourself** for videos that have finished copying. If the folder isn't listed, add it under **Settings → Libraries → Download folders** and save the folder list. By default, files become eligible 60 seconds after their last modification and are grouped into jobs by folder. For active downloads, let qBittorrent decide when a file is complete. A pause in writes can make a partial file look ready to a scanner.

During first-time setup, save and finish at step 4, approval. If the page says setup is pending, you can browse downloads first and sync once setup is complete.

## When to write to the library

Choose an approval mode and save it.

| Preference | Choose | What happens |
|---|---|---|
| Check each batch | Manual review | MediaAgent lists originals, new names, subtitles and destinations. It waits for you to confirm and organize |
| Handle exceptions only | Automatic | Files that pass the checks go into the library. Uncertain titles, episodes and conflicts remain for you to review |

**How does Preview only differ from Manual review?** Suppose you want to try a TV naming scheme. With **Preview only**, the job ends when the preview is ready. Its results stay in the history, and you can select the files again. The library stays unchanged. The job makes no TMM or Plex calls. Choose preview during setup or under **Advanced** later.

**Manual review** leaves a pending job. It keeps those source files reserved so you can return tomorrow to make changes. To abandon it, open the original job and cancel it.

For a live run, enable the permission for the selected method under **Advanced → Allowed actions**. Choose **Create links in the library** or **Copy videos and subtitles to the library** as appropriate. Moving originals needs its own permission and individual approval. Check the metadata permission for built-in TMDB or TMM and the refresh permission for Plex, Jellyfin or Emby.

A warning about separate rules means matching downloads may use other approval or execution modes. To apply your choices consistently, use the option to make these rules follow the selected settings, then save.

## Keep just the main feature

Suppose your source folder contains `Dune.2021.mkv`, `Dune.trailer.mkv` and `Dune.trailer.zh.srt`. By default only the movie goes into your library. The trailer and its subtitles stay in the source folder. The job shows why MediaAgent skipped each file. Downloads and seeding continue as usual.

**Want this trailer?** In a job awaiting review, find the trailer in the file list and choose **Undo skip**. Its paired subtitles come back with it. Check the title and destination before you approve. Your next download will still use the same rules. If every video in a batch matches a rule, MediaAgent asks you to review the batch.

**Want to change what gets skipped next time?** Open **Settings → Automation → Ignore rules**.

1. Switch off any of **Samples**, **Trailers** and **Extras folders**. The built-in rules leave videos with episode numbers such as `S00E01` alone so you keep specials.
2. To skip videos inside any folder called `Interviews`, choose **Add ignore rule**, select **Folder name** and enter `Interviews`. For files such as `Dune.interview.mkv`, select **Filename ending** and enter `.interview`. You can restrict either rule to one source folder.
3. Pick a source and choose **Test rules** to check which videos would be skipped. Testing creates no jobs. Choose **Save** to keep the changes or **Cancel** to discard them. To return to the original three rules, restore the defaults and save.

New plans use the saved rules. Existing plans stay as you reviewed them. To apply your changes to an existing job, regenerate the plan and review it again.

## Give animated movies their own library

Suppose you want animated movies in **Animated Movies**, other movies in **Movies**, and animated series in **TV**. One movie rule is enough.

1. In **Settings → Libraries**, add **Animated Movies**, choose the **Movie** type and save. Use the same type when adding that folder to Plex, Emby or Jellyfin.
2. Under **Library routing rules**, choose **Add category rule**, select **Animation** and choose **Animated Movies** as the destination. The library type limits the rule to movies.
3. Choose a familiar movie and enter its TMDB ID. Check the proposed library and the reason before saving the rule.

There are also presets for documentaries, kids, variety shows and Chinese-language titles. For Japanese animation, start with Animation and add `JP` as the country. Both conditions must match. If you enter several comma-separated values in one field, any of those values can match.

**What if a movie matches both Animation and Kids?** Move the rule you prefer up the list. The first match wins. New episodes stay alongside existing episodes. Your choice for this job and saved library exceptions take precedence over category rules. Titles that match no rule use the default library for their type.

## Include resolution in a filename

Open **Settings → Libraries → Filename templates**. Select **Built-in example** and add ` [{quality}]` at the end of the TV filename. For example, `{title} - S{season}{episodes} [{quality}]` gives `North Shore - S01E02-E03 [3840x2160].mkv`. Matching subtitles follow the video name and keep their language markers and extensions.

Choose a verified video from a job to check its folder, subtitle paths and potential conflicts. Resolution comes from the video stream. If it cannot be read, the preview shows `unknown`. Remove the field if you prefer to omit it. Select **Save filename template** after checking the result.

Templates control filenames only. **Changing rules and templates leaves existing files and pending plans in place.** To use new settings in a pending job, regenerate the plan and review the destinations.

## What to review

Home, pending items, history and download details all open the same plan. Review the plan or open the full job to see the whole batch. If candidates already exist, you can review all matches together.

### Check the matches

Suppose you downloaded two episodes and one Chinese subtitle. Episode 1 was identified as episode 2, so the subtitle also points to episode 2.

1. Correct the match next to the first video. Select the right series and set season 1, episode 1.
2. Look at where both episodes will go. The subtitle should follow episode 1. If it still points to the wrong video, select the first episode in the same folder as its paired video.
3. To put just this batch in Anime, select that TV library for this job. Save a lasting override only if future episodes of this series should also go there. An existing series folder still receives new episodes.
4. Check all videos and subtitles. If the destinations look right, **confirm and organize** once. To finish later, **save the matches** and come back through pending items. Closing the dialog discards unsaved edits.

Saving just one row records that movie or episode's identity. **After a manual save, even an Automatic job waits for confirmation.** For a preview job, finishing the review produces only a preview.

To skip a video just for this job, choose **Skip**. The file stays in the source folder.

### Use a correction for the next episode

Your download is named `Seasons.2023.S01E03.mkv`, but your metadata provider lists these episodes under season 2. Here’s how to put the next episode in season 2 as well.

1. Choose **Correct match** for this video, pick the series and set the season to 2. To **correct this job only**, go straight to reviewing the destinations.
2. To keep this choice for later, select **Remember this match**. Compare the current and proposed matches for the videos in this batch. Choose **Cancel rule** if the scope looks wrong.
3. Choose **Save match rule**. **This job is still waiting for you.** Other videos in it keep their current matches. Review the destinations and subtitles, then confirm and organize or save your edits for later.

When `Seasons.2023.S01E04.mkv` arrives in the same source folder, MediaAgent checks season 2, **episode 4**. The `{episode}` marker takes its value from the new filename. A different source name, year, original season or similar title will not match. Missing episodes, uncertain numbering for specials and conflicting rules may need your review.

**Want to change the season or forget a rule?** Go to **Settings → Automation → Saved corrections** and expand the title. Edit **Target season** and save, or choose **Remove match rule**. Movies match the entire filename without its extension. To change the title, preview a new correction for the same pattern and check which rule it will replace.

If you point a source at a new location, check its rules first. Saved rules follow the source name. After a change of location, settings history blocks restoring old rules for that source.

### Review and approve a plan

**Two people can review at the same time.** You can organize the first episode while someone else handles the second, as long as both plans are still valid. If two different videos target episode 1, the later submission stops and the first video and subtitles remain in place.

- **Plan changed.** Compare your draft with the current plan. Someone may have changed a subtitle pairing, a background job may have placed the same episode or the original file may have been replaced. Check the latest file list before resubmitting. Note any edits you want to keep before closing the window.
- **Destination conflict.** Review the year, season, episodes, subtitles and existing files. Correct or skip the conflicting entries. Generated plans may already have skipped a duplicate video together with its subtitles. Verify the actual scope.
- **Batch approval.** Select the jobs, choose the action to approve selected jobs, check the scope and approve. The results appear separately for each job.
- **Rollback or link conversion.** Open the corresponding action and review the paths separately. Regular organization preserves existing videos and respects disabled permissions.

### When to review a fresh plan

- To apply one preview, leave **Preview only** selected. Open the original job and choose to organize with this plan. Check the new plan, then confirm and organize. Future jobs still use preview.
- After changes to permissions, folders or modes, check **Settings → Automation**. In job details, regenerate the plan using the current settings. Replanning keeps previews read-only and honors manual review requested for that job. To organize a preview, choose to run that plan for real and review it before approving.
- For a new default destination, select a library of the same type in **Settings → Libraries**, make it the default and save the library settings. Existing files stay in place.

## Organize remaining files

Before any files enter the library, correct matches in the original job. Once some videos are in place, first finish or cancel that job. Cancellation preserves organized files.

1. Open **Downloads**, expand the download and choose to organize a remaining video separately.
2. Check the filename, subtitles and approval mode, then confirm job creation. Each new job covers one video and available subtitles clearly paired with it.
3. Open the new job to follow its progress. It inherits the approval and execution modes of the original job. A preview stays a preview.

If another job already handles that video, open it. Separate organization is available only for jobs linked to a download.

## After files are in place

Depending on your settings, MediaAgent asks TMM to fill in metadata, requests a refresh of the corresponding Plex sections and checks the indexed paths. It skips unconfigured services.

- **Missing TMM metadata.** Check that the TMM data sources include the library folder and retry. If the page offers to skip scraping and continue, you can refresh the library and verify indexing first.
- **Plex verification still pending.** Check the paths Plex sees. Wait for the scan to finish, then verify again. See [Troubleshooting](troubleshooting.en.md#tmm-and-plex).
- **Undo an organization job.** Go to **Organize → History → Jobs** and select rollback for that job's plan. Check the links and NFO files to remove, then confirm. Preview again if the list changes.

## CLI and advanced settings

<details>
<summary>Select downloads, scan folders and inspect jobs</summary>

Use the commands you need. Replace `INSTANCE`, `HASH`, `JOB_ID` and `PLAN_ID` with the downloader instance name, torrent hash, job ID and plan ID.

| Task | Command |
|---|---|
| Process one completed download | `mediaagent notify INSTANCE HASH` |
| Sync the downloader immediately | `mediaagent sync` |
| List files in a source folder | `mediaagent scan --source nas1` |
| Scan and enqueue jobs | `mediaagent scan --source nas1 --enqueue` |
| List jobs awaiting approval or input | `mediaagent jobs pending` |
| Show job status or the full file list | `mediaagent jobs status JOB_ID` or `mediaagent jobs show JOB_ID` |
| Inspect the plan or scan the entire library for duplicates | `mediaagent show PLAN_ID` or `mediaagent validate PLAN_ID --full-scan` |

In CLI-only setups the background service polls qBittorrent by default. Set `automation.sync_downloads = false` to turn off polling while keeping `sync` and `notify` available. If web setup is pending, check `download_sync_wait` with `mediaagent call setup_status`. Finish setup or run `mediaagent config set automation.sync_downloads true` to enable polling.

If qBittorrent runs the completion hook on the Compose host, set its external program to `docker compose exec -T mediaagent mediaagent notify nas1 %I`. Polling and notifications can run together. A matching instance, hash, time added and file list identify the same job. Repeated syncs keep preview jobs in preview mode.

For a remaining video, run `mediaagent download-files INSTANCE HASH` and copy the complete command under the video with `--organize` and `--review-version`. Downloader indices can have gaps. Check the list again if it changes.

</details>

<details>
<summary>Test an ignore rule before you save it</summary>

Suppose you want to skip files ending in `.interview` only in the source named `downloads`. List the current rules, then try the change.

```sh
mediaagent config ignore
mediaagent config ignore --set suffix --value .interview --source downloads --preview downloads
```

Check the matches and replace `REVISION` below with the revision from the test output. If someone has changed the settings in the meantime, test again.

```sh
mediaagent config ignore --set suffix --value .interview --source downloads --revision REVISION
```

`--source` limits where the saved rule applies. `--preview` selects the folder to test this time. To see which files a job skipped and why, run `mediaagent jobs show JOB_ID`.

</details>

<details>
<summary>Confirm, correct or skip one match</summary>

Run `mediaagent jobs show JOB_ID`, find the video in `work_rows` and note its `index` and the job's `review_version`. For a correct candidate, confirm just that row.

```sh
mediaagent jobs confirm JOB_ID --plan REVIEW_VERSION --index 0
```

For a correction, first search for the title and check its year. Choose a result with a valid ID that isn't marked `excluded`.

```sh
mediaagent call search_metadata --args '{"title":"Dune","kind":"movie"}'
```

Save the following as `mapping.json`. Copy `index`, `source_revision`, `root` and `path` from the file row. Use the result's `id` for `tmdb_id`. For movies you can specify an `edition`. For TV use `"type":"tv"` with a season and one episode or two consecutive episodes, for example `"season":0,"episodes":[1,2]`.

```json
[{"index":0,"source":{"root":"downloads","path":"Dune.mkv"},"source_revision":"SOURCE_REVISION","type":"movie","tmdb_id":438631}]
```

You can include multiple edits in the same file. Each row needs the matching `index`, `source` and `source_revision` from the list. To pair a subtitle with another video, set `video_index` on the subtitle row to the job index of a video in the same folder. Preview the entire batch first.

```sh
mediaagent jobs resume JOB_ID --plan REVIEW_VERSION --mappings mapping.json --preview-review
```

Check the videos, subtitles and skipped files. Once there are no conflicts and you are ready to organize, use the same file and review version. Supply the returned `review_token` in the next command.

```sh
mediaagent jobs resume JOB_ID --plan REVIEW_VERSION --mappings mapping.json --review-token TOKEN --approve
```

Omit `--approve` to save just the correction. Run `mediaagent jobs show JOB_ID` again to see the latest plan. After `plan_changed`, check and preview again. The earlier `--preview` option still previews a single match.

To skip a file keep its source and revision, for example `[{"index":0,"source":{"root":"downloads","path":"Dune.mkv"},"source_revision":"SOURCE_REVISION","ignore":true}]`. To restore it, set `ignore` to `false`. Indices start at zero. For a file marked `source_changed`, check the new file and include the latest `source_revision`. See [Identification and verification](../concepts/recognition.en.md).

</details>

<details>
<summary>Remember a match, change its season or remove it</summary>

Run `mediaagent jobs show JOB_ID` and copy the job’s `review_version` and the video’s source, filename, index and `source_revision`. Use the format in the previous section to put **one video** in `mapping.json`. Preview the matches, then use the returned `token` in the second command.

```sh
mediaagent jobs remember JOB_ID --plan REVIEW_VERSION --mappings mapping.json
mediaagent jobs remember JOB_ID --plan REVIEW_VERSION --mappings mapping.json --token TOKEN
```

Neither command approves the job. Follow the previous section to apply the correction to this job as well. For saved rules, start by listing their numbers and the settings revision. This example changes rule 1 to season 2.

```sh
mediaagent config corrections
mediaagent config corrections --at 1 --season 2 --revision REVISION
```

To remove a rule, list the rules again and check its number. Use the latest revision in `mediaagent config corrections --remove 1 --revision REVISION`. Saving also prints an undo command.

</details>

<details>
<summary>Regenerate, approve, retry or undo</summary>

| Task | Command |
|---|---|
| Regenerate with current settings | `mediaagent jobs replan JOB_ID` |
| Turn a preview into a live plan awaiting approval | `mediaagent jobs replan JOB_ID --formal` |
| Approve the plan you reviewed | `mediaagent jobs approve JOB_ID --plan PLAN_ID` or `mediaagent jobs resume JOB_ID --approve --plan PLAN_ID` |
| Approve in job order | `mediaagent jobs approve JOB_ID1 JOB_ID2 --plan PLAN_ID1 --plan PLAN_ID2` |
| Retry or recheck after a fix | `mediaagent jobs resume JOB_ID` |
| Cancel | `mediaagent jobs cancel JOB_ID` |

Use the latest `plan` value for approval. Batch approvals return individual results. Completed and previewed jobs cannot be canceled. For a standalone link plan, use `mediaagent apply PLAN_ID`. Direct execution is blocked while its associated job is a preview.

Preview rollback first. After checking the list, use the returned `digest` in the second command.

```sh
mediaagent call preview_rollback --args '{"plan_id":"PLAN_ID"}'
mediaagent rollback PLAN_ID --digest DIGEST
```

</details>

<details>
<summary>Modes, rules and permissions</summary>

This example disables download polling. Manually selected downloads need approval before linking. Downloads with the specified category and tag use preview only. A separate source called `archive` is scanned every hour.

```toml
[automation]
mode = "plan"
approval = "manual"
execution = "apply"
sync_downloads = false

[[automation.triggers]]
event = "download_completed"
instance = "nas1"
category = "anime"
tags = ["preview"]
execution = "dry_run"

[[automation.schedules]]
source = "archive"
every_seconds = 3600

[permissions]
create_links = true
```

Each option uses an explicit value at job creation first, then the first matching rule and finally the `[automation]` default. Queued jobs keep their original choices. The default `execution` is `dry_run`. Choose `apply` for a live run. Set `approval` to `manual` or `auto`.

| `mode` | Behavior |
|---|---|
| `consult` | Queries only. Creation, resumption and cancellation of organization jobs are disabled |
| `plan` (default) | Defaults to manual approval. Library writes still require approval with `auto` |
| `managed` | Defaults to automatic approval. `auto` plus `apply` permits direct organization |
| `autonomous` | Includes `managed` behavior and can approve authorized download proposals automatically for [AI goals](ai-backends-and-harness.en.md) using `auto` and `apply` |

You can define up to 64 `[[automation.triggers]]`. For downloads, filter by `instance`, `category` and `tags`. All specified tags must match. Use `source` for scans. Omitted conditions do not participate.

| `event` | When it applies |
|---|---|
| `download_completed` | Completion notification, sync or creation from download details. Sync honors the downloader's configured category |
| `download_added` | When a matching rule exists, sync creates a waiting job for a new torrent. The first check records a baseline. Planning waits for completion, with a timeout after 168 hours |
| `file_changed` | Scanning folders in `scan_sources` or a manual scan with enqueue. `scan_min_age` defaults to 60 seconds |
| `scheduled` | Periodic scans under `[[automation.schedules]]`, one per source at intervals of at least 60 seconds |
| `manual` | Jobs submitted through a regular goal, chat or MCP |
| `goal` | Goals dispatched to an AI assistant, for example `mediaagent goal "Organize movies" --harness` |

Permissions under `[permissions]` default to off. The `create_links` permission covers linking and rollback. Use `copy_subtitles` for additional subtitles, `scrape_metadata` for TMM and `refresh_plex` for Plex refreshes. Use `migrate_links` for [link conversion](link-conversion-and-migration.en.md) and `submit_downloads` for [authorized downloads](authorized-downloads.en.md).

In `managed` and `autonomous` modes, a regular or AI goal that explicitly overrides its matching rules and defaults to run automatically needs `auto_execute_tasks`. See the [configuration reference](../reference/configuration.en.md).

</details>

<details>
<summary>TMM metadata files and paths</summary>

If `library.seed_nfo` is unset and TMM is configured, linking also writes the title, year and verified TMDB ID. It creates `movie.nfo` only when the movie folder lacks both `movie.nfo` and a video-specific NFO. It creates `tvshow.nfo` only when missing in the series root. Rollback removes only unchanged NFO files created by this plan.

TMM over HTTP scans all data sources by default. To update only the folders organized in this run, first [verify TMM data source paths](paths-and-mounts.en.md#verify-tmm-paths). MediaAgent resubmits up to twice if metadata is still missing. With just `tmm.executable` configured, the CLI updates data sources and scrapes new entries.

Set `library.language` for naming and TMDB queries. Check `metadata_language` with `mediaagent call setup_status` and choose the corresponding scraping language in TMM.

</details>
