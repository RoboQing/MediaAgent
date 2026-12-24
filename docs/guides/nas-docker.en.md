# Deploy from the Docker interface on your NAS

[中文](nas-docker.md) · [User guide](../README.en.md)

Verify and unpack the deployment bundle. Copy `.env.example` to `.env`, create `config/`, `state/` and `private/`, then copy `config.example.toml` to `config/config.toml`. Choose a NAS user who can read the downloads and write to the library. Look up the numeric UID and GID and substitute them in `sudo chown 1000:1000 config config/config.toml state private` in the deployment directory. The user needs write access to all three directories. Restrict other users' access to `.env` and `private/`.

| Host directory | Container path | Access |
|---|---|---|
| `config/` in the deployment directory | `/config/settings` | Read and write, bind the entire directory |
| `state/` in the deployment directory | `/config/state` | Read and write |
| `private/` in the deployment directory | `/run/mediaagent-secrets` | Read and write |
| Common parent set in `MEDIAAGENT_STORAGE` | `/data` | Read and write, contains `downloads` and `media` |

For example, if your NAS holds `/volume1/data/downloads` and `/volume1/data/media`, put `MEDIAAGENT_STORAGE=/volume1/data` in `.env`. The container sees the source as `/data/downloads` and the library folder as `/data/media`. To keep downloads read-only, mount folders separately, for example `/srv/storage/nas1/downloads` read-only and `/srv/storage/library` read-write. Choose symbolic links for separate mounts. [Storage layout and hard link requirements](../getting-started/deploy.en.md#recommended-storage-layout)

### Synology Container Manager

1. Put the deployment directory in a Synology shared folder. Enter `MEDIAAGENT_UID` and `MEDIAAGENT_GID` in `.env`.
2. Create a Compose project in Container Manager. Choose the deployment directory as the working directory and the bundled `compose.yaml` as the project configuration. Check that `MEDIAAGENT_STORAGE` in `.env` points to the correct shared folder.
3. Compare the volume settings with the table above. The web and background services start together by default. Keep the web service's `command` and port mapping.
4. Start the project and check that both `mediaagent` and `web` are running. Find `WebUI setup code` from the latest startup in the `web` container log for your first login.

See [Synology projects](https://kb.synology.com/en-global/DSM/help/ContainerManager/docker_project) for working directory and Compose file options.

### Unraid

1. Unpack the bundle in its own directory on the app data share. In Docker, use the bundled `compose.yaml` to create background and web containers. Use the complete image reference from the `mediaagent` service for both, including the digest. Keep the default command for the background container and set the web container's command argument to `web`.
2. Add each volume from the table above to both containers. Use full host paths such as `/mnt/user/appdata/MediaAgent/config`. Both containers need the same settings, state, private and media paths.
3. Pass your `--user UID:GID`, the environment variables in `.env` and `MEDIAAGENT_SECRET_DIR=/run/mediaagent-secrets` as in the bundle. Keep the read-only root filesystem, temporary directories and permission settings. Publish `8080:8080` on the web container only.
4. Start both containers and look for `WebUI setup code` in the latest startup log of the web container.

See [Unraid container management](https://docs.unraid.net/unraid-os/using-unraid-to/run-docker-containers/managing-and-customizing-containers/) for host paths, container paths and environment variables.

### First login

Follow [Open the web app](../getting-started/webui.en.md) to create an administrator at `http://NAS-IP:8080` on the LAN. In the library step, select the writable library folder, for example `/data/media`, then save and check. If a folder is missing, check the volumes of both containers on the NAS. Save your changes and recreate the affected containers, then return to setup.
