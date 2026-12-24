# Deploy from the Docker interface on your NAS

[中文](nas-docker.md) · [User guide](https://github.com/RoboQing/MediaAgent/blob/main/docs/README.en.md)

Verify and unpack the deployment bundle. On a new installation, copy `.env.example` to `.env`, create `config/`, `state/` and `private/`, then copy `config.example.toml` to `config/config.toml`. Choose a NAS user who can read the downloads and write to the library. Look up the numeric UID and GID and substitute them in `sudo chown 1000:1000 config config/config.toml state private` in the deployment directory. The user needs write access to all three directories. Restrict other users' access to `.env` and `private/`.

| Host directory | Container path | Access |
|---|---|---|
| `config/` in the deployment directory | `/config/settings` | Read and write, bind the entire directory |
| `state/` in the deployment directory | `/config/state` | Read and write |
| `private/` in the deployment directory | `/run/mediaagent-secrets` | Read and write |
| Common parent set in `MEDIAAGENT_STORAGE` | `/data` | Read and write, contains `downloads` and `media` |

For example, if your NAS holds `/volume1/data/downloads` and `/volume1/data/media`, put `MEDIAAGENT_STORAGE=/volume1/data` in `.env`. The container sees the source as `/data/downloads` and the library folder as `/data/media`. To try an empty deployment, keep the default `./data` and run `mkdir -p data/downloads data/media`. To keep downloads read-only, mount folders separately, for example `/srv/storage/nas1/downloads` read-only and `/srv/storage/library` read-write. For separate mounts, choose symbolic links and update the optional services' mounts as well. [Storage layout and hard link requirements](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.en.md#recommended-storage-layout)

## Choose services to install together

Edit `.env` in a Docker Compose project that supports profiles. Leave `COMPOSE_PROFILES` empty to start only the web app and worker. If you have a downloader or media server, select only the services you need. Keep any other profiles you already use and separate names with commas.

| Install | `COMPOSE_PROFILES` | Address in setup |
|---|---|---|
| Downloader | `qbittorrent` | `http://qbittorrent:18080` |
| Media server | `jellyfin` or `plex` | `http://jellyfin:8096` or `http://plex:32400` |
| Both | `qbittorrent,jellyfin` or `qbittorrent,plex` | Use the corresponding pair above |

The optional web interfaces are local to the NAS by default. For LAN access, set `NAS_BIND_IP` to the NAS's private IP, for example `192.168.1.10`. Restrict access to trusted devices, especially until you finish setting up administrators. Check the list from `docker compose config --services` and start with `docker compose up -d`. If a port is busy, change the corresponding number in `.env` and run the startup command again.

- **[qBittorrent](https://docs.linuxserver.io/images/docker-qbittorrent/)** uses `QBITTORRENT_PORT`, default 18080. Choose a free port from 1024 to 65535, avoiding the web app's port 8080. Both the host and container ports change, so update existing connections too. Check `docker compose logs qbittorrent`, sign in as `admin` with the temporary password from this startup and immediately set your own password. Check that the save path is `/data/downloads`. The downloader can write only to this media subfolder. The `qbittorrent.default.conf` template applies only to new configuration volumes.
- **[Jellyfin](https://docs.linuxserver.io/images/docker-jellyfin/)** uses `JELLYFIN_PORT`, default 8096. Finish the web setup and create an API key on the dashboard.
- **[Plex](https://docs.linuxserver.io/images/docker-plex/)** uses `PLEX_PORT`, default 32400. Claim a new server at first startup. In Bash in the deployment directory, run the following commands, paste a [short-lived claim code](https://plex.tv/claim) when prompted and press Enter. Once `http://NAS-IP:32400/web` shows the claimed server, run `docker compose up -d` to recreate the container without the temporary code. Keep the code out of the shared `.env`. Use a [Plex access token](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/) to connect MediaAgent. For both media servers, the port setting changes only the host port.

```bash
read -rs -p "Plex claim " PLEX_CLAIM
PLEX_CLAIM="$PLEX_CLAIM" docker compose up -d plex
unset PLEX_CLAIM
```

Both media servers see the entire `/data` tree read-only. In your chosen server, point the movie and TV libraries to `/data/media/Movies` and `/data/media/TV`, adjusting the names to match your folders. Leave downloads out of the libraries.

## Synology Container Manager

1. Put the deployment directory in a Synology shared folder. Enter `MEDIAAGENT_UID` and `MEDIAAGENT_GID` in `.env`.
2. Create a Compose project in Container Manager. Choose the deployment directory as the working directory and the bundled `compose.yaml` as the project configuration. Check that `MEDIAAGENT_STORAGE` in `.env` points to the correct shared folder.
3. Compare the volume settings with the table above. The web and background services start together by default. Keep the web service's `command` and port mapping.
4. Start the project and check that both `mediaagent` and `web` are running. Find `WebUI setup code` from the latest startup in the `web` container log for your first login.

See [Synology projects](https://kb.synology.com/en-global/DSM/help/ContainerManager/docker_project) for working directory and Compose file options.

## Unraid

1. Unpack the bundle in its own directory on the app data share. In Docker, use the bundled `compose.yaml` to create background and web containers. Use the complete image reference from the `mediaagent` service for both, including the digest. Keep the default command for the background container and set the web container's command argument to `web`.
2. Add each volume from the table above to both containers. Use full host paths such as `/mnt/user/appdata/MediaAgent/config`. Both containers need the same settings, state, private and media paths.
3. Pass your `--user UID:GID`, the environment variables in `.env` and `MEDIAAGENT_SECRET_DIR=/run/mediaagent-secrets` as in the bundle. Keep the read-only root filesystem, temporary directories and permission settings. Publish `8080:8080` on the web container only.
4. Start both containers and look for `WebUI setup code` in the latest startup log of the web container.

See [Unraid container management](https://docs.unraid.net/unraid-os/using-unraid-to/run-docker-containers/managing-and-customizing-containers/) for host paths, container paths and environment variables.

## First login

Follow [Open the web app](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/webui.en.md) to create an administrator at `http://NAS-IP:8080` on the LAN. In the library step, select the writable library folder, for example `/data/media`, then save and check. If a folder is missing, check the volumes of both containers on the NAS. Save your changes and recreate the affected containers, then return to setup.

## Check connections and recreation

1. Setup step three checks internal service addresses. Wait for initialization and run the check again, or use `docker compose exec mediaagent mediaagent services detect`. If several candidates appear, select the address from the table. MediaAgent checks existing services at their saved addresses. To update one, open the downloader or media server page in settings.
2. Enter the downloader username and new password or the server key. Test and save. Check the download mapping to `/data/downloads` and select the matching libraries. Try downloading a video you have permission to use. Choose manual review and allow link creation and refresh. Check the plan, confirm organization and verify that the task and player show the indexed file.
3. Keep the same project name and working directory. Each optional service stores `/config` in its own Docker named volume. Back up these volumes and `config/`, `private/` and `state/` before upgrading. Recheck connections, downloads and task history after recreation. Avoid `down -v`, which deletes the named volumes.
4. Turn off the corresponding sync or refresh before disabling a service. For example, run `docker compose stop jellyfin`, remove `jellyfin` from `COMPOSE_PROFILES` and run `docker compose up -d`. The saved connection will fail its check. Update it on the media server page or re-enable the profile.
