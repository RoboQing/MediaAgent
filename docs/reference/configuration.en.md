# Configuration reference

[中文](configuration.md) · [User guide](../README.en.md)

MediaAgent, the web app and the CLI share one configuration file. The lookup order is `--config`, the `MEDIAAGENT_CONFIG` environment variable and finally `config.toml` in the current directory. Compose mounts the host's `./config` at `/config/settings`. The image reads `/config/settings/config.toml`. At this default location, relative storage paths still resolve from `/config` for existing deployments. With a custom configuration path they resolve from the file's directory.

Use `mediaagent config show [KEY] --json` for effective values, permissions, locks and file status. Credential entries show only source status and update time. Save regular settings with `config set` or `config unset`. The settings service validates changes and atomically replaces the file under the same lock, preserving comments and formatting. Settings proposals go through validation and approval before writing to this file.

Each call checks modification time, size and inode. After a change, the service rereads the file and computes a content digest. A running service retains the last valid settings after an invalid manual edit. Find the location with `config check` and repair the file to resume saving.

The web access addresses (`web.allowed_hosts`), HTTPS reverse proxy switch (`web.https_reverse_proxy`), model backends and routes can change while running. Edit other `web` settings and the `state`, `mcp`, `goal_mcp`, `goals` and `pathspace` deployment sections manually and restart. The local `tmm.executable` also requires a manual edit. Administrators can save library and source folders, mount markers and service URLs directly. Web changes require recent password confirmation. The service checks directories, markers or connections under the lock before writing. Only local operators can change public environment variable names. Chat, MCP and goal runners request changes through proposals.

Add services under **Settings → Downloaders** or **Settings → Plex and metadata** or from the CLI, for example `mediaagent services add qbittorrent nas1 --url https://nas.example --settings '{"category":"tv"}'`. Enter credentials at the hidden prompt. Single-instance services use the name `default`. Plex matches sections by library folder. Choose sections manually for unmatched libraries.

On the first save, older `plex.sections.movie` and `plex.sections.tv` settings move into the corresponding default libraries of the original configuration. An existing `plex_section` on a library takes precedence. Older `web.locked` section locks protect `library.libraries` while leaving other settings editable. Failed verification preserves the original configuration. You can undo additions and removals from change history. Undoing web removal of a service with an indirect URL checks the address resolved from the original environment variable.

The `config history` command lists saves, proposals, migrations and manual edits with the newest first. Use `config revert ID` for directly editable keys whose current values still match the recorded result. Older approval and rollback history may show only the time and interface. Undo a proposed credential change with `rollback_setup`. MediaAgent tests the restored service connection first and retains current settings if the test fails.

Older Compose deployments still using `/config/config.toml` keep database overrides and read-only settings. After switching to a writable directory, MediaAgent backs up the original file in the state directory. It compares values before and after migration, activating the new file only if they match.

If another container has already migrated, a container with an old mount on the same state volume reports a configuration error and blocks mutations. Update its mount and restart. The state directory retains backups from the latest failed attempt and the successful migration. The migration record stores the successful backup's path and SHA-256 for older proposal rollbacks.

Before replacing the file, the app rechecks its fingerprint and preserves its owner, group and permissions. A symbolic link to a configuration file is read-only. External editors do not share the app's lock. A manual save between the last check and atomic replacement can be lost.

An approved write interrupted after TOML replacement but before SQLite commit can finish committing from the published file during recovery, even if session confirmation has since been revoked. The `config-backups/` folder in the state directory keeps the last 20 pre-replacement copies with mode 0600. Use timestamps in filenames to find an older copy, compare it with the current file and restore manually if needed. An edit saved after the final read may exist only in editor history.

See `config.example.toml` in the repository for an example.

## Save permissions and credential rotation

| Tier | How to change the setting |
|---|---|
| `read_only` | Edit the file manually. Restart for deployment settings |
| `direct` | Save after validation in the web app or CLI |
| `confirm` | Confirm the administrator password in the web app. The CLI displays a sensitive settings notice with `config set` |
| `propose_only` | Submit a proposal for administrator approval |

