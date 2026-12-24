# Choose how to organize files and write metadata

[中文](placement.md) · [User guide](../README.en.md)

## Where should the original stay?

Keep downloads in the source folder while seeding. Open **Settings → Libraries**, check the available methods, then grant permission for the selected action in automation settings.

| Goal | Choose | What to expect |
|---|---|---|
| Keep seeding and play the library file independently | Hard link | Both folders must share a filesystem and a writable mount. Deleting the source name leaves the library entry intact. Editing the video changes both |
| Keep the original without a second copy | Symbolic link | The server must be able to read the source. Moving or deleting it breaks the link |
| Keep two independent files or use a separate disk | Copy | Allow space for a second file. The copy is checked before it appears at its final path |
| Keep just the library file | Move | Only for local files you manage yourself. Review each task individually before the original is removed |

MediaAgent blocks moves from mapped download folders and files with other hard links. If a hard link is unavailable, check the reason and choose a different method yourself.

**Start with one film.** Use a dry run to check video and subtitle paths. Start a new task with manual review when ready. Check both paths carefully. Approval executes the plan. Even with automatic execution enabled, moves require individual approval.

## Files already in your library

Open **Library → Rename in place** and enter the path inside the library and a new filename. For example, rename `Movies/Example/01.mkv` to `Example (2024).mkv`. Keep the same folder and extension. Leave the library out of the source list.

- List each subtitle, NFO and image you want to rename. Unlisted files stay where they are.
- Review every change. Two files can swap names. If a file changes or a name becomes occupied, preview again.
- Find the undo action in the audit history after reopening the page. In-place renames do not trigger recognition or metadata writes.

## Posters and descriptions

Choose a writer in **Settings → Media server and metadata**.

- **Built-in TMDB** uses your TMDB connection. Grant permission to write metadata. Choose an organized video and select **Preview metadata and posters**. Confirming writes the listed files.
- **tinyMediaManager (TMM)** uses a connected TMM instance and skips metadata if none is configured. Existing installations retain this behavior.
- **Off** leaves metadata to your player.

Movies get a movie NFO. TV shows get show and episode metadata with one shared poster. Existing hand-made descriptions and artwork are preserved. If a title conflicts, information is missing or a poster fails to download, check TMDB, the network and existing files. You can skip the step and continue to the media server refresh.

## Undo a task

Open its history entry and review the files first. Undoing a copy removes only unchanged copies belonging to the task. Undoing a move restores the original path. Artwork, hand-edited files and complete metadata may remain in the library.

If a drive goes offline, a name is occupied or ownership is unclear, keep the files in place. Reconnect the original drive and check both locations before resuming the original plan or previewing undo again. Leave temporary files alone during recovery.

## Command line

Here `nas` is a configured source name. Check the available methods before enabling copies and built-in metadata.

```sh
mediaagent placement-options --root nas --path Example.mkv
mediaagent config set library.link_mode copy
mediaagent config set permissions.copy_files true
mediaagent config set library.metadata builtin
mediaagent config set permissions.scrape_metadata true
```

After [organizing a film from the CLI](../getting-started/first-run-cli.en.md), preview the metadata. Substitute the returned `item` and `digest` in the second command. For in-place renames, enable `permissions.organize_in_place` first. Repeat the exact list with the digest from its preview.

```sh
mediaagent metadata
mediaagent metadata --item 'Movies/Example/Example.mkv' --digest DIGEST
mediaagent rename --file 'Movies/Example/01.mkv' 'Example.mkv'
mediaagent rename --file 'Movies/Example/01.mkv' 'Example.mkv' --digest DIGEST
```

Moving requires `permissions.move_files`. Review the paths and current plan ID with `mediaagent jobs show JOB_ID`. Approve with `mediaagent jobs resume JOB_ID --approve --plan PLAN_ID`. For undo, run `mediaagent rollback PLAN_ID` to inspect the list, then repeat with `--digest DIGEST`.
