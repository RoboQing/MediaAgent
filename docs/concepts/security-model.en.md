# Security model

[中文](security-model.md) · [User guide](../README.en.md)

This page describes who has administrator access, how each interface authenticates, which actions models can propose, where credentials live and what requires human approval.

## Trust boundaries

An **administrator** is anyone who can control the MediaAgent containers or their data. This includes people with either of these abilities.

- Run `docker compose exec`, `docker compose run` or other Docker commands on the host.
- Read or write `config/config.toml`, `.env`, `state/`, `private/` or `tls/` in the deployment directory.

The local CLI relies on container access for authentication. Protect host accounts and the deployment directory as carefully as Docker itself.

MediaAgent treats the following as **untrusted data** and never executes their contents as instructions.

- Model output, including chat responses, identification results and harness proposals.
- Responses from external services such as qBittorrent, TMDB, TMM, Plex and resource providers.
- Filenames, torrent names, NFO contents and subtitles.

## Authentication by interface

| Interface | Authentication |
|---|---|
| Local CLI (`mediaagent ...`) | Host and container access controls |
| MCP over stdio (`mediaagent mcp`) | Same as the local CLI |
| MCP over HTTP (`mcp` service) | Bearer token |
| Goal MCP for harnesses (`goal-mcp` service) | Separate session token for each goal |
| Web app | Username and password |

### MCP over HTTP

- The token comes from `token_env` or `token_file`. It must be an ASCII string of at least 32 characters without whitespace. Comparison uses constant time.
- Binding outside loopback requires a TLS certificate and private key. Without them the service refuses to start.
- The service checks the `Host` header against `allowed_hosts` to prevent DNS rebinding. It does not trust proxy forwarding headers.
- The request body limit is 1 MiB. The connection limit is 20 concurrent connections.
- Compose publishes only on `127.0.0.1:8765` on the host.

### Goal MCP for harnesses

- Each dispatch generates a random session token for the harness. The database stores only its SHA-256 digest.
- The token works only for the running goal. It expires when the goal ends or after the timeout in `[goals.backends.*]` plus 30 seconds.
- A session can see only its own goal. It can use read-only queries and proposal tools prefixed with `goal_`. If the goal has files attached, organization proposals must stay within that list.
- Off-loopback connections require HTTPS. Use a certificate signed by your CA between `goal-mcp` and the harness containers.
- Calls from MediaAgent to a harness container use a separate runner key of 32 to 200 ASCII letters, digits or `._~-` characters. The session token and runner key are replaced with `[redacted]` if present in the summary returned by a harness.
- Harness containers use only the internal and outbound networks. They have no media, state or credential directory mounts.

### Web app

- One administrator signs in with a username and password. Passwords must be at least 10 characters and are stored as salted scrypt hashes.
- You can create the administrator over HTTP on your LAN. Web setup requires a one-time code even from the local machine. Find the code in the current container startup log or terminal. It expires once the administrator is created. Complete this step before enabling an HTTPS reverse proxy.
- Session tokens are random. The database stores only their digests. Cookies use HttpOnly and SameSite=Strict, plus Secure for direct TLS or when the HTTPS reverse proxy option is enabled. Without **Remember me**, the cookie expires when the browser closes and the server session expires after 12 hours. With it, the session lasts 30 days. Changing or resetting the password ends all sessions.
- Reset a forgotten password by running the reset command in the container. Container access already carries administrator privileges.
- Login and setup code attempts are rate-limited by source address.

For startup and password reset steps, see [Open the web app](../getting-started/webui.en.md).

## What models can read and propose

Every capability declares an effect (read, propose or change) and its allowed audiences. Chat, identification backends and harness goal sessions have access to read and proposal tools only.

- Allowed actions include querying sources, libraries, TMDB and job status, preparing organization and subtitle plans and settings proposals, submitting jobs and goals, and proposing subtitles, link conversion or downloads.
- Restricted actions include approving jobs or proposals, applying plans, rolling back, approving settings, submitting downloads and entering credentials.

