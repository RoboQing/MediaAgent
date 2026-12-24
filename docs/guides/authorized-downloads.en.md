# Authorized downloads

[中文](authorized-downloads.md) · [User guide](../README.en.md)

MediaAgent can fetch an authorized resource from a service you trust, send it to a specified qBittorrent instance and organize it when the download finishes. This feature is off by default.

## Resource service API

The bundled **MediaAgent Catalog** uses the two endpoints below. For different paths or fields, [switch catalog plugins](plugins.en.md). Test the connection after switching, search again and create fresh proposals for any downloads awaiting approval.

| Endpoint | Response |
|---|---|
| `GET /search?q=...&limit=...` | `{"items": [...]}` with optional `id`, `title`, `size` and `quality` per item |
| `GET /items/{id}` | An object containing `id`, `authorized`, `size`, `quality` and `magnet` |

The details service is responsible for confirming genuine authorization and providing an accurate size in bytes. MediaAgent accepts a candidate only if all these checks pass.

- `authorized` is `true` and the returned `id` matches the request.
- `size` is a positive integer within `max_bytes` and `quality` is allowed.
- `magnet` contains exactly one hexadecimal BitTorrent v1 info hash (`xt=urn:btih:` followed by 40 hexadecimal digits). The only parameters allowed are `xt` and `dn`. Configure trackers on the trusted qBittorrent instance.

## Configuration

```toml
[resource_source]
url = "https://resources.example.invalid"
token_env = "RESOURCE_SOURCE_TOKEN"   # Optional Bearer token

[download_policy]
instance = "nas1"                 # qBittorrent instance
save_path = "/downloads"          # qBittorrent save path, must map to a source folder
max_bytes = 50000000000
reserve_bytes = 10000000000       # Minimum free space left after submission
qualities = ["1080p", "2160p"]
timeout_hours = 168               # Maximum time to wait for completion

[permissions]
submit_downloads = true
```

Configure the resource service, downloader and download policy under **Settings → Downloaders**. Under **Automation → Advanced → Allowed actions**, find the actions requiring confirmation, enable adding new downloads and confirm the administrator password on save. The CLI equivalent is `mediaagent config set permissions.submit_downloads true`.

## Organize an existing download

**Downloads** lists torrents already in the downloader. Filter by instance, state and download source or search by keyword or part of a save path. Select a completed torrent and check its files, path mapping and size. Create a job under the current policy or open the existing job. From the CLI, use these commands in order.

```sh
mediaagent call list_downloads --args '{"instance":"nas1","state":"completed"}'
mediaagent download-files nas1 HASH
mediaagent notify nas1 HASH
```

To narrow a CLI result, run `mediaagent call list_downloads --args '{"instance":"nas1","source":"downloads","save_path":"Movies"}'`. The source name is exact. The path can be part of a folder name. These filters apply to the requested downloader page. For the next 100 entries, add `"offset":100` even if this page was empty.

## Submit a download

To add a new resource from the web app, ask a configured harness in chat to propose the authorized download and review the goal proposal under **Organize**. The download browser shows existing torrents. To submit directly by resource ID from the CLI, use these commands.

```sh
mediaagent call search_resources --args '{"query":"search term"}'
mediaagent call submit_downloads --args '{"resource_id":"example"}'
```

MCP clients can also use `search_resources`. Use `submit_downloads` from the local CLI or an authenticated web session.

Submission checks the `submit_downloads` permission, retrieves resource details and verifies the candidate. The job records the resource ID, instance, info hash, size, policy version and the approval and execution modes for later organization. **A direct submission can start a real download even when organization uses `dry_run`.**

Every time the worker handles a download or wait step it rechecks permissions and the policy version, looks up the torrent by hash and confirms that the policy's save path maps to a local folder on an online source. A changed policy triggers `policy_changed`. Repeating the same instance and torrent hash reuses the original job and authorization. If the job was cancelled, MediaAgent shows its ID. Check that record and the downloader. MediaAgent will not submit the torrent again. If you still intend to carry out the original request, restore the effective policy used to create it and retry the failed job with `mediaagent jobs resume JOB_ID`.

- **New torrent.** If the hash is absent during `download`, the worker fetches details again and rechecks authorization, resource ID, size limit, allowed quality and magnet format. The info hash and size must match their values at queue time or the job fails with `download_changed`. Free local space must cover the resource plus `reserve_bytes`. Once these checks pass, the worker sends the latest magnet to qBittorrent using the policy's save path and the instance's configured category.
- **Existing torrent.** The worker skips the resource lookup, candidate size comparison and free space check. It avoids adding the torrent again. It checks the category when configured on the instance, plus the source ID and location mapped from the actual save path. A mismatch triggers `download_denied`. It checks completion and the file list before moving on to `plan`.
- **Still waiting.** The next check is scheduled at least 30 seconds later. Timing depends on polling, the current cycle and the queue. In `download_wait`, a missing torrent stays in the waiting state without resubmission. An unfinished torrent fails with `download_timeout` after `timeout_hours`. No model calls run during the wait.

## Propose a download through a harness

In a goal session, an AI harness can propose a resource ID with `goal_propose_download`. MediaAgent checks the candidate against the download policy and rechecks the resource and permissions at approval. If you switch catalogs or change download policy, search again and create a new proposal. Review it in the web app or approve with `mediaagent goals approve GOAL_ID PROPOSAL_ID`. Automatic approval requires `autonomous` mode, an `auto` plus `apply` goal and valid permissions. Approving a preview goal never submits the download.
