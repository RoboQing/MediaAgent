# Subtitles

[中文](subtitles.md) · [User guide](../README.en.md)

MediaAgent can find videos missing external Chinese subtitles and suggest subtitle files from your downloads or uploads. Review the plan to copy the standalone subtitles next to the videos.

Downloads and archives stay in place. MediaAgent preserves existing subtitles of the same name in the library.

## Add subtitles from the web app

1. In **Library → Subtitles**, select a video in the list of missing subtitles. The CLI equivalent is `mediaagent call subtitle_inventory`.
2. Upload subtitles or archives, or select **Find subtitles in source folder** for matches to the selected video. If a file is missing, choose **Browse all subtitles manually**. Return with **Show only matching subtitles**. Inspect the inputs, choose archive members and languages and generate a plan. The CLI steps below use `upload`, `discover_subtitles`, `inspect_subtitle_inputs` and `propose_subtitles`.
3. Review the videos, subtitle paths and conflicts, then confirm. With the CLI, check `mediaagent preview-subtitles PLAN_ID` and pass its digest as `expected_digest` to `apply_subtitle_plan`.

In **Library → Attachments**, upload or inspect staged files and references and remove selected attachments after confirmation. On the CLI, use `mediaagent list-uploads` for paths and identity digests, then `mediaagent discard-upload PATH IDENTITY` after review. Keep your own originals of any files you need long term.

## Find videos missing subtitles

```sh
mediaagent call subtitle_inventory --args '{"directory":"TV/Show (2024)"}'
```

The `subtitle_inventory` tool pages through **all videos** in the specified folder, or the entire library if omitted. On each page, keep records with a nonempty `missing_external` list. It contains the missing languages for that video, by default `zh-CN` and `zh-TW`. Set `languages` to check others. Page through results using `limit` (up to 100) and `offset`. Advance the offset by the number of records before filtering, even if a page has no videos missing subtitles.

A video may already have embedded subtitle tracks. Use `probe_subtitle_tracks` to check.

```sh
mediaagent call probe_subtitle_tracks --args '{"video":"TV/Show (2024)/Season 01/Show (2024) - S01E01.mkv"}'
```

This requires ffprobe, included in the image. A generic Chinese track tag cannot distinguish simplified from traditional Chinese. Check the track name as well.

## Prepare subtitle sources

Search a download folder for subtitle files and archives. Pass an existing, readable video's library-relative path as `video` to see candidates for that video. Omit it to browse all subtitles in the specified directory.

```sh
mediaagent call discover_subtitles --args '{"source":"nas1","video":"TV/Show (2024)/Season 01/Show (2024) - S01E01.mkv"}'
```

```sh
mediaagent call discover_subtitles --args '{"source":"nas1","directory":"Show subtitles"}'
```

Use `mediaagent upload FILE` for a local file, or supply a name and read from standard input. Staging accepts empty files and arbitrary extensions. Creating a subtitle plan still validates the inputs. To send a file from your host to the container, run this command.

```sh
docker compose exec -T mediaagent mediaagent upload subtitles.7z --stdin < subtitles.7z
```

The command returns `{"root": "uploads", "path": "..."}`. The web endpoint `POST /api/uploads?name=FILENAME` accepts the raw file body and returns the same reference. Uploads still use `subtitle-uploads` under the state directory. Previous references remain valid. Filenames must be a single printable path component of up to 255 UTF-8 bytes.

Give the references to chat or a harness, or inspect them yourself.

```sh
mediaagent call inspect_uploads --args '{"files":[{"root":"uploads","path":"path-from-upload"}]}'
```

The `inspect_uploads` tool detects types by content, lists archive members and gives an untrusted preview of up to 2 KiB for text and subtitles. The tool inspects archives without extracting them to disk. Upload references work for inspection and subtitle plans. Organizing videos requires references to configured source folders.

The deprecated `attach-subtitle` command accepts only nonempty `.ass`, `.ssa`, `.srt`, `.vtt`, `.zip` and `.7z` files. It returns the same reference format. On failure, standard error contains a deprecation notice followed by error JSON on the final line. Both commands return `upload_too_large` for per-file or total quota violations.

## Match subtitles in chat

Save uploaded or discovered references as a file list and pass them to chat.

```sh
mediaagent chat 'Match these subtitles to existing episodes' --files /config/state/refs.json
```

Chat can inspect several archives and propose a subtitle plan based on actual video paths in the library. It stops before copying files.

## Create a plan manually

You can also call the tools directly.

1. `inspect_subtitle_inputs` lists each input and its index, including individual members of archives.
2. `propose_subtitles` generates the plan. Each `mappings` entry looks like `{"input": 0, "member": "archive member name", "video": "library video path", "language": "zh-CN"}`.

```sh
mediaagent call propose_subtitles --args '{"files":[{"root":"uploads","path":"..."}],"mappings":[{"input":0,"member":"S01E01.sc.ass","video":"TV/Show (2024)/Season 01/Show (2024) - S01E01.mkv","language":"zh-CN"}]}'
```

The output uses the video's basename plus language and extension, for example `Show (2024) - S01E01.zh-CN.ass` and `Show (2024) - S01E01.zh-TW.ass`.

## Confirm and apply

Check the season, episode, language and release version first.

1. In **Settings → Automation**, allow copying additional subtitles to the library or run `mediaagent config set permissions.copy_subtitles true`.
2. Generate the plan after enabling permission. Changes to permissions or other relevant settings invalidate earlier plans.
3. Review the preview, then apply with the corresponding digest.

```sh
mediaagent call apply_subtitle_plan --args '{"plan_id":"PLAN_ID","expected_digest":"DIGEST"}'
```

Before copying, MediaAgent reads the subtitles and target videos again. A change to either since review aborts the operation. If the destination holds a subtitle of the same name with different content, the entire plan stops with `target_conflict` and leaves existing files in place. Identical content counts as already present.

An AI harness can also propose a subtitle plan with `goal_propose_subtitles` in a goal session. Approve it with `mediaagent goals approve GOAL_ID PROPOSAL_ID` before it runs.
