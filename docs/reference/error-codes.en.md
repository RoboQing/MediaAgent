# Error codes

[中文](error-codes.md) · [User guide](../README.en.md)

Application and data errors exit with status 1. The CLI writes `{"error":{"code":"CODE","message":"Explanation"}}` to stderr. MCP tools return the same object. For a failed or waiting job, check `error` and the [automatic retry rules](../concepts/jobs.en.md#automatic-retries).

Argument errors print usage and a reason on stderr and exit with status 2. With `--json` they return `invalid_arguments` and usage. The deprecated `attach-subtitle` prints a warning before staging. Read the last line of stderr for JSON errors. A successful `private-input` exits with status 0 and leaves stdout empty.

Scripts should branch on `code`. The wording and language of `message` may change.

## Arguments and data

| Code | Meaning and action |
|---|---|
| `invalid_arguments` | A required argument is missing, has the wrong type or is out of range. Check the source ID, pagination or terminal requirements for `private-input`. Merge duplicate downloader prefixes before saving. |
| `invalid_data` | MediaAgent could not parse the JSON input or external data. |
| `invalid_path` | A path has the wrong absolute or relative form or contains `..`. |
| `invalid_mapping` | A manual or model mapping is missing, malformed or failed TMDB verification. Check the file list and correct affected rows. |
| `invalid_state` | The action is unavailable at this step. Check for a finished job, a mapping edit outside review, or a running apply or rollback. An in-use credential reference returns HTTP 409 in the web app. Rotate the credential to get a new reference. For blocked sync during setup, finish setup or enable completed download processing. |
| `not_found` | A job, plan, proposal, capability, source folder or torrent is missing. Add the service before detecting paths. For a test scrape, pass the organized video's library-relative path to `--item`. |

## Configuration and access

| Code | Meaning and action |
|---|---|
| `configuration` | Check the reported setting. Common causes include missing credentials, a missing backend, overlapping folders, a non-loopback listener without TLS, an unknown model preset or a missing Plex section. |
| `configuration_changed` | The settings, service or endpoint changed. Reload, compare history, repeat detection and recreate outdated proposals. |
| `confirmation_required` | Re-enter the administrator password in the same web session, review the action and submit again. |
| `plan_impact` | Saving the changes would invalidate pending plans. Check how many plans would be affected before continuing. [Review the impact](cli.en.md#confirm-changes-affecting-pending-plans) |
| `plan_changed` | The plan, execution mode or source changed. Reopen the job. For `source_changed`, check the replacement and use the new `source_revision`. Wait for any job holding the files to finish or roll back. |
| `policy_changed` | Permissions, storage or automation changed after planning. Regenerate the plan with current settings in the job details or run `mediaagent jobs replan JOB_ID`. Check the new destinations. See [download submission](../guides/authorized-downloads.en.md#submit-a-download) for retries by instance and torrent hash. |
| `storage_changed` | Restore the plan's original storage configuration before rollback. |
| `permission_denied` | Check permissions, `consult` mode and approval requirements. A preview plan or associated preview job cannot create links. Request an `apply` job and review it first. |
| `invalid_password` | The current password supplied for a change was incorrect (HTTP 403). The session remains valid. |
| `authentication` | External login failed. In the web app, HTTP 401 also covers a missing login, incorrect credentials or an invalid setup code. |
| `rate_limited` | Too many login or setup attempts from one address (HTTP 429). Wait before retrying. |
| `missing_dependency` | Install the required optional dependency, such as 7-Zip, ffprobe or MCP support. |
| `database_version` | Keep the original state directory with the version that can read it. Give this version a new, empty state directory. |

HTTP errors also include `host`, `origin` and `csrf` for failed request checks (403), `body_too_large` for a non-upload body over 1 MiB (413), `method_not_allowed` (405) and `internal_error` (500).

## Storage and files

| Code | Meaning and action |
|---|---|
| `storage_unavailable` | Check mounts, markers, free space and whether the file size has stabilized. |
| `file_unavailable` | A downloaded file is missing or unreadable. |
| `size_changed` | The local size differs from the downloader's file list. |
| `unsafe_path` | A path crosses a symbolic link or other reparse point, or leaves authorized storage. |
| `hardlink_cross_mount` | Mount IDs differ or the system returned `EXDEV`. Mount the common parent once with write access. Both folders need the same filesystem and Btrfs subvolume, if applicable. Alternatively use symbolic links. [Hard link troubleshooting](../guides/troubleshooting.en.md#hard-link-failures) |
| `io_error` | Check mounts and permissions before retrying. For cross-mount hard links see `hardlink_cross_mount`. |
| `source_changed` | A video or subtitle input changed after inspection. Review the replacement before mapping or skipping it. |
| `rollback_changed` | The rollback list changed or the CLI requested only a preview. Review a fresh preview and use its digest. |
| `target_changed` | A link, rollback target or file seen by another service changed. Preserve existing files and check identity and mounts. |
| `target_conflict` | Different sources share a destination or another file occupies it. |
| `duplicate_media` | This movie or episode already exists in the library. |
| `temporary_conflict` | An unrecognized recovery file from an interrupted operation needs inspection. |
| `verification_failed` | Check the original and the created link. For TMM connection tests, check for a timeout or unavailable service. |
| `invalid_media` | The video is unsupported or the collection contains no videos. |
| `upload_too_large` | The single-file or total staging limit was exceeded (HTTP 413). The legacy `attach-subtitle` uses `invalid_subtitle` for oversized files. |
| `empty_collection` | No media files were found. If an old plan lacks reviewable sources, submit a new job with selected videos. |

## Media inspection and subtitles

| Code | Meaning and action |
|---|---|
| `probe_failed` | The media container metadata could not be read. |
| `probe_timeout` | Media inspection timed out. |
| `invalid_subtitle` | A subtitle is unsupported, mislabeled or too large. |
| `invalid_archive` | An archive is damaged, contains too many members or duplicate names, or took too long to process. |

## External services

| Code | Meaning and action |
|---|---|
| `remote_unavailable` | Check connectivity from the container. Retry Plex section detection after a timeout. |
| `remote_error` | The service returned an error, invalid JSON or an oversized response. Check the Plex address and sections, or the model key and access to the reported host. Resource responses must be objects and `search_resources` requires an `items` list of objects. |
| `remote_quota` | HTTP 402 indicates an insufficient balance or quota. |
| `backend_unavailable` | The backend was unavailable, usually while processing a harness goal. |
| `backend_waiting` | The model requested another review round. The job continues automatically. |
| `invalid_decision` | The model or harness returned an invalid result. |
| `decision_budget` | The collection exceeded the model's context window, tool, turn or time budget. |
| `busy` | Another operation is in progress. Wait and retry. |

### Model connection tests

`mediaagent models test` returns `ok` in `code` for a successful test tool call. Each result below exits with status 1.

<!-- Model test results generated by scripts/gen_reference.py -->

| Code | Meaning and action |
|---|---|
| `auth_failed` | Check that the local credential reference is readable and that the key can access this endpoint. |
| `model_not_found` | The model is missing or the API returned HTTP 404. Verify the base URL, route and complete model ID. |
| `no_tool_call` | The model replied with text. Retry once, then choose a model that calls tools. |
| `no_tool_support` | The endpoint rejected tool parameters. Check the protocol and choose a compatible model or endpoint. |
| `unreachable` | The request failed or returned HTTP 5xx. Check networking, the address, timeout and service availability. |
| `invalid_response` | Unexpected response, tool call or unclassified HTTP error. Check the protocol, status, proxy and service log. |

<!-- End model test results -->

## Downloads

| Code | Meaning and action |
|---|---|
| `file_unavailable` | Check the shared download mount and read permissions for the container user. |
| `qbittorrent_file_missing` | qBittorrent reported a file missing from its mapped local folder. Check mappings and mounts. Job details include the reportable downloader path. |
| `size_changed` | Confirm completion and recheck the path mapping and size. |
| `unmapped_download` | No source mapping covers the reported path. Check the instance's PathSpace view or repeat detection. |
| `download_changed` | A torrent is incomplete, its files or location changed, or an authorized candidate changed before submission. |
| `download_denied` | The resource lacks authorization, exceeds policy limits, has an invalid magnet, or conflicts with an existing torrent's category or location. |
| `download_failed` | qBittorrent rejected the request. |
| `download_timeout` | The download did not finish within the time limit. |
| `invalid_download_data` | The downloader returned malformed data. Inspect per-instance `errors` from `sync`. `list_downloads` rejects non-list responses. For mapping detection, check the address and access to torrent and file lists. |

## Scraping and indexing

| Code | Meaning and action |
|---|---|
| `tmm_busy` | TMM was still busy after retries during setup, testing or proposal approval. Wait for the current scrape to finish and try again. |
| `tmm_pending` | TMM or the requested folder is busy. The job continues automatically. |
| `scrape_failed` | TMM was unavailable or did not write a matching NFO. If job details mention `tmm_path`, compare the submitted folder with TMM data sources and correct `tmm.visible_root` or PathSpace. |
| `scrape_unresolved` | Repeated submissions produced no matching metadata. Run `mediaagent services test-scrape`, check affected identities and NFOs, then use `mediaagent jobs resume JOB_ID`. |
| `plex_pending` | Plex has yet to index all paths. The job retries automatically. |

## Reserved codes

| Code | Meaning |
|---|---|
| `pal_probe_failed`, `pal_revision` | Reserved for internal compatibility checks. Public builds do not emit these. |
