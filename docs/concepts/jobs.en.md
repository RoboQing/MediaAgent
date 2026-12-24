# Job states and steps

[中文](jobs.md) · [User guide](../README.en.md)

Each organization job is stored in the state database (`state/mediaagent.sqlite3`). A job's **state** tells you whether it can proceed. Its **step** tells you how far it has progressed. Each cycle, the background service (`mediaagent serve`, or `mediaagent tick` for a manual run) picks up due jobs, performs their current step and updates the step and state.

## Steps

```mermaid
flowchart LR
    download --> download_wait --> plan
    added_wait --> plan
    plan --> apply --> scrape --> refresh --> verify --> done
```

| Step | What happens | Permission |
|---|---|---|
| `download` | Check the authorized download policy, free space and resource candidate and submit the magnet to qBittorrent | `submit_downloads` |
| `download_wait` | Wait at least 30 seconds before another cycle checks an incomplete torrent. Once complete, send its file list to `plan` | `submit_downloads` |
| `added_wait` | For a `download_added` rule, wait for the new torrent to finish before `plan` | — |
| `plan` | Identify files, verify matches, generate the plan and remove entries conflicting with existing library content | — |
| `apply` | Link, copy or move files. Each move requires individual review | Matching `create_links`, `copy_files` or `move_files` |
| `scrape` | Write built-in TMDB metadata or request a TMM scrape and check the NFO against the verified identity | `scrape_metadata` |
| `refresh` | Refresh the matching Plex, Jellyfin or Emby library | `refresh_plex` |
| `verify` | Check indexed entries by path and TMDB ID on the media server | — |
| `done` | Finish | — |

A job skips scraping if you select **No scraping** or choose TMM without connecting it. Built-in TMDB can write metadata independently. Without a media server the job skips refresh and indexing checks. Job details and `body.step_notes` in `jobs status` record the reasons. Other steps run as usual.

Completed download notifications, scans and manual organization start at `plan`. Newly added torrents start at `added_wait` and authorized downloads at `download`.

When you create the first web administrator with no existing jobs or automation settings, sync waits for confirmation. Downloader polling creates no jobs during this period. Finish setup or enable automatic processing of completed downloads with `mediaagent config set automation.sync_downloads true`. [Automation and approval](../guides/automation-and-approval.en.md)

## States

| State | Meaning |
|---|---|
| `READY` | Ready for the next worker cycle |
| `RUNNING` | Executing the current step. After an interruption, the next cycle retries that step |
| `WAITING_EVENT` | Waiting on an external condition such as a download or idle TMM, or a delayed automatic retry. See `error` for the reason |
| `NEEDS_INPUT` | Waiting for you to resolve uncertain matches, library conflicts or unsuccessful scraping after retries |
| `NEEDS_APPROVAL` | Plan ready and awaiting approval |
| `DRY_RUN` | Preview finished, plan checked and no files written. Final state |
| `COMPLETED` | All steps finished or every file in the collection was skipped. Final state |
| `FAILED` | Retries exhausted or automatic recovery unavailable. Retry the current step with `jobs resume` |
| `CANCELLED` | Job canceled. Final state |

```mermaid
stateDiagram-v2
    [*] --> READY: Create job
    READY --> RUNNING: Worker picks up job
    WAITING_EVENT --> RUNNING: Retry due
    RUNNING --> READY: Next step ready
    RUNNING --> WAITING_EVENT: External condition or transient error
    RUNNING --> NEEDS_INPUT: Unresolved match, conflict or missing metadata
    RUNNING --> NEEDS_APPROVAL: Plan needs approval
    RUNNING --> DRY_RUN: auto + dry_run
    RUNNING --> COMPLETED: Verified or all skipped
    RUNNING --> FAILED: Retries exhausted or unrecoverable
    NEEDS_INPUT --> NEEDS_APPROVAL: jobs resume --mappings
    NEEDS_INPUT --> READY: jobs resume
    NEEDS_APPROVAL --> READY: Approve live job and create links before scrape
    NEEDS_APPROVAL --> DRY_RUN: Approve preview job
    NEEDS_APPROVAL --> NEEDS_INPUT: Conflict on approval
    FAILED --> READY: jobs resume
    WAITING_EVENT --> READY: jobs resume
    READY --> CANCELLED: jobs cancel
    WAITING_EVENT --> CANCELLED: jobs cancel
    NEEDS_INPUT --> CANCELLED: jobs cancel
    NEEDS_APPROVAL --> CANCELLED: jobs cancel
    FAILED --> CANCELLED: jobs cancel
    DRY_RUN --> [*]
    COMPLETED --> [*]
    CANCELLED --> [*]
```

