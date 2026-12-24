# One configuration file

[中文](configuration.md) · [User guide](../README.en.md)

A Compose deployment uses `config/config.toml` on the host. The settings service validates web saves, `mediaagent config set` and administrator-approved proposals before writing to this file. It edits only the affected keys, preserving other comments, blank lines and ordering. It writes a temporary file in the same directory before replacing the original. Failed validation leaves the previous settings intact.

| Who can change it | When it applies |
|---|---|
| Deployment administrator editing the file | `[state]`, `[web]`, `[mcp]`, `[goal_mcp]`, `[goals]` and `[pathspace]`. Read-only in the web app. Restart affected containers after edits |
| Deployment administrator locking settings | Edit `locked` under `[web]` and restart. The web app, chat, MCP and harnesses respect these locks. Local CLI operators can still modify editable keys with a lock notice |
| Administrator saving directly | Interface language, library language and upload limits, for example. The web app and CLI share the same validation |
| Administrator after confirmation | Changing storage roots, service URLs, high-risk permissions or credentials directly in settings requires recent administrator password confirmation. Changing where an existing credential is sent also requires checking the new endpoint |
| Proposals only | Chat and ordinary MCP clients can propose settings changes or credential rotation. An administrator reviews and approves. A storage root change alone needs a directory check. Changes to `confirm` tier keys also require recent password confirmation |

A harness can inspect existing settings proposals by ID. For a goal, it can propose organization, subtitles, link conversions or downloads.

For example, to reserve link conversion permission for the deployment administrator, add a lock in the existing table. Locking a key preserves its current value. To disable conversion, also set the permission to `false`.

```toml
[web]
locked = ["permissions.migrate_links"]
```

Configuration contains credential references only. A `*_file` key points to a regular file in `private/`. A `*_env` key names an environment variable. Enter a new value in a private web form or at a hidden CLI prompt. Settings show the source and status. References switch only after successful verification. History and audit omit credential values.

## Manual edits, history and rollback

Use `mediaagent config show --json` to inspect effective settings and file status. After editing manually, run `mediaagent config check`. The service detects file changes, reloads and records manual edits and changed keys. A running service keeps its last valid settings if the new file is invalid. The web app shows an error until you repair the file. Avoid saving in an editor and the web app at the same time.

Open the settings change history or run `mediaagent config history`. The state database records time, origin and changes. Older audit entries can show timestamps, recorded interfaces and approval or rollback actions, but may lack proposal IDs and per-key differences. Use `mediaagent config revert ID` for reversible changes and the proposal details page for proposal rollback. If current values no longer match, `configuration_changed` asks you to check subsequent edits first.

The web app and CLI share `ui.language`. By default, the browser and command environment each determine the displayed language. Choose a fixed language under **Settings → System**. File naming and metadata lookup languages are independent. [Interface language](../reference/configuration.en.md#ui)

See the [configuration reference](../reference/configuration.en.md) for all keys, defaults and save permissions.
