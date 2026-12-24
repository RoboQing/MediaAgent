# MediaAgent user guide

[中文](README.md) · [MediaAgent](../README.en.md)

Start with one downloaded movie. **Preview only** shows the proposed name and destination without changing your library.

[Install on Windows or Mac](getting-started/desktop.en.md) · [Choose NAS services](guides/nas-docker.en.md) · [Install on a NAS or server](getting-started/deploy.en.md) → [Open the web app](getting-started/webui.en.md#create-an-administrator) → [Organize your first movie](getting-started/first-run.en.md)

## Choose a language

The web app follows your browser and the CLI follows its environment. Use **Settings → System** or `mediaagent config set ui.language en` to choose one language for both. Use `mediaagent config unset ui.language` to restore automatic selection. Titles, filenames, past conversations and pending plans stay as they were. [Language settings](reference/configuration.en.md#ui)

## Choose your folders

| Folder | Example | Where to select it |
|---|---|---|
| Source folder with the originals | `/volume1/downloads` | Add a download folder in the library settings. For a downloader, choose the folder holding the videos |
| Library folder with the results | `/volume1/media` | Pick the parent folder during setup, then select its subfolders. You can add libraries in settings later |

The folders can share a drive. Keep them separate so a later scan cannot pick up the organized files as new downloads. [Recommended storage layout](getting-started/deploy.en.md#recommended-storage-layout)

Each library holds movies or TV shows. Choose one default for each type. If you only watch movies, the TV library can stay empty.

| Subfolder | MediaAgent type | Folder and type in Plex, Emby or Jellyfin |
|---|---|---|
| Movies | Movie | `media/Movies`, movie |
| TV | TV | `media/TV`, TV |
| Anime | TV | `media/Anime`, TV |

If TV is the default, new series normally go there. Select Anime as an alternative destination in a job to route a show there. The name alone does not classify a series.

Connect one **Plex, Jellyfin or Emby** server. Match movie libraries to movies and TV libraries to shows so MediaAgent can refresh them and check that new videos appear. [Check paths](guides/paths-and-mounts.en.md)

## Keep or move the originals?

Use links to keep seeding. Copy across disks, or review each move if you only want a library copy of a local file. For videos and sidecars already in the library, choose **Rename in place**.

Choose **Built-in TMDB** to add descriptions and posters. [Choose a method, preview metadata and undo](guides/placement.en.md)

## Pick a movie from your computer

Open **Downloads → Choose files from a source folder**, select a folder and click **Scan files**. Select the video first, then its subtitles in the same folder. **Preview only** leaves your library untouched. For a live run, select **Create review task** and **View organization task** to review the destinations before approving. Scheduled scanning is optional.

## Choose how much to automate

| What you want | What to choose in Settings → Automation |
|---|---|
| See where one movie would go | Turn off automatic processing of completed downloads. Under Advanced select **Preview only**, then choose one item in Downloads |
| Review each completed download before it goes into the library | Enable automatic processing and choose **Manual review** |
| Organize confident matches and ask about problems | Enable automatic processing and choose **Automatic** |
| Put files into a source folder yourself | Select folders to scan under Advanced and choose a mode above |

**Turning on download processing also checks earlier completed downloads.** Let the downloader decide when its files are complete. Reserve scanning for folders you fill yourself. [Automation and exceptions](guides/automation-and-approval.en.md)

With **Preview only**, the job ends and the plan remains in the history. With **Manual review**, the job waits for your decision and keeps other jobs from taking the same sources.

## Respond to a pending item

- **Check a match.** Open the correction dialog and compare the year or episode number. If you change an episode, check which subtitles follow it. [Dune walkthrough](getting-started/first-run.en.md#review-your-first-plan)
- **Review a plan.** Check video and subtitle destinations. Confirm and organize when ready, or save the corrections for later. [Edits, skips and conflicts](guides/automation-and-approval.en.md#what-to-review)
- **Missing artwork or a movie.** Check placement first, then [TMM and Plex](guides/troubleshooting.en.md#tmm-and-plex).
- **Other problems.** [Troubleshoot by symptom](guides/troubleshooting.en.md) or [check the job step](concepts/jobs.en.md).

## Share ignore rules across machines

Put folder names and filename suffixes in a JSON file and preview it under **Settings → System → Plugins** on each machine. To try it first, enable the bundled **Behind the Scenes** plugin. [Try plugins, share rules or connect a catalog](guides/plugins.en.md)

## Explore the guide

- **Your preferences** · [Skip extras](guides/automation-and-approval.en.md#keep-just-the-main-feature) · [Remember a season](guides/automation-and-approval.en.md#use-a-correction-for-the-next-episode) · [Route animated movies](guides/automation-and-approval.en.md#give-animated-movies-their-own-library) · [Add resolution to filenames](guides/automation-and-approval.en.md#include-resolution-in-a-filename)

- **Setup** · [Synology and Unraid](guides/nas-docker.en.md) · [First configuration](getting-started/first-configuration.en.md) · [Web navigation](getting-started/webui.en.md#navigation) · [Release notes in Chinese](../CHANGELOG.md)
- **Existing files** · [Subtitles](guides/subtitles.en.md) · [Convert links and migrate a library](guides/link-conversion-and-migration.en.md) · [Authorized downloads](guides/authorized-downloads.en.md)
- **AI and access** · [Identification and verification](concepts/recognition.en.md) · [Models, chat and external assistants](guides/ai-backends-and-harness.en.md) · [Security model](concepts/security-model.en.md) · [Operator handbook for AI assistants](agents/AGENTS.en.md)
- **CLI** · [Preview, apply and undo](getting-started/first-run-cli.en.md) · [Web and CLI equivalents](getting-started/webui.en.md#web-and-cli-equivalents) · [Configuration and history](concepts/configuration.en.md)
- **Reference** · [Commands](reference/cli.en.md) · [Settings](reference/configuration.en.md) · [MCP tools](reference/capabilities.en.md) · [Error codes](reference/error-codes.en.md)
