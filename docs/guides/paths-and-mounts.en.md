# Paths and mounts

[中文](paths-and-mounts.md) · [User guide](../README.en.md)

## Choose two folders

Find your originals in the **source folder** on your NAS. The **library folder** holds the organized movie and TV libraries. Keep these folders separate. Use the download location or a folder you fill yourself as a source.

For example, qBittorrent may see `/downloads/Dune.2021.mkv` where MediaAgent sees `/volume1/downloads/Dune.2021.mkv`. If they are the same file, map the two paths in **Settings → Downloaders**. Leave the file where it is.

| Symptom | First check |
|---|---|
| MediaAgent can't find a completed download | [Check the qBittorrent save path](#detect-qbittorrent-path-mappings) |
| A title is organized but missing from Plex | [Check the library folder visible to Plex](#detect-the-plex-library-root) |
| Plex lists a movie but can't play it | For symbolic links the playback server also needs access to the source. Check the mounts below |
| The hard link check fails | [Mount the common parent once](../getting-started/deploy.en.md#recommended-storage-layout) |

## Connect a downloader and a media server

Skip the downloader if you add files yourself. Skip the media server if you prefer to run your own scans.

| Service | What to prepare | What you can do |
|---|---|---|
| qBittorrent | Web UI address and login | Pick up completed files, filter by category and tags, submit authorized downloads |
| Transmission | Web address, usually port 9091. Enter both username and password or choose anonymous access | Read selected files from completed downloads |
| Deluge | Web address, usually port 8112, and Web password. Connect to the daemon in Deluge Web first | Read selected files from completed downloads |
| Plex | Server address and token | Refresh a library and check for new videos |
| Jellyfin or Emby | Server address, usually port 8096, and API key | Refresh a library and check for new videos |

1. In **Settings → Downloaders**, give each connection its own name. Let one video finish, detect its location and check the name, size and source folder. Transmission and Deluge cannot filter by category or tag. Tasks that depend on these filters cannot proceed automatically.
2. In **Settings → Media server and metadata**, choose one server. Under **Libraries**, match each library by type. An empty library has no path samples. Scan one existing title first.
3. Organize one video. Check its final path and indexing result in the task. If the player lists the title but cannot open it, check that the server can read that path.

Unlink the old libraries before changing servers, then enter a new key and select the matching libraries. In Docker, `localhost` points to the container itself.

For the CLI, use your addresses and enter secrets at the prompt. Add `--anonymous` only if your Transmission service allows it.

```sh
mediaagent services add transmission home --url http://transmission:9091
mediaagent services detect-paths downloader.home --folders
mediaagent services add jellyfin default --url http://jellyfin:8096
mediaagent services detect-paths server --sections
```

## Basic layout

- Prefer a single volume and parent folder with matching paths in every service. See [Recommended storage layout](../getting-started/deploy.en.md#recommended-storage-layout). For separate volumes, use symbolic links and check each service's paths.
- **Symbolic links** point to videos in the source folder. Every program following them needs access to the source and library folders with the same relative layout MediaAgent sees. Sources can be read-only. The library folder needs write access. Moving or deleting an original breaks its link.
- **Hard links** require the same filesystem. Bind the common parent once with write access for MediaAgent. The player only needs to read the library files.
- After reconnecting storage, for example after a NAS reboot or a dropped SMB connection, check what each service sees and restart containers as needed. A missing mount marker pauses affected operations.

## Map just the downloader

If all services see identical paths or only qBittorrent uses a different path, set `mappings` under `[qbittorrent.INSTANCE]`.

```toml
mappings = [{ remote = "/downloads", source = "nas1" }]
```

Here `remote` is the save path prefix reported by qBittorrent and `source` is the source ID from `[sources]`. If Plex sees the library at a different location, set `visible_root` under `[plex]`. To limit TMM updates to specific folders, [verify TMM paths](#verify-tmm-paths).

## Detect qBittorrent path mappings

In **Settings → Downloaders**, expand the advanced manual mapping options for the qBittorrent instance and run automatic path detection. Setup also runs detection after you add and verify a downloader. To check suggestions from the CLI, run this command.

```sh
mediaagent services detect-paths qbittorrent.nas1
```

Detection examines up to 50 recent completed torrents and the first 30 entries in each. It compares paths and sizes against the source folders. Each suggestion shows example paths from both sides. A trusted match requires at least three distinct videos. Videos smaller than 1 MiB and files with sample markers in their paths don't count towards this threshold.

Review the examples, select the suggestions to fill the table and save. To enter a mapping manually, enter one downloader path prefix per row and choose its source. In the CLI, add `--apply` to save trusted, conflict-free suggestions only. To replace a suspect mapping or let a longer prefix reroute existing files, check the affected paths first, then add `--replace-suspect`.

- **Conflicts.** A path may match multiple sources or overlap another prefix. Check mounts against the examples, then enter the correct mapping manually. Older duplicate prefixes remain readable. Merge duplicate rows before saving.
- **No matches.** Check that there is a completed download and MediaAgent can read it in the source folder. Run detection again or enter the mapping manually.
- **Incomplete results.** Sample limits, timeouts or unreadable sources can leave only partial results. Check mounts and read permissions, then retry. If the sample limit still applies, inspect the remaining paths yourself.

## Detect the Plex library root

In **Settings → Libraries**, check the Plex section for each library. Then run Plex library path detection in the Media server and metadata settings or use the CLI.

```sh
mediaagent services detect-paths plex
```

MediaAgent reads up to two pages per section with up to 100 entries each and checks up to 400 files across two sections. For each Plex path it tries relative suffixes from longest to shortest, keeping at least one directory and the filename. If Plex lists `/video/Classics/Spring/Movie.mkv` and the library has `Classics/Spring/Movie.mkv` with the same size, the inferred prefix is `/video`.

When all matched files point to one prefix, both interfaces show how many files matched. Adopt the detected result and save, or use `--apply`. If you change the Plex address or token, save the new connection before reviewing detection results. Clear `plex.visible_root` if both paths are the same. Each organization job checks whether Plex indexed the files in that job.

If multiple prefixes appear, compare the sample files with your mounts. For an empty section, first organize one title and wait for Plex to index it. For an existing section with no matches, check paths and sizes. Detection ignores symbolic links outside the library root, so you may need to specify the root manually. A timeout or a read limit reached without matches produces incomplete results. Check the sections, connection and local mounts before retrying or enter the root in connection settings. Detection checks selected sections and those matched by folder, and can run with a single configured section.

## Verify TMM paths

In **Settings → Media server and metadata**, start the scrape test on the tinyMediaManager card and review the scope in the confirmation dialog. **This test may write metadata files and artwork.** By default TMM updates all data sources for the relevant type and fills in missing metadata. Selecting a video chooses the file used to check the result. The test needs an HTTP connection and permission to scrape metadata.

To limit updates to newly added folders, expand the advanced option for scraping only new folders. Enter the paths of TMM's movie and TV data sources and confirm them. Verification runs an actual scrape test. Once the paths are confirmed, later jobs can update by folder. To verify saved paths from the CLI, use `mediaagent services confirm-tmm-path`.

```sh
mediaagent services test-scrape
```

By default, the test selects an organized video missing a matching NFO. Organize one title first if there are no candidates. Wait for any job using the folder to finish. From the CLI, specify a video with `--item 'RELATIVE_VIDEO_PATH'`. A new or updated matching NFO confirms that the path works. If the selected video's existing NFO stays unchanged, the result is inconclusive. Try a video without an NFO.

If every submitted target lacks a matching NFO, job details and `mediaagent jobs status JOB_ID` suggest checking paths. HTTP mode shows up to five submitted folders. Compare them with the TMM data sources, correct `tmm.visible_root` or the TMM PathSpace view and run `mediaagent jobs resume JOB_ID`. If only some entries lack an NFO, check those matches and scraping results first.

## Collect Docker mount evidence

For complex setups, collect mount records on a Docker host where you have permission.

```sh
mediaagent collect-mounts nas mediaagent=mediaagent qbit.nas=qbittorrent plex=plex
```

The first argument is a storage ID. Each subsequent argument is `SERVICE=CONTAINER`. The example names MediaAgent, the qBittorrent instance `nas` and Plex. Use `qbit.INSTANCE` for qBittorrent. The command uses `docker inspect` to read only the mount list. It excludes configuration, state, credentials and certificate mounts and leaves container environment variables alone. Run it on the host. The MediaAgent container needs no Docker socket mount.

Each record has four fields.

| Field | Meaning |
|---|---|
| `service` | Service name such as `mediaagent`, `qbit.nas`, `plex` or `tmm` |
| `storage` | Storage ID. Reuse one only for the same physical storage directory |
| `physical` | Actual path on the storage |
| `visible` | Path the service sees |

## SMB, UNC and host processes

For host processes and remote TMM installations, `collect-mounts` cannot obtain the mount details. Supply the visible path manually. Here TMM connects to a NAS library over SMB.

```json
{"service": "tmm", "storage": "nas", "physical": "/srv/media/library", "visible": "\\\\nas\\Documents\\link_plex"}
```

The physical path is `/srv/media/library`. TMM sees `\\nas\Documents\link_plex`.

## Submit evidence

Submit the list of records as a settings proposal. Review the proposal before approving.

```sh
mediaagent call propose_service --args '{"kind":"mounts","name":"default","settings":{"mounts":[{"service":"tmm","storage":"nas","physical":"/srv/media/library","visible":"\\\\nas\\Documents\\link_plex"}]}}'
mediaagent call approve_setup --args '{"proposal_id":"PROPOSAL_ID"}'
```

You can also put the records in `config.toml` under `[[path_evidence.mounts]]`.

```toml
[[path_evidence.mounts]]
service = "tmm"
storage = "nas"
physical = "/srv/media/library"
visible = '\\nas\Documents\link_plex'
```

Approved mount proposals take precedence over `path_evidence` in the configuration file.

## Check paths

```sh
mediaagent call inspect_paths
```

The result includes each root's actual path in MediaAgent, its mount ID and filesystem, each service's candidate paths, hard link availability from each source to the library and whether symbolic links resolve for other services.

Runtime `sync` requires `mappings` under `[qbittorrent.INSTANCE]` or a `qbit.INSTANCE` view under `[pathspace]`. If the view exists, MediaAgent uses it first. Otherwise it uses the longest matching prefix in `mappings`. Mount evidence alone does not enable sync for an instance.

To verify inferred paths against a torrent, use its hash.

```sh
mediaagent call inspect_qbit_paths --args '{"instance":"nas","torrent_hash":"HASH"}'
```

The `inspect_qbit_paths` tool gets candidates from `inspect_paths`. It needs a PathSpace view or mount evidence linking the MediaAgent source root to `qbit.INSTANCE`. It selects completed files among the first 30 torrent entries and compares local file sizes at the candidate paths, stopping after three matches. Standalone `mappings` support sync without producing these candidates, so `candidates: []` alone cannot tell you whether sync works.

## Check a sample file from Plex or TMM

To verify that a candidate path opens the same file, collect a sample in the actual runtime environment of Plex or TMM.

```sh
mediaagent path-sample /plex/absolute/path/video.mkv
```

You only need the `mediaagent` command in that environment. No configuration file is needed. It hashes the first and last 8 KiB and returns a receipt with `path`, `size` and `sample_sha256`. Pass this receipt to MediaAgent for comparison.

```sh
mediaagent call verify_path_sample --args '{"root":"library","file":"relative/library/path.mkv","consumer":"plex","receipt":{"path":"...","size":123,"sample_sha256":"..."}}'
```

A successful check appears on the corresponding candidate in `inspect_paths`. To check a symbolic link, sample the link path as that service sees it.

## Hard links

The error `hardlink_cross_mount` means the preflight check found different mount IDs or the filesystem returned `EXDEV`. Separate container binds prevent hard links between downloads and the library even on one NAS volume. Mount the common parent once with write access, for example `/volume1/data:/data`. Check that both folders use the same filesystem and, for Btrfs, the same subvolume. You can also choose `link_mode = "symlink"` under `[library]`. MediaAgent still limits media writes to the library folder. [Recommended storage layout](../getting-started/deploy.en.md#recommended-storage-layout)

The `mediaagent config check` command and the services step of guided setup check the source root mounts. Organization and conversion plans check the actual source files and destination folders. Existing hard links verified as the same file can be reused. When the container cannot read mount details, MediaAgent reports cross-mount errors at link creation.

## PathSpace

To describe all storage and service views in one place, use `[pathspace]` in place of `[sources]` and the `[library]` path. See the [configuration reference](../reference/configuration.en.md#pathspace). If both forms are present and disagree, loading fails with `configuration`.