The `confirm` tier includes `permissions.migrate_links`, `permissions.move_files`, `permissions.organize_in_place`, `permissions.submit_downloads`, `permissions.auto_execute_tasks`, `anidb.enabled` and editable credential references. Entering credentials, changing these keys, approving related proposals or undoing changes in the web app requires administrator password verification in the current session within the past five minutes. Signing out, session expiry and password changes or resets invalidate verification.

Chat and MCP can propose sensitive changes. Use verified credential rotation or the relevant credential or proposal history to restore references in the web app. The general settings API blocks direct edits to credential references. A remote lock on any credential source for an instance locks all credential fields and sources for that instance. A local CLI proposal checks only the locked keys it modifies directly.

Existing qBittorrent, HTTP TMM, Plex, TMDB and resource service connections support verified credential rotation. For example, `mediaagent credentials set qbittorrent nas1 --field password` changes the password while keeping the username source. Use `default` for single-instance services.

The service stages each new value in a dedicated file with mode 0600. After successful validation it updates the references together and removes replaced `*_env` settings. Failed validation removes the new candidate files. Old files remain available to `config revert ID` while the relevant settings still match the recorded changes. Private proposal input and the advanced `private-input` command remain available. A credential reference must be a single regular filename in the private directory. Symbolic links are invalid.

After interruption, recovery checks the journal only on the original private volume and retains candidates and temporary copies. In `settings_show` and `setup_status`, `abandoned_references` lists abandoned reference names and `unresolved_references` lists those waiting for the original volume. Private input succeeds once SQLite commits. If the old copy cannot be deleted immediately, `pending_backup_cleanup` lists the references to retry on the next successful private write.

Proposals record fingerprints of service settings and the effective endpoint. Approval, rollback and private input check for changes, including changes to addresses from `url_env`. Recreate proposals marked `NEEDS_RECREATION`. Earlier proposals without fingerprints retain their previous checks. Restoring credential references needs original ownership records. For older entries lacking them, a local operator can set references explicitly in the CLI.

## Known limitations

Manual edits can require replanning queued jobs, even if you only wrote an implicit default into the file. For `policy_changed`, regenerate the plan using current settings in job details and check the destinations.

## Credential and address syntax

Use references for all credentials.

- `NAME_env = "VARIABLE"` reads an environment variable, usually from `.env`.
- `NAME_file = "REFERENCE"` reads the named file in the credential directory. The `MEDIAAGENT_SECRET_DIR` variable defaults to `/run/secrets`. Compose sets it to `/run/mediaagent-secrets`, the host's `private/` directory. Use only letters, digits, `_` and `-` in reference names.

If both are present, `_file` takes precedence. With a service URL supplied by `url_env`, settings show the variable source and block writes to the overridden `url`. To reuse an existing credential at a new effective endpoint, pass `--confirm-redirect ENDPOINT` in the CLI. In the web app, explicitly allow sending credentials to the new endpoint and verify the administrator password.

## `[sources]`

| Key | Type | Meaning |
|---|---|---|
| Any source ID | Path | A source folder. Use the ID in file references such as `{"root":"ID","path":"relative/path"}`. The IDs `library` and `uploads` are reserved |

Keep the source, library and state directories separate. None may contain another.

## `[ui]`

| Key | Default | Meaning |
|---|---|---|
| `language` | `"auto"` | Shared interface language for the web app and CLI. Choose `auto`, `zh` (Chinese) or `en` (English) |

Automatic selection is the default. The web app picks a supported language according to the browser's `Accept-Language` preferences. The CLI uses the first nonempty value of `LC_ALL`, `LC_MESSAGES` and `LANG`, for example `en_US.UTF-8`. In Docker these come from the container. When there is no supported match, the interface uses Chinese.

To choose a fixed language, save **Settings → System → Interface language** or run `mediaagent config set ui.language en`. Check the current choice with `mediaagent config show ui.language` or restore automatic selection with `mediaagent config unset ui.language`. Changing only this setting preserves `library.language`, `tmdb.language`, filenames, saved chats and pending plans. Scripts should read fields and error codes from `--json`. Explanatory messages can change language.

