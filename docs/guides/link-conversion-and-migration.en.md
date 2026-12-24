# Convert links in an existing library

[中文](link-conversion-and-migration.md) · [User guide](../README.en.md)

If you built a library with hard links from your download folders, convert them to symbolic links in small batches. You can also convert symbolic links to hard links. The library paths stay the same, so Plex and TMM can keep their existing matches.

## How conversion works

- **Hard link to symbolic link** (`--to symlink`, the default). MediaAgent scans the source folders for a file sharing the library file's device number and inode. It atomically replaces the library entry in the same directory with a symbolic link to that source.
- **Symbolic link to hard link** (`--to hardlink`). MediaAgent atomically replaces the symbolic link in the library with a hard link to its target. Both folders must share a writable mount. See [Hard links](paths-and-mounts.en.md#hard-links).

The originals stay unchanged at their existing locations. The plan lists entries it cannot convert under `skipped`.

| Reason | Meaning |
|---|---|
| `existing_symlink` | Already a symbolic link |
| `not_shared` | Link count is one, so there is no corresponding hard-linked source |
| `inode_unavailable` | The filesystem did not supply a usable inode |
| `no_source` | No file in a source folder shares the inode |
| `ambiguous_source` | Multiple source files share the inode and the source is uncertain |

## Permissions and approval

In **Settings → Automation → Advanced → Allowed actions**, permit changing existing link types and confirm the administrator password. Alternatively, run `mediaagent config set permissions.migrate_links true`. Conversion requires manual approval.

In **Library**, search for entries, check their links, choose the targets and conversion direction and generate a plan. Review each source, destination and link type. Validate the plan before confirming. You can also preview rollback and undo a conversion. The corresponding CLI commands are `mediaagent call library_search`, `mediaagent check`, `mediaagent migrate`, `mediaagent validate PLAN_ID` and `mediaagent apply PLAN_ID`.

## Prepare for rollback first

After converting hard links to symbolic links, `rollback` needs the original sources to recreate the hard links. Before converting, give MediaAgent a **single writable mount** containing both the sources and the library, for example by binding their common parent. Separate bind mounts cause a cross-mount error (`EXDEV`) during rollback even on one NAS volume.

## Convert in batches

1. **Back up your data.** Back up Plex, TMM and the media files. Record the Plex IDs, matches and playback progress of the sample entries. Pause automatic scans, trash emptying, renaming and anything that can move or delete the originals.
2. **Stop the background worker.** Run `docker compose stop mediaagent`. During migration, prefix individual commands with `docker compose run --rm --no-deps mediaagent`. Start with a small batch.

   ```sh
   docker compose run --rm --no-deps mediaagent migrate --to symlink --limit 20
   ```

   The `--limit` option controls batch size and defaults to 100. Repeat `--target RELATIVE_LIBRARY_PATH` to select specific entries. Inspect `items` and `skipped`. Regenerate the plan if you changed permissions.
3. **Apply the plan.** With `migrate_links` enabled, validate it and apply it.

   ```sh
   mediaagent validate PLAN_ID
   mediaagent apply PLAN_ID
   ```

4. **Verify and test rollback.** Run `mediaagent check` to list library symbolic links and their status (`ok` or `broken`). Page through results with `--limit` and `--offset`. Test access, subtitles, playback, transcoding and watch status with a Plex account. Preview rollback of this batch with `mediaagent rollback PLAN_ID`, check the entries and run `mediaagent rollback PLAN_ID --digest DIGEST`. Leave the originals in place. Verify library paths and sidecars and compare the device numbers and inodes of the restored links with their sources.
5. **Continue in batches.** Once the sample can be fully restored, generate fresh plans for each batch. Missing mount markers pause affected operations. Entries with missing or ambiguous sources, existing symbolic links or other problems stay as they were. Once you've verified everything, run `docker compose up -d` to restart background processing.

Keep the same relative layout of sources and library across Plex, TMM, the containers and the host. Recheck each service's view after reconnecting storage and restart containers as needed.

## Propose a conversion through a harness

In a goal session an AI harness can propose a conversion for specific entries with `goal_propose_conversion`. This creates a plan only. Approve that exact proposal with `mediaagent goals approve GOAL_ID PROPOSAL_ID` before it can run. For a preview goal, approval performs validation only. See [AI backends and harnesses](ai-backends-and-harness.en.md).
