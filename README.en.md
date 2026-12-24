# MediaAgent

[中文](README.md) · [User guide](https://github.com/RoboQing/MediaAgent/blob/main/docs/README.en.md)

Keep seeding a download and find the same film by title on your TV. MediaAgent identifies movies and TV episodes, pairs their subtitles and gives each file a clear name in your library. **Using links keeps your originals in place without storing a second copy.**

[Install on Windows or Mac](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/desktop.en.md) · [Organize your first movie](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-run.en.md) · [Install on a NAS](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.en.md) · [Latest release](https://github.com/RoboQing/MediaAgent/releases/latest)

## Choose two folders

The **source folder** holds the original files. Choose the folder your downloader saves to, or a folder you fill yourself. You can add either kind under download folders in the web app.

The **library folder** holds your organized files. For example, after you organize `Dune.2021.mkv`, both paths open the same video.

```text
downloads/                     Source folder
└── Dune.2021.mkv               Original name and location

media/                         Library folder
├── Movies/
│   └── Dune (2021)/
│       └── Dune (2021).mkv     Link to the original video
└── TV/
```

Give each library a type, movie or TV. Keep one default library for each type, even if one stays empty. You can add a second movie library called Animation. In Plex, Emby or Jellyfin, add the matching folder as the same type.

Keep the source and library folders separate. The desktop app defaults to copying. The server defaults to symbolic links, which depend on the originals. Use hard links on a shared mount or copy across disks. Moves require individual review. Rename files already in the library in place. [Choose a method](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/placement.en.md)

## Decide what runs automatically

In **Settings → Automation**, make two choices.

1. **When should a job start?** To pick each download yourself, turn off automatic organization of completed downloads and select a torrent in Downloads. Turning it on also checks earlier completed downloads. For files you add yourself, enable folder scanning separately.
2. **When may it write to the library?** Choose **Manual review** to inspect each plan first. With **Automatic**, clear matches can go straight into the library. In either mode, you can correct titles, episodes and subtitle pairings in one draft. Check the destinations, then confirm and organize.

MediaAgent starts with filenames and checks titles and episodes against TMDB. When a collection has inconsistent names, a configured AI model can look at the files together. MediaAgent checks its suggestions and asks you about uncertain matches. Saving a correction alone lets you return later, even on an automatic job.

![Source files and their destinations in a preview of Dune](docs/images/guide-en/11-approved.png)

**Start with one movie.** Turn off automatic processing of completed downloads. Choose **Preview only** during setup or under Advanced later. Create a job for one movie in Downloads and inspect its destinations in the history. Once everything looks right, you can choose to organize just that job. [Follow the illustrated guide](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-run.en.md)

**Files already on your computer?** Open **Downloads → Choose files from a source folder**. Select your source, click **Scan files** and choose videos, then subtitles in the same folder. Use **Preview only** to check destinations or **Create review task** to approve them before organizing.

## Skip extras or connect your own catalog

Enable **Behind the Scenes** under **Settings → System → Plugins** to skip matching folders in new jobs. You can also import shared rules or [write a plugin in one JSON file](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/plugins.en.md). Plugins supply rules and information. MediaAgent handles approvals and file operations.

## Install and connect

**Coming from v0.3.3 or earlier?** Keep your existing state directory intact. Start this version with a new, empty state directory and use the old version for earlier jobs and rollback records. [Try this version alongside your current setup](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.en.md#existing-installations)

Install the desktop app on Windows or Mac, or use Docker Compose on a Linux NAS or server. Prepare a writable library folder and a TMDB read token. The web setup guide also asks you to connect a chat model via an OpenAI-compatible API, Ollama or Anthropic.

To identify local movies and series, connect TMDB under **Settings → Media server and metadata**. Without a chat model, choose **Continue later** and set up your two folders and file permissions from Settings. Use qBittorrent, Transmission or Deluge to pick up completed downloads. Connect Plex, Jellyfin or Emby to refresh a library and check that new videos appear. Use built-in TMDB support or tinyMediaManager (TMM) to add metadata and posters. [Connect your services](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/paths-and-mounts.en.md#connect-a-downloader-and-a-media-server)

- [Synology and Unraid](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/nas-docker.en.md)
- [Docker Compose deployment](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/deploy.en.md)
- [Open the web app and create an administrator](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/webui.en.md#create-an-administrator)
- [Use only the CLI](https://github.com/RoboQing/MediaAgent/blob/main/docs/getting-started/first-run-cli.en.md)
- [Release and upgrade notes in Chinese](https://github.com/RoboQing/MediaAgent/blob/main/CHANGELOG.md)

<details>
<summary>Start a freshly unpacked deployment bundle</summary>

For a new installation, run these commands in the extracted `MediaAgent` directory.

```sh
mkdir -p config state private
cp config.example.toml config/config.toml
cp .env.example .env
chmod 700 private
```

In `.env` set `MEDIAAGENT_STORAGE=/volume1/data` if your folders are `/volume1/data/downloads` and `/volume1/data/media`. MediaAgent mounts this entire folder read/write. Choose a folder dedicated to media. For an empty local trial, keep `./data` and run `mkdir -p data/downloads data/media`.

Set `MEDIAAGENT_UID` and `MEDIAAGENT_GID` to the user who can read the originals and write to the library. Substitute those numbers for `1000:1000` below.

```sh
sudo chown 1000:1000 config config/config.toml state private
docker compose up -d
docker compose logs web
```

On your LAN, open `http://NAS-IP:8080` and enter the setup code from the log to create an administrator. In the web app, choose `/data/downloads` as your source and `/data/media` as your library. Run CLI commands inside the container, for example `docker compose exec mediaagent mediaagent config check`.

</details>

## Get help

By default the web app follows your browser language and the CLI follows its operating environment. Set a shared language under **Settings → System** or run `mediaagent config set ui.language en`. This leaves the metadata language, filenames and pending plans unchanged.

- [The downloader has my files. Why can't MediaAgent find them?](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/troubleshooting.en.md#downloader)
- [How do I review a title, episode or destination?](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/automation-and-approval.en.md)
- [Why is the movie missing in Plex?](https://github.com/RoboQing/MediaAgent/blob/main/docs/guides/troubleshooting.en.md#tmm-and-plex)

Enter passwords and tokens in settings or private input fields. Chat messages are saved and sent to the model. If you use an AI assistant to help with deployment, ask it to read `AGENTS.en.md` in the bundle first. [Permissions and data protection](https://github.com/RoboQing/MediaAgent/blob/main/docs/concepts/security-model.en.md) · [Report a vulnerability privately](https://github.com/RoboQing/MediaAgent/blob/main/SECURITY.en.md)

## License

MediaAgent's own code is licensed under the Apache License 2.0. See [NOTICE](NOTICE) and [LICENSE](LICENSE). Integrated services and third-party software in the images have their own terms.