## `[library]`

| Key | Default | Meaning |
|---|---|---|
| `path` | — | Library folder |
| `link_mode` | `"symlink"` | Choose `symlink`, `hardlink`, an independent `copy` or a manually approved `move` |
| `metadata` | `"tmm"` | `builtin` writes TMDB metadata, `tmm` uses a configured tinyMediaManager instance, `off` skips metadata |
| `language` | `[tmdb] language`, otherwise `en-US` | Metadata language for the library, for example `zh-CN`. Controls TMDB queries, destination names and checks against TMM's scraping language |
| `seed_nfo` | `true` for a nonempty `[tmm]`, otherwise `false` | Create missing `movie.nfo` or `tvshow.nfo` files during linking, with title, year and verified TMDB ID. Existing NFO files are preserved |

## `[recognition]`

| Key | Default | Meaning |
|---|---|---|
| `verify` | `"auto"` | When a model reviews filename rule matches. Choose `auto`, `always` or `never`. See [Identification and verification](../concepts/recognition.en.md) |

## `[anidb]`

Enable AniDB for help identifying ambiguous anime releases. A `probe_source_media` call with `include_anidb` enabled accepts a single authorized source video. The lookup reads the video locally and sends its size and hash to AniDB. Use release and episode titles in the result to check the TMDB season and episode. This requires an AniDB account and a personal UDP API key.

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Allow on-demand AniDB queries. Enabling requires confirmation |
| `local_port` | `19001` | Local UDP port for the client, from 1025 to 65535 |
| `username_env` / `username_file` | — | AniDB username reference |
| `password_env` / `password_file` | — | AniDB password reference |
| `api_key_env` / `api_key_file` | — | Personal UDP API key reference |

## `[state]`

| Key | Default | Meaning |
|---|---|---|
| `path` | `"state"` | State directory containing `mediaagent.sqlite3`, locks and staged attachments |

## `[web]`

| Key | Default | Purpose |
|---|---|---|
| `bind`, `port` | `"127.0.0.1"`, `8080` | Web listener address and port |
| `allow_insecure_http` | `false` | Explicitly allow HTTP outside loopback. The sample enables HTTP in the container and publishes port 8080 on all NAS interfaces |
| `allowed_hosts` | Empty list | Additional exact hostnames or IP addresses, optionally with ports. By default, Host and write-request Origin checks accept LAN IPs, single-label hostnames and `.local` names. Register the address used by the browser when using a proxy |
| `https_reverse_proxy` | `false` | Use an HTTPS reverse proxy. Registered addresses use HTTPS origins and all session cookies get the Secure flag |
| `locked` | `[]` | TOML key paths such as `["permissions.migrate_links"]`. The web app and proposals cannot change these keys. Local CLI operators get a notice when editing directly writable locked keys |
| `tls_certificate`, `tls_key` | None | For direct HTTPS, set both certificate and private key paths readable by the container |

See [Open the web app](../getting-started/webui.en.md) for startup, first login and remote access.

## `[uploads]`

These optional settings are positive integers. Staged files live in `<state>/subtitle-uploads`. Existing subtitle references remain valid.

| Key | Default | Meaning |
|---|---|---|
| `max_file_bytes` | 67108864 (64 MiB) | Maximum size of one attachment in bytes |
| `max_total_bytes` | 1073741824 (1 GiB) | Total staging limit in bytes |
| `retention_days` | 30 | Retention in days since the file's modification time |

Earlier uploads count towards the total. The worker starts cleaning expired attachments on its first cycle, including in `consult` mode. It retains attachments referenced by resumable jobs, pending subtitle plans, active goals and recently active chats. Some older chats recorded only tool names. While these chats are active, cleanup waits because the attachments they inspected may be unknown.

## `[mount_markers]`

The storage form can repair several sources, the library and mount markers together. MediaAgent verifies and saves the entire candidate configuration in one transaction. When `pathspace.roots.ROOT.marker` is present, deployment settings provide that marker.

| Key | Meaning |
|---|---|
| Source ID or `library` | Marker filename under the root. A missing file indicates offline storage |

