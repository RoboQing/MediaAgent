# Organize videos on your computer

[中文](desktop.md) · [User guide](../README.en.md)

Choose the desktop app for videos stored on your computer or a drive it can access. Docker, downloaders and media servers are optional.

## Choose a package

Download the file for your computer from [GitHub Releases](https://github.com/RoboQing/MediaAgent/releases/latest). Each installer has a matching `.sha256` checksum file.

| Computer | Filename ending | Installation |
|---|---|---|
| Windows x64 | `windows-x64-setup.exe` | Run the installer for your account |
| Apple silicon Mac | `macos-arm64.dmg` | Open the disk image and drag MediaAgent to Applications |
| Intel Mac | `macos-x64.dmg` | Follow the same Mac steps |

These packages lack a publisher certificate. Mac builds have not been notarized by Apple. Your system may block startup. Check the source and checksum before installing. Stop if you cannot verify the source. The [NAS version](deploy.en.md) is also available.

## First launch

1. Start MediaAgent. Open its icon in the Windows notification area or Mac menu bar and note the setup code. Select **Open MediaAgent** if the browser did not open automatically.
2. Create the administrator account using the code. The web app listens on this computer only. If the usual port is busy, use the tray to open the current local address.
3. Connect TMDB to identify titles, years and episodes. Without a chat model, select **Continue later**. Open TMDB under **Settings → Media server and metadata**, enter the read access token and test the connection to save it.
4. Choose two separate folders under library settings. Add the folder with your originals as a download folder, your source. Select the library folder for organized files, with a movie library and a TV library inside.
5. New installations default to copying. Under **Advanced → Allowed actions** in automation settings, enable **Copy videos and subtitles to the library**. For copies only, choose **No scraping** in media settings. For posters and details, keep **Built-in TMDB** and allow metadata writes.
6. Open **Downloads → Choose files from a source folder**. Select your source and click **Scan files**. Select one movie and its subtitles. Preview the paths first. When ready, switch the preview to a live job or create a job for review and approve its destinations. Check the original and its copy. [Preview metadata and undo](../guides/placement.en.md)

## Quit, upgrade and back up

Closing the browser leaves tasks running. Starting MediaAgent again reopens the same app. To stop it, choose **Quit** from the tray and wait for it to exit before disconnecting any drives.

| System | Default data folder |
|---|---|
| Windows | `%LOCALAPPDATA%\MediaAgent` |
| macOS | `~/Library/Application Support/MediaAgent` |

Quit and back up the entire data folder before installing an update. Keep it private. It contains settings, administrator and task records, and service credentials. Uninstalling the app leaves the profile and videos in place. To use the CLI with this profile, specify its `config.toml` and set `MEDIAAGENT_SECRET_DIR` to its `secrets` subfolder.

The desktop app listens only on this computer. The HTTPS reverse proxy option is locked. Avoid reusing a NAS profile that requires a proxy or server certificate. If an older proxy setting prevents startup, back up your data folder and run `mediaagent config unset web.https_reverse_proxy` against that profile with the CLI.