After planning, unverified videos stay in the source folder. Where partial organization is allowed, `notes.needs_review` lists unresolved files and verified files can proceed. Automatic duplicate detection skips the video together with its subtitles. Conflicts on manually selected destinations stop the job for review.

| Result | Next state |
|---|---|
| All files skipped | `COMPLETED`. You can reopen a skipped video |
| Missing identification, review disagreement or unresolved conflict | `NEEDS_INPUT` for correction |
| Preview finished | `DRY_RUN`. The job ends and releases the sources |
| Manual review or manually saved corrections | `NEEDS_APPROVAL`, waiting for confirmation |
| Automatic with permission to run and all checks passed | `READY` for `apply` in the next cycle |

Edit multiple videos and subtitles together during review. Submission rechecks the job, sources, permissions and destinations. The web action **Confirm and organize** corresponds to [batch preview and submission in the CLI](../guides/automation-and-approval.en.md#cli-and-advanced-settings).

Automatic `apply` creates links and can write missing seed NFO files. An operation that needs to overwrite, replace or delete something returns to `NEEDS_APPROVAL`. A conflict returns to `NEEDS_INPUT` at the `plan` step.

Settings changes can invalidate a pending plan and block approval. Regenerate it using the current settings in job details or run `mediaagent jobs replan JOB_ID`, then check the new plan. For partially applied plans, active rollbacks and plans owned by another job, deal with the original job first.

Approving a preview records only `DRY_RUN`. The command `mediaagent apply PLAN_ID` refuses to create links if any associated job has an effective execution mode of `dry_run`. To run it for real, submit a job with `apply` and review the new plan.

## Automatic retries

These intervals are minimum waits. The worker picks up a due job according to the polling interval, time taken by the current cycle and queue length.

| Error | Handling |
|---|---|
| Retryable errors during `verify`, including `plex_pending` | Up to eight attempts, then `NEEDS_INPUT`. Verify again or run `mediaagent jobs resume JOB_ID` |
| `remote_unavailable`, `remote_error`, `backend_waiting`, `download_changed`, `scrape_failed`, `configuration_changed`, `busy`, `io_error` | `WAITING_EVENT` with a delay starting at two seconds and doubling each time. Up to eight attempts (seven retries, longest delay about two minutes), then failure |
| `storage_unavailable` | Same backoff, up to about four minutes between attempts. Continues indefinitely until storage returns |
| `remote_quota` | Wait at least 30 minutes. No attempt limit and no effect on the retry count |
| `decision_budget`, `invalid_decision` in `plan` | Retry once, then `NEEDS_INPUT` |
| `invalid_mapping` in `plan` | `NEEDS_INPUT` |
| `duplicate_media`, `target_conflict` in `apply` | Return to `plan` and `NEEDS_INPUT` |
| `hardlink_cross_mount` | Wait for manual intervention. Repair the mounts, resume or undo a partial plan depending on the job step. [Hard link failures](../guides/troubleshooting.en.md#hard-link-failures) |
| `permission_denied` in `apply` | `NEEDS_APPROVAL` for manual approval |
| `scrape_failed` after retries, `scrape_unresolved` in `scrape` | `NEEDS_INPUT`. After a fix, `jobs resume` resubmits to TMM |
| Other errors | `FAILED` |

## Job commands

| Command | Purpose |
|---|---|
| `mediaagent jobs list` | List jobs with `--limit` and `--offset` for pagination |
| `mediaagent jobs pending` | List jobs in `NEEDS_APPROVAL` and `NEEDS_INPUT` |
| `mediaagent jobs status JOB_ID` | Check job details, identification history and warnings |
| `mediaagent jobs show JOB_ID` | Inspect unresolved files, row versions and whether a plan is stale |
| `mediaagent jobs resume JOB_ID --approve --plan PLAN_ID` | Approve a pending job |
| `mediaagent jobs resume JOB_ID --plan REVIEW_VERSION --mappings FILE --preview-review` | Preview a batch of corrections and get the preview token |
| `mediaagent jobs resume JOB_ID --plan REVIEW_VERSION --mappings FILE --review-token TOKEN` | Save reviewed corrections. Add `--approve` to organize at the same time |
| `mediaagent jobs resume JOB_ID` | Retry the current step for `NEEDS_INPUT`, `WAITING_EVENT` or `FAILED` |
| `mediaagent jobs approve JOB_ID...` | Batch approve ordinary pending jobs. Use the individual `jobs resume` command above for moves. A `NEEDS_INPUT` item returns `invalid_state` |
| `mediaagent jobs cancel JOB_ID` | Cancel a job. Completed and previewed jobs cannot be canceled |

The `consult` mode blocks job creation, cancellation and resumption.