## `[plugins]`

Use **Settings → System → Plugins** to preview and install a manifest. Enable it separately. Updating an active plugin disables it and retains the previous contents in settings history.

| Key | Default | Purpose |
| --- | --- | --- |
| `installed` | `[]` | Complete custom manifests, up to 24. The application supplies bundled plugins. |
| `catalog` | `"mediaagent.catalog"` | Choose a single authorized catalog plugin or set `"off"`. An administrator configures the endpoint and credentials separately. |
| `filters` | `[]` | Enabled ignore plugins in order. Personal rules run first, followed by the first matching plugin. |

## `[preferences]`

`ignore` lists the rules checked in order for a new plan. Defaults cover samples (`sample`), trailers (`trailer`) and extras folders (`extras`). Set it to `[]` to disable personal and default rules. To include every video, also disable ignore plugins under **Settings → System → Plugins**. Only the first match is recorded for each video. Existing plans retain their file selections until you regenerate them.

```toml
[preferences]
ignore = [
  {kind = "sample"}, {kind = "trailer"}, {kind = "extras"},
  {kind = "folder", value = "Interviews", source = "downloads"},
  {kind = "suffix", value = ".outtakes"}
]
```

`folder` matches a whole folder name. `suffix` matches the end of the filename before its extension. Both are case insensitive. For custom rules, use `source` to restrict a rule to one existing source name, or omit it for all sources. You can use up to 64 rules. The `value` of a custom rule takes 1 to 64 characters, including letters, digits, internal spaces, dots, hyphens and underscores. Include at least one letter or digit. Paths, wildcards and regular expressions are unsupported.

