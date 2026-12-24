# Deploy MediaAgent

[中文](deploy.md) · [User guide](../README.en.md)

Run MediaAgent with Docker Compose on a Linux NAS or server. Keep your existing downloader and media server, or [install qBittorrent with Jellyfin or Plex](../guides/nas-docker.en.md). You can skip all three if you only want to organize files you put in the source folder yourself.

**Run the CLI inside the container**, for example `docker compose exec mediaagent mediaagent config check`. A CLI installed on the host resolves relative paths from another directory and could open a different state database or library. Running the host CLI against the deployment's `config/config.toml` is unsupported.

## Requirements

- A Linux host with Docker Engine and Docker Compose. The release images support `linux/amd64` and `linux/arm64`. Use the same bundle on an ARM NAS or a Raspberry Pi running 64-bit Linux. Docker chooses the image for your platform.
- Storage for the downloads and the library. See the [recommended storage layout](#recommended-storage-layout). Symbolic links are the default. Hard links require a single writable mount containing the source and library folders.
- A TMDB v4 Read Access Token to identify and verify titles.
- Connect a downloader, media server, tinyMediaManager (TMM) or chat model if needed. For artwork and metadata use built-in TMDB or enable the HTTP API in TMM (preferably v5.3.5 or later).

## Recommended storage layout

Keep downloads and the library under one parent folder on the same storage volume.

```text
/volume1/data/
├── downloads/   qBittorrent save location
└── media/       MediaAgent library folder
```

Give qBittorrent, MediaAgent, Plex and TMM the same paths to these folders, `/data/downloads` and `/data/media`. You can then enter the qBittorrent paths as they are. Plex and TMM can follow relative symbolic links from the library to the source files.

**Symbolic links (default).** You can mount each folder separately. MediaAgent writes to the library folder and can read downloads from a read-only mount. Deleting a torrent's source file breaks the link in the library.

**Hard links.** Keep both folders on the same filesystem. On a Btrfs NAS, they must also be in the same subvolume. For the example above, set `MEDIAAGENT_STORAGE=/volume1/data` in `.env`. MediaAgent mounts this entire folder once at `/data` with write access. Choose a folder dedicated to media. Keep configuration, credentials, backups and personal files outside it. Plex only needs read access for playback.

Docker treats each bind mount separately. Binding `downloads` and `media` individually prevents the container from creating hard links between them even on the same physical disk. Once linked, both names refer to the same data. Deleting the download leaves the library file playable.

You can also use symbolic links when downloads and the library are on separate volumes. Check three things.

- **Consistent paths.** Let Plex and TMM see the same paths as MediaAgent or describe their paths with PathSpace views and mount evidence. See [Paths and mounts](../guides/paths-and-mounts.en.md).
- **Network storage.** Keep the shared folders mounted on all devices. A NAS restart or a dropped SMB connection can temporarily break links.
- **One library folder.** Organize downloads from multiple NAS devices into named libraries under a single folder. Use per-source overrides to change the destination.

After deployment, run `mediaagent call inspect_paths` to check whether hard links can reach the library from each source and whether symbolic links resolve in each service.

### Connect to services on the same NAS

For a service listening on the Docker host, use `host.docker.internal` and its host port, for example `http://host.docker.internal:8081`. The service must accept connections from the Docker network. A container's `localhost` points back to itself.

If qBittorrent only exposes a port inside Docker, find its network with `docker network ls`. For a trusted network named `downloads_default`, put this in `compose.override.yaml` next to `compose.yaml`. Replace the network name with yours.

```yaml
services:
  mediaagent:
    networks: [default, media-services]
  web:
    networks: [default, media-services]
networks:
  media-services:
    external: true
    name: downloads_default
```

Run `docker compose config --quiet` and `docker compose up -d`. Use the downloader's service name and internal port, for example `http://qbittorrent:8080`. Both the web app and worker need access. Only join networks whose members you trust.

## Install the release bundle

Download `MediaAgent-deploy-vX.Y.Z.tar.gz` and its `.sha256` file from the same GitHub release. The bundle contains `compose.yaml`, `.env.example`, `config.example.toml`, the `AGENTS.md` handbook for assistants, `README.md`, their English editions, `LICENSE` and `NOTICE`. Compose pins each image by digest. This is the recommended installation method and needs no local build.

```sh
sha256sum -c MediaAgent-deploy-vX.Y.Z.tar.gz.sha256
tar -xzf MediaAgent-deploy-vX.Y.Z.tar.gz
cd MediaAgent
mkdir -p config
cp config.example.toml config/config.toml
cp .env.example .env
mkdir -p state private
chmod 700 private
```

## Build from source

```sh
git clone https://github.com/RoboQing/MediaAgent.git MediaAgent
cd MediaAgent
mkdir -p config
cp config.example.toml config/config.toml
cp .env.example .env
mkdir -p state private
chmod 700 private
```

Follow the same steps as for the release bundle. Add `--build` the first time you start the services, for example `docker compose up --build -d`. If Docker Hub is unavailable, set `PYTHON_IMAGE` in `.env` to an official Python image from a mirror.

## Configure Compose and folders

If you manage containers through a graphical interface, see [Synology and Unraid](../guides/nas-docker.en.md) for volume and user settings.

1. **Runtime user.** `MEDIAAGENT_UID` and `MEDIAAGENT_GID` in `.env` default to 1000. This user needs write access to `config`, `state`, `private` and the library folder. Restrict `private` to that user (`chmod 700`). Before startup, run `sudo chown 1000:1000 config config/config.toml state private` on the host with your UID and GID.
2. **Media folder.** In `.env` set `MEDIAAGENT_STORAGE=/volume1/data` for the layout above. To try empty local folders instead, keep `./data` and run `mkdir -p data/downloads data/media`. The folders must already exist when you start the services. In **Settings → Libraries**, select `/data/downloads` for your source and `/data/media` for your library.
3. **Mount markers.** Select the library in the web app and save and check the settings to configure its marker automatically. For a read-only download folder, create the marker file on the volume itself, then enter its filename under advanced storage settings. MediaAgent treats a missing marker as offline storage and suspends access.
4. **Consistent paths.** Plex and TMM need access to the corresponding source and library folders. If their paths differ from MediaAgent's, see [Paths and mounts](../guides/paths-and-mounts.en.md).

### Keep downloads read-only

For symbolic links or separate disks, replace the entire `/data` mount entry in `compose.yaml` with these two entries. Adjust the host paths. Keep the configuration, state and private mounts. In this layout `MEDIAAGENT_STORAGE` is unused and hard links are unavailable.

```yaml
    - type: bind
      source: /volume1/downloads
      target: /data/downloads
      read_only: true
      bind: {create_host_path: false}
    - type: bind
      source: /volume2/media
      target: /data/media
      bind: {create_host_path: false}
```

### Why the settings directory needs write access

Bind the entire `./config` directory to `/config/settings` with write access. The container reads `/config/settings/config.toml`. Saving settings writes a temporary file next to it, then atomically replaces the original. Binding a single file prevents this replacement even when writable.

## Existing installations

**This version cannot open state databases from v0.3.3 or earlier.** If you see `database_version`, keep the entire original directory intact. Leave its database files in place.

1. Stop the old web and background services and back up the entire deployment directory. Its administrators, jobs, chats and rollback records remain in the old state directory.
2. Install in another directory with a new, empty `state/` shared by the new web and background services. Create an administrator and check your source and library folders. Leave existing videos, subtitles and posters in place.
3. Start with **Preview only**. Disable folder scanning and automatic organization of completed downloads. A fresh installation has no record of prior jobs. Enabling automation checks completed downloads again. The new installation cannot undo work performed by the old one.

To inspect your old records, first stop the new services, then start the previous version in its original directory. Keep only one installation active on the same files at a time.

## Start and check the services

A plain `docker compose up -d` starts the web app and worker. Port 8080 is published on all host interfaces by default. Restrict it to your trusted LAN. For access only from the NAS, set `web.ports` to `["127.0.0.1:8080:8080"]`. To run only the worker, use `docker compose up -d mediaagent`.

To try just one torrent, set `sync_downloads = false` under `[automation]` before startup. New jobs have defaulted to preview since v0.2.0. Check write access to the settings, state and credentials directories as the container user before starting the services.

```sh
docker compose config --quiet
docker compose run --rm --no-deps --entrypoint sh mediaagent -ec 'test -w /config/settings && test -w /config/state && test -w /run/mediaagent-secrets'
docker compose up -d
docker compose exec mediaagent mediaagent storage
```

From your LAN, open `http://NAS-IP:8080`, for example `http://192.168.1.10:8080`. Run `docker compose logs web | grep 'WebUI setup code'` in the deployment directory. Enter the code from the latest startup to create the administrator.

The `storage` command shows availability and free space for each folder. If you see `online: false`, use `reason` to check the mount, permissions and markers. See [Troubleshooting](../guides/troubleshooting.en.md).

The long-running `mediaagent` service runs `mediaagent serve`. Each cycle syncs the downloader if enabled, scans configured inbox folders and advances due jobs. The default wait after each cycle is 30 seconds. Change it with `serve --interval SECONDS`, run one cycle with `serve --once` or advance due jobs once with `mediaagent tick`.

## Run commands in the container

Run the `mediaagent ...` examples in this guide from a container shell opened with `docker compose exec mediaagent sh`, or run a single command directly.

```sh
docker compose exec mediaagent mediaagent jobs pending
```

Add `-T` when reading standard input, for example `docker compose exec -T mediaagent mediaagent upload subs.7z --stdin < subs.7z`. Put JSON files in `state` on the host and read them through `/config/state/filename` in the container.

One-off queries and actions usually return JSON on standard output. A successful `private-input` exits with status 0 and no output. Application errors go to standard error as `{"error": {"code": ..., "message": ...}}` with status 1. An invalid command, missing argument or invalid option value causes argparse to print usage and an explanation on standard error with status 2. See [Error codes](../reference/error-codes.en.md).

## Compose services

| Service | Profile | Purpose |
|---|---|---|
| `mediaagent` | Default | Background service running `serve` |
| `bootstrap` | `bootstrap` | Mounts just settings, state and credentials for chat-based setup before connecting storage |
| `web` | Default | [Web app](webui.en.md), published to port 8080 on all NAS interfaces by default |
| `qbittorrent` | `qbittorrent` | Optional downloader that saves files in the source folder `/data/downloads` |
| `jellyfin` | `jellyfin` | Optional media server with read-only access to `/data` |
| `plex` | `plex` | Optional media server with read-only access to `/data`. Claim the server on first launch. |
| `mcp` | `mcp` | HTTP MCP service with token authentication, published only to `127.0.0.1:8765` on the host |
| `goal-mcp`, `goal-worker` | `goals` | Isolated MCP sessions per goal and goal dispatch for AI harnesses |
| `harness-dsh`, `harness-codex`, `harness-claude` | `dsh`, `codex`, `claude` | DeepSeek harness, Codex or Claude Code in separate containers |

MediaAgent containers use a read-only root filesystem, drop all Linux capabilities and prevent privilege escalation. See [AI backends and harnesses](../guides/ai-backends-and-harness.en.md) and [Security model](../concepts/security-model.en.md).

## Remote access

Create the administrator from your LAN first. Then use an HTTPS reverse proxy for your domain or an SSH tunnel to the NAS. [Set up remote access](webui.en.md#remote-access)

## Next steps

- [Initial configuration](first-configuration.en.md)
- [Organize your first movie](first-run.en.md)
