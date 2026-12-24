# Initial configuration

[中文](first-configuration.md) · [User guide](../README.en.md)

After you [create an administrator](webui.en.md#create-an-administrator), the web app walks you through four steps. Connect any services you already use. For screenshots, follow [Organize your first movie](first-run.en.md).

## 1. Connect a model

Under the chat model setting, select an existing service or create one. Enter the service URL, model name and API key. You can leave the key blank for Ollama. Test the connection and select the model. Once it passes, continue manually or ask the AI to help. Review each suggested change. Put passwords and keys only in the private input fields. Chat messages go to the model.

## 2. Choose where organized files go

Select the **library folder** and check the libraries inside it. If you already use Plex, match its folders and types. For example, if the Plex movie library is `media/Movies`, choose `media`, select Movies and set the type to movie. Repeat for TV.

- For an empty folder the app suggests movie and TV libraries. You can have multiple libraries of each type. Keep one default for movies and one for TV.
- Start with the default symbolic links to keep seeding your files. For hard links, first check the [storage layout](deploy.en.md#recommended-storage-layout).
- Review the suggestions, then save and check the settings to create new folders. If a mount marker is missing, first check that the original disk is connected. [NAS mount instructions](../guides/nas-docker.en.md)

## 3. Select the originals and connect your services

Choose the **source folder**, called a download folder in the web app. You can organize both qBittorrent downloads and files you put there yourself.

| Service or folder | What to do |
|---|---|
| qBittorrent | Expand the downloader, enter your login details, then test and save. Check the detected folder and set it as a download folder |
| Folder you fill yourself | Choose it directly. Add more later in Settings → Libraries → Download folders and give them memorable names |
| TMDB | Enter your read access token and test it. Identification requires TMDB even when an AI model is connected |
| Plex | For playback in Plex, check the movie and TV sections, then save your library selection |
| tinyMediaManager (TMM) | Connect it if you want posters and metadata |

The downloader and MediaAgent may use different paths. Check that both can find the same downloaded video. [Check the path mappings](../guides/paths-and-mounts.en.md)

## 4. Choose when to organize

For your first run, turn off automatic organization of completed downloads. Choose **Preview only**, save and finish. Then [pick one movie to preview](first-run.en.md#review-your-first-plan).

After trying it, choose **Manual review** to check every plan or **Automatic** to handle exceptions only. When you're ready, enable automatic processing of completed downloads. This also checks past downloads. Enable scanning separately for folders you fill yourself. [Automation and approval](../guides/automation-and-approval.en.md)

## Configure from the CLI

Run these commands in the deployment container. Substitute your model ID, instance names and addresses. The CLI prompts for secrets.

```sh
mediaagent models presets
mediaagent models list --preset deepseek
mediaagent models add main --preset deepseek --model MODEL_ID
mediaagent config show
mediaagent config set library.path /data/media
# To try just one torrent, uncomment the next line.
# mediaagent config set automation.sync_downloads false
mediaagent services detect
mediaagent services add qbittorrent nas1 --url http://qbittorrent:8080
mediaagent services detect-paths qbittorrent.nas1 --folders
mediaagent services adopt-download-folder /data/downloads --instance nas1 --remote /downloads
mediaagent credentials set qbittorrent nas1 --field password
mediaagent config check
mediaagent call setup_status
```

Without a downloader, use `mediaagent services adopt-download-folder /data/downloads` to register the folder. After connecting Plex, run `mediaagent call list_plex_sections` and match section IDs by name. Run `mediaagent library list` to check your local library names. The next command saves Plex section assignments by library name. Substitute `revision` and `endpoint` from `mediaagent call list_plex_sections --json` for REVISION and ENDPOINT.

```sh
mediaagent call save_plex_libraries --args '{"sections":{"Movies":"1","TV":"2"},"expected_revision":"REVISION","endpoint":"ENDPOINT"}'
```

Existing `*_env` references keep working. Store only references in the configuration file. Keep credentials in the deployment environment or `private/`. MediaAgent tests replacements before switching and keeps the previous reference if a test fails. For proposals from chat, open the organization page to check changes, enter credentials privately and approve. Keep secrets out of the model's input. [Configuration and rollback](../concepts/configuration.en.md)

Starting containers, mounting folders, finding the setup code and resetting a forgotten password all happen outside the web app. The deployment administrator also sets optional Codex, Claude Code and DSH keys in `.env`. [AI backends and harnesses](../guides/ai-backends-and-harness.en.md)

Next, [organize your first movie](first-run.en.md).