Standard MCP clients can cancel jobs. For goal MCP tools, see [AI backends and harnesses](../guides/ai-backends-and-harness.en.md). Administrators can approve and execute through the local CLI or authenticated web app.

**Your configuration** permits automatic execution in two cases.

- In `managed` or `autonomous` mode, organization jobs under `auto` plus `apply` create links automatically and can write missing seed NFO files as configured.
- In `autonomous` mode, authorized downloads proposed by a harness goal under `auto` plus `apply` receive automatic approval. Download policy checks still apply.

## Credentials

| Location | Contents | Handling |
|---|---|---|
| `.env` | Environment variables referenced by `*_env` keys | Injected into the container by Compose. Restrict access and keep the file out of version control |
| `private/` | Credential files referenced by `*_file` keys | Mounted at `/run/mediaagent-secrets` with directory mode `700`. Limit access to the container UID |
| `tls/` | Certificates, keys and CA for MCP and goal MCP | Compose secrets supply `cert.pem` and `key.pem` to `mcp` and `goal-mcp`. Each harness mounts `ca.pem` read-only to verify goal MCP |

- Integration settings contain only variable names or file references. Chat saves messages and sends them to the model. Enter passwords, tokens and API keys through private fields in settings or proposal details, `.env` or `private-input`.
- Run `mediaagent private-input REFERENCE` in an interactive terminal to enter a credential file. Input stays hidden. The command writes a temporary file, then atomically replaces the destination.
- Credential entry is unavailable to chat, MCP, identification backends and harnesses. They cannot obtain credential values. Settings proposals accept public fields only. The system generates credential references.
- The `collect-mounts` command omits settings, state, credential and certificate mounts from exported evidence.
- MediaAgent containers need no Docker socket mount.

## High-impact actions and approval

- **Overwriting, replacing and deleting library files** require human approval in every mode, including link conversion and migration. Automatic linking can add missing seed NFO files. Replacing links needs administrator approval. Existing library migrations always require review.
- **Choose a link or copy to keep the original.** Symbolic links and copies allow a read-only source. Hard links need a common writable mount. Editing file contents affects both names. Link conversion and rollback depend on unchanged originals.
- **Moving removes files from the source.** [Moves and in-place renames](../guides/placement.en.md) each need permission and approval for every job. You can move only self-managed files. Renaming affects the selected files in their existing library folders.
- **Keep your own metadata.** Built-in scraping can complete an unchanged placeholder NFO created by MediaAgent. Undo keeps show metadata shared with other batches. A subtitle with the same name and different content stops the subtitle plan and stays in place.
- **Preview checks the plan only.** Even with approval, `dry_run` organization creates no links and performs no scraping or library refresh. Direct [authorized download submissions](../guides/authorized-downloads.en.md) can still add torrents to the downloader.
- **Plans are bound to settings.** A plan records its policy version. Changes to permissions, storage or automation can require a new plan. The executor checks the plan and existing files again while holding the execution lock before applying.
- **Rollback checks every destination first.** Changes since creation stop rollback with `target_changed`.

## Deployment recommendations

- **Publish on loopback.** Bind MCP and similar ports to `127.0.0.1` on the host and connect over an SSH tunnel. For external access, use TLS or a TLS reverse proxy.
- **Use read-only sources where possible.** With symbolic links, only the library needs write access. Hard links require a common writable mount. For an initial evaluation you can even mount the library read-only.
- **Run as a regular user.** The image defaults to UID 1000. Choose a non-root user with `MEDIAAGENT_UID` and `MEDIAAGENT_GID`.
- **Keep the container protections.** Compose configures a read-only root filesystem, `cap_drop: [ALL]`, `no-new-privileges` and a temporary `/tmp`.
- **Keep keys separate.** Use distinct, sufficiently long random values for MCP and each harness runner.
- **Restrict host access.** Accounts with Docker command access have administrator privileges in MediaAgent.

Please [report security issues privately](../../SECURITY.en.md).