**Remember titles and seasons.** `corrections` defaults to `[]` and accepts up to 256 entries. [Preview and save a rule](../guides/automation-and-approval.en.md#use-a-correction-for-the-next-episode) while reviewing a video. Changes apply to new plans. Both example entries belong in the existing `[preferences]` table.

```toml
corrections = [
  {source = "downloads", pattern = "Show.2023.S01E{episode}", type = "tv", tmdb_id = 123, title = "Example series", year = 2023, season = 2},
  {source = "downloads", pattern = "Dune.2021", type = "movie", tmdb_id = 438631, title = "Dune", year = 2021}
]
```

- `source` names an existing source folder. Review that source’s rules before pointing the same name at another folder.
- `pattern` matches the whole filename without its extension, ignoring case. It keeps the year, original season and any other tags. For TV, `{episode}` reads one episode or two consecutive episodes from each file. Set the target `season` to 0–99. Omit it for movies. Wildcards are unsupported.
- `title` and `year` are display values. MediaAgent checks `type`, `tmdb_id` and each episode against TMDB again. Multiple matches or conflicts with an ignore rule or a file you already confirmed need review. Use `library.exceptions` to choose the library separately.

**Choose a library using title metadata.** Empty `categories` leaves exceptions and defaults in effect. Add up to 64 ordered rules. The first rule that matches the library type and all conditions wins. Each rule needs a configured library name in `library` and at least one condition. Each condition can contain up to 32 distinct values. One matching value per condition is enough.

- `genres` takes TMDB genre IDs such as `[16]` for animation.
- `countries` takes two uppercase letters per country, for example `["JP"]`.
- `languages` matches the original language using two lowercase letters, for example `["zh", "cn"]`.

**Change filenames.** The defaults are `{title} ({year}){edition}` for `movie` and `{title} ({year}) - S{season}{episodes}` for `tv`. Include `{title}` or `{tmdb_id}` and keep the season and episode fields for TV. Add `{quality}` for video dimensions. Omit folders and extensions.

The examples assume a TV library called `Anime`. Substitute a real TMDB ID and job ID. Replace `REVISION` with the revision from each preview. It changes after every write.

```sh
mediaagent library categories
mediaagent library categories --preset animation --library Anime --kind tv --tmdb-id 19
mediaagent library categories --preset animation --library Anime --save --revision REVISION
mediaagent library naming tv --template '{title} - S{season}{episodes} [{quality}]' --job JOB_ID --index 0
mediaagent library naming tv --template '{title} - S{season}{episodes} [{quality}]' --save --revision REVISION
```

Use `--at N` or `--remove N` to replace or remove a rule. Numbers start at 1. Use `--genres`, `--countries` and `--languages` for custom conditions. To reset a template, use `--reset`. Save edits with `--save --revision REVISION`. [Library and filename examples](../guides/automation-and-approval.en.md#give-animated-movies-their-own-library)

## `[automation]`

| Key | Default | Meaning |
|---|---|---|
| `mode` | `"plan"` | `consult`, `plan`, `managed` or `autonomous` |
| `approval` | By mode | `manual` or `auto`. Defaults to `auto` for `managed` and `autonomous`, `manual` otherwise |
| `execution` | `"dry_run"` | `dry_run` previews or `apply` creates links after approval. Preview has been the default since v0.2.0. For v0.1.0, which defaulted to `apply`, select `dry_run` explicitly for trials |
| `sync_downloads` | `true` | Poll qBittorrent on each worker cycle |
| `triggers` | `[]` | Up to 64 rules by event and source. The first match wins |
| `schedules` | `[]` | Up to 64 scheduled scans |
| `scan_sources` | `[]` | Source IDs for folder checks each cycle |
| `scan_min_age` | `60` | Seconds to let files settle before scanning. Skip more recently modified files |

Each `[[automation.triggers]]` entry has these fields.

| Key | Meaning |
|---|---|
| `event` | `manual`, `download_added`, `download_completed`, `file_changed`, `scheduled` or `goal` |
| `instance`, `category`, `source` | Optional match conditions |
| `tags` | Optional. The torrent needs all listed tags |
| `approval`, `execution` | Approval and execution modes for matching files |

Each `[[automation.schedules]]` entry defines one periodic scan.

| Key | Meaning |
|---|---|
| `source` | Source ID. Use one schedule per source |
| `every_seconds` | Scan interval from 60 seconds to 366 days (31,622,400 seconds) |

See [Automation and approval](../guides/automation-and-approval.en.md).

## `[permissions]`

All permissions are Boolean and default to `false`. The `consult` mode treats them as disabled.

| Key | Allows | Can a proposal enable it? |
|---|---|---|
| `copy_files` | Copy videos and matching subtitles | No |
| `move_files` | Move local originals after individual approval | No |
| `organize_in_place` | Rename reviewed files inside the same library folder | No |
| `create_links` | Create and roll back library links | Yes |
| `copy_subtitles` | Copy additional subtitles to the library | Yes |
| `scrape_metadata` | Write built-in TMDB metadata and artwork or request a TMM scrape | Yes |
| `refresh_plex` | Refresh the connected Plex, Jellyfin or Emby library | Yes |
| `migrate_links` | Change existing file link types | No |
| `submit_downloads` | Add authorized resources to the downloader | No |
| `auto_execute_tasks` | Allow a goal to override effective trigger defaults with `auto` plus `apply` in `managed` or `autonomous` mode | Yes |

## Named libraries

A library folder can contain multiple movie and TV libraries. List them in `library.libraries`. Choose defaults with `library.defaults.movie` and `library.defaults.tv` and save overrides in `library.exceptions`. The name identifies the library. The folder is relative to the library folder. Keep at least one library per type. If the default is omitted, MediaAgent uses the first of that type.

```toml
[library]
path = "/data/media"
libraries = [
  { name = "Movies", type = "movie", folder = "Movies" },
  { name = "TV", type = "tv", folder = "TV Shows" },
  { name = "Anime", type = "tv", folder = "Anime", plex_section = 3 },
]
defaults = { movie = "Movies", tv = "TV" }
exceptions = [{ library = "Anime", type = "tv", tmdb_id = 19 }]
```

Use up to 64 exceptions. The first matching entry wins. Match by title ID and source folder ID. The destination library supplies the type. Plex sections are matched by folder. If no match is found, supply the positive section number in `plex_section`.

Older `destinations` settings keep their existing paths on load. The first settings write converts the default movie and TV libraries, existing destinations and Plex sections into library settings. If an older rule omitted the content type, or movies and TV shared a destination folder, the old rules remain read-only. Even after saving the new layout they still match in their original order before the new layout applies. Migration preserves existing videos, subtitles, posters and NFO files.

## `[qbittorrent.INSTANCE]`

| Key | Meaning |
|---|---|
| `type` | `qbittorrent` (default), `transmission` or `deluge`. Set separately for each instance |
| `url` / `url_env` | Web address of the client. Transmission also accepts a full RPC URL |
| `username_env` / `username_file`, `password_env` / `password_file` | For anonymous access to qBittorrent or Transmission, omit both values. Deluge Web only uses the password |
| `mappings` | Path mappings such as `{ remote = "/downloads", source = "nas1" }`. The remote prefix comes from qBittorrent. A settings proposal accepts up to 32 entries |
| `category` | Optional for qBittorrent only. Process torrents in this category and add authorized downloads to it |

## `[tmdb]`

| Key | Default | Meaning |
|---|---|---|
| `token_env` / `token_file` | — | TMDB read token, sent as a bearer token |
| `url` / `url_env` | `https://api.themoviedb.org/3` | API address |
| `language` | `en-US` | Query language, overridden by `[library] language` |
| `include_adult` | `false` | Controls adult search results and `adult_content` skips proposed by a model. Direct `tmdb_id` mappings bypass this flag check |

## `[tmm]`

HTTP is recommended for TMM v5.3.5 or later.

| Key | Default | Meaning |
|---|---|---|
| `url` / `url_env` | — | TMM HTTP API address |
| `key_env` / `key_file` | — | API key reference |
| `visible_root` | — | Library root as seen by TMM. May be a UNC path |
| `request_timeout` | `20` | Request timeout in seconds |
| `pending_wait_minutes` | `10` | Maximum wait for scraped metadata in minutes. Use a positive integer |

When both `url` and `url_env` are absent, TMM runs through the command line.

| Key | Default | Meaning |
|---|---|---|
| `executable` | — | Path to the TMM executable |
| `timeout` | `600` | Timeout in seconds per run |

## `[plex]`

| Key | Meaning |
|---|---|
| `type` | `plex` (default), `jellyfin` or `emby`. Choose one media server at a time |
| `url` / `url_env` | Media server address |
| `token_env` / `token_file` | Reference to a server token or API key |
| `visible_root` | Library root as seen by the server |

## `[intelligence]`

| Key | Meaning |
|---|---|
| `default` | Default backend name |
| `routing` | Routes for `chat`, `recognition` (single file) and `complex_collection` (multiple videos) |
| `fallback` | An ordered list for each primary backend, for example `{ main = ["local"] }`. Identification tries fallbacks when unavailable or out of quota. Chat stays on its chosen backend |
| `reviewer` | Optional independent review backend. Use a different backend from the planning backend and all its fallbacks |

An explicit route takes precedence over `default`. When both are missing, a single backend is selected automatically. With multiple backends you need to choose. When adding a second backend, purposes that relied on the only backend keep using the first through `default`. Testing and using a model in the web app switches chat to it. Check the current chat backend and why it was chosen with `mediaagent config show`.

Each `[intelligence.backends.NAME]` has the following options.

| Key | Default | Meaning |
|---|---|---|
| `type` | — | `model_api` |
| `provider` | See below | Model API, one of `openai`, `ollama` or `anthropic` |
| `url` / `url_env` | By preset or provider | Service URL or name of an environment variable containing it |
| `key_env` / `key_file` | — | API key reference. Ollama can omit the key |
| `model` / `model_env` | — | Model ID |
| `preset` | — | Provider preset supplying a default URL and API when no address is specified |
| `request_timeout` | `30` | Seconds per request |
| `context_chars` | `16000` | Maximum context length in characters |
| `max_tokens` | `1500` | Maximum tokens per response |
| `max_turns` | `6` (`10` for chat) | Maximum turns per decision |
| `max_tool_calls` | `12` (`24` for chat) | Maximum tool calls per decision |
| `deadline` | `120` | Total time limit in seconds per decision |

When `url` or `url_env` is present, `provider` determines the API and defaults to `openai`. A custom gateway using `preset = "anthropic"` and a URL also needs `provider = "anthropic"` to use the Anthropic API. With neither URL field, the preset supplies the address and default API. Without a preset, MediaAgent uses the provider's default address. The default provider is `openai`.

List available presets with `mediaagent models presets`. Use `mediaagent models list --preset deepseek` to enter a temporary key and list models. Zhipu returns `status: not_supported` and an empty list. Enter a model name manually. OpenRouter permits anonymous listing. To add a backend, the CLI reads the key without echoing it, tests tool use and saves the configuration as one history entry.

```sh
mediaagent models add main --preset deepseek --model deepseek-chat
mediaagent config set intelligence.routing.chat main
mediaagent models list main
mediaagent models test main
mediaagent credentials set model main
```

When adding a backend, MediaAgent creates a dedicated file for the key. Settings and history contain only references. A failed test removes the candidate file.

- The web app adds a backend with `POST /api/models/add/{name}`, using `preset` or `provider`, `model`, `key` and optional `url` and `limits`. The temporary model list endpoint `POST /api/models/list` also accepts a preset or provider, address and key. Both require login, a CSRF token and recent password confirmation.
- Rotate a key with `POST /api/credentials/model/{name}`, including `key` and the page's `expected_revision`. A changed configuration blocks rotation before the connection test.
- Testing and using a new model also sends `use_for_chat: true` and `expected_revision`. For an existing backend the same credential update endpoint receives `settings` with only changed `url`, `model` or `preset` fields, plus `expected_revision` and an optional new key. After validation, MediaAgent selects the chat route in the same write.

Changing a provider, URL or model with a bound key triggers another test. Before sending the key to a new endpoint, the web app requires review of that address and password confirmation. The CLI requires `--confirm-redirect ENDPOINT`. A connection result has a localized `message` and a `code` of `ok`, `auth_failed`, `model_not_found`, `no_tool_call` (the model replied directly), `no_tool_support`, `unreachable` or `invalid_response`. Route and fallback names must exist. Changes to routing take effect on the next call.

## Model usage and prices

The `fetch` setting under `[pricing]` defaults to `true`. Store custom provider and model prices in `pricing.overrides`.

The command `mediaagent usage --by model` groups by provider and model. Use `--by purpose` to separate chat, identification and review. UTC dates include both endpoints. MediaAgent stores request details for 180 days. When reading or recording usage, it archives older requests by day at most once per UTC day. Each request counts separately, including failures and requests without reported tokens.

The `input_tokens` total includes cache reads and writes. The `cache_read_tokens` and `cache_creation_tokens` fields also list them separately. A missing column returns `null`. The `estimated_cost` field totals the known portion in USD. The `unknown_price` and `unknown_tokens` flags indicate omissions. Home can use the `today` and `month` totals in `usage_summary`.

```toml
[pricing]
fetch = true

[pricing.overrides."deepseek/deepseek-chat"]
input = 0.30
output = 1.20
cache_read = 0.03
```

Use the exact provider/model key from the usage report. Prices are in USD per million tokens. Set `input`, `output`, `cache_read` and `cache_write` separately. Overrides take precedence. Components with usage and no price appear under `unknown_price_components`. Other components count as usual. Ollama defaults to zero.

Prices come from the public OpenRouter model list. The cache is checked when an administrator reads usage or prices or calls `refresh_model_prices`. Automatic requests run at most once per 24 hours. If a refresh fails, the last valid prices remain. With `fetch = false`, MediaAgent uses only custom prices and Ollama defaults and makes no online price requests. It identifies providers by effective API addresses. For custom proxies, specify prices under `custom/MODEL`. Unmatched prices show as unknown.

## `[resource_source]`

| Key | Meaning |
|---|---|
| `url` / `url_env` | Resource service address |
| `token_env` / `token_file` | Optional bearer token |

## `[download_policy]`

| Key | Default | Meaning |
|---|---|---|
| `instance` | — | qBittorrent instance for submissions |
| `save_path` | — | Save path as seen by qBittorrent. It must map to a source folder |
| `max_bytes` | — | Maximum size of one resource |
| `qualities` | — | Allowed quality labels |
| `reserve_bytes` | `0` | Free space to reserve after submission |
| `timeout_hours` | `168` | Maximum wait for completion in hours |

## `[mcp]`

| Key | Default | Meaning |
|---|---|---|
| `bind` | `"127.0.0.1"` | Listener address. TLS is required outside loopback |
| `port` | `8765` | Listener port |
| `token_env` / `token_file` | — | Bearer token, at least 32 ASCII characters without whitespace |
| `allowed_hosts` | Local addresses with port | Allowed `Host` headers |
| `allowed_origins` | `[]` | Allowed `Origin` headers |
| `tls_certificate`, `tls_key` | — | Certificate and private key paths |

## `[goals]`

| Key | Meaning |
|---|---|
| `default` | Default harness backend name |
| `mcp_url` | Goal MCP URL for harness connections. Omit usernames and passwords and use HTTPS outside loopback |

Configure each harness under `[goals.backends.NAME]`.

| Key | Default | Meaning |
|---|---|---|
| `url` | — | Harness container address, for example `http://harness-dsh:8786` |
| `key_env` / `key_file` | — | Runner key of 32 to 200 ASCII letters, digits or `._~-` characters |
| `timeout` | `420` | Time limit per goal, from 1 to 1800 seconds |

## `[goal_mcp]`

Use the same keys as `[mcp]` except for token settings. Each goal gets its own session token.

## `[path_evidence]`

| Key | Meaning |
|---|---|
| `mounts` | Up to 100 mount records. Each includes `service`, `storage`, `physical` and `visible`. See [Paths and mounts](../guides/paths-and-mounts.en.md) |

## `[pathspace]`

Describe storage and service views together in place of `[sources]` and `[library] path`. If you specify both forms, they must agree.

| Key | Meaning |
|---|---|
| `storages.NAME.physical` | Absolute path on the storage |
| `storages.NAME.local` | Path visible to MediaAgent |
| `storages.NAME.views.SERVICE` | `{ visible = "path seen by the service", path = "optional relative path within storage" }`. The service name cannot be `mediaagent` |
| `roots.NAME` | `{ storage = "storage name", path = "optional relative path", marker = "optional marker filename" }`. Include `library`. Other roots are source IDs |

## Environment variables

| Variable | Meaning |
|---|---|
| `MEDIAAGENT_CONFIG` | Configuration file path |
| `MEDIAAGENT_SECRET_DIR` | Credential directory |
| `MEDIAAGENT_STORAGE` | Host directory mounted at `/data` by Compose, containing `downloads` and `media` |
| `MEDIAAGENT_UID`, `MEDIAAGENT_GID` | Runtime user in Compose, default 1000 |
| `PYTHON_IMAGE` | Python base image for source builds |
| `MEDIAAGENT_DSH_RUNNER_KEY`, `MEDIAAGENT_CODEX_RUNNER_KEY`, `MEDIAAGENT_CLAUDE_RUNNER_KEY` | Individual runner keys |
| `DSH_MESSAGES_BASE_URL` | Anthropic Messages endpoint used by DSH. Empty selects the official endpoint |
| `MEDIAAGENT_GOAL_MCP_URL` | Must match `[goals] mcp_url` exactly, default `https://goal-mcp:8765/mcp` |
| `CODEX_HARNESS_VERSION`, `CLAUDE_HARNESS_VERSION`, `DSH_HARNESS_VERSION` | Harness versions used during image builds |
| `CODEX_HARNESS_MODEL`, `CLAUDE_HARNESS_MODEL` | Model choices for Codex and Claude Code |
| `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL`, `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL` | Model credentials and addresses passed to the corresponding harness containers |

Other variable names, such as `TMM_API_KEY` and `QBIT_NAS1_USER`, come from `*_env` keys in the configuration.

To request fresh prices immediately, use the refresh action in **Settings → AI assistant → Advanced**. Manual refresh also avoids OpenRouter when price fetching is disabled.
