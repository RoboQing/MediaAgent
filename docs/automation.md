# Task and review settings

Set task policy by choosing approval independently from execution. Task overrides take priority over the first matching trigger rule and then over the global default.

```toml
[automation]
mode = "plan"
approval = "manual"
execution = "dry_run"
sync_downloads = false

[[automation.triggers]]
event = "download_completed"
instance = "nas1"
category = "anime"
tags = ["preview"]
approval = "auto"
execution = "dry_run"

[[destinations]]
name = "Anime series"
source = "nas1"
type = "tv"
path = "anime/Series"
```

The completion rule runs for qBittorrent finish notifications and manual sync. A rule for `download_added` creates a waiting job for new discoveries and starts planning when the same addition finishes. The first poll establishes a baseline. Set `sync_downloads = true` for polling. Set `scan_sources` to enable file discovery and use `event = "file_changed"` for its rules. Destination paths are relative to the library root and first match wins.

`mediaagent goal "Organize this release" --files files.json --approval auto --execution dry_run` saves a validated plan without linking or scraping. `mediaagent jobs approve ID1 ID2` approves queued jobs one at a time. Approving a dry-run records approval without applying the plan. Explicitly applying a previously reviewed plan still requires permissions and revalidation.

## Approval and automatic scraping

For an initial live trial, use `approval = "manual"`, `execution = "apply"` and `sync_downloads = false` in `[automation]`. Enable `create_links`, `scrape_metadata` and `refresh_plex` under `[permissions]` for an end-to-end trial. Use `mediaagent notify INSTANCE HASH` to select a completed release. Approval applies the links. The running worker then submits a scoped TMM update and scrape, verifies the NFOs, refreshes Plex and checks the indexed paths. Dry-run jobs do not call TMM or Plex.

The TMM HTTP integration sends one request per media type. The request updates the planned show or movie directories by path and scrapes the entries it discovered. Path-scoped updates need TMM 5.2.13 or later. Before the request, the executor writes a seed NFO with the verified TMDB id into each new work directory, so TMM scrapes by id instead of searching the folder title. Existing NFOs are never replaced. If metadata is still missing, MediaAgent resubmits up to two more times. Each retry re-reads NFOs and scrapes the folders by path. After that, the job stays at the scrape step as `NEEDS_INPUT`. Set `library.language` so that names, TMDB lookups and the expected TMM scraper language agree. A scraped title in another language is recorded as a `metadata_language` warning. If TMM sees the library at a different location from MediaAgent, set `tmm.visible_root` to the absolute path TMM uses, such as its UNC share root. Use HTTP for path-scoped scans. The executable fallback uses TMM's CLI scan and new-item scrape for the configured sources.

Plans are checked again under the execution lock before writing. An existing link to the same source at the planned path is idempotent. A different path for the same source, an overlapping episode in the plan, or an existing video matched by TMDB metadata or recognized library naming stops the job for review. A matched show with an unidentifiable local episode also needs review before adding more files. Separate encodes of the same movie or episode are treated as conflicts. The check uses the library filesystem and local sidecars, so matching legacy files depends on those files having a recognizable title, numbering or metadata.

Filename rules only propose identities. `recognition.verify = "auto"` (the default) sends a rule guess to the planning backend, together with its risk, in these cases:

- the parsed episode does not exist on TMDB
- the episode is in season 0
- TMDB lists renumbering episode groups for the show

If no backend is configured, these guesses go to the operator instead. When any file in a collection needs the backend, the backend decides the whole collection. Use `"always"` to confirm every rule match and `"never"` to trust rules. New episodes join the show's existing library folder when one folder is unambiguously identified.

Set `intelligence.reviewer` to a backend distinct from the planner and its fallbacks to enable independent review of AI-proposed mappings. Conflicting decisions stop the collection as a whole and surface the review question. Model API backends accept `url_env`, `key_env` and `model_env`. Downloader, TMM and Plex endpoints accept `url_env`.

Keep the NAS source and the library read-only for initial evaluation. Separate bind mounts may prevent hardlink creation even on the same NAS volume. A later hardlink deployment needs the source and target in the same writable mount namespace, with application mutations still confined to the library directory.
