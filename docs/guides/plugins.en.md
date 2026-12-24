# Make MediaAgent fit your library

[中文](plugins.md) · [User guide](../README.en.md)

You can organize movies and series with the defaults. Open **Settings → System → Plugins** when you want to share rules across machines or connect your own authorized catalog.

## Try skipping behind-the-scenes clips

1. Enable the bundled **Behind the Scenes** plugin. It matches folders named `Behind the Scenes`.
2. Try a source folder in the ignore rules under automation settings. Check a feature and an extra. Personal rules run first, then enabled plugins in order. The first match wins.
3. A new job records why it skipped a file. The file stays in its source folder. If the rules would skip everything, you get a chance to review the batch. You can restore a skipped video during review.

Disabling a plugin affects new jobs. For a video skipped in a pending job, choose **Undo skip** in the file list and check the title and destination. If all videos were skipped, review them individually. For a preview, you can also regenerate the plan with current settings. It stays a preview. [Review and automatic execution](automation-and-approval.en.md)

## Install a plugin someone shared

A plugin is a small JSON file. It can specify files to skip or describe how to read resources from a service you choose. Check the author, plugin ID and rules before installing it.

1. Expand **Add or update a plugin**, choose a file or paste its contents, then select **Preview plugin**. Preview makes no service requests.
2. Check the folder names, filename suffixes or paths for searches and item details. Select **Confirm installation**. Verify your administrator identity if prompted.
3. The plugin starts disabled. Enable it once you understand what it will do. If someone else changed the settings, refresh them and preview again.

**Update, disable or remove** a plugin on the same page. An update must keep the ID and kind and increase the version. Enable the plugin again after updating it. Disabling keeps the manifest. Removing a plugin also disables it. To return to an earlier version, review and undo the change in settings history. Bundled plugins can be disabled and receive updates with the app.

The [release assets](https://github.com/RoboQing/MediaAgent/releases/latest) include both bundled JSON files with independent version numbers. Compare a downloaded file against its matching `.sha256` file. The preview digest covers parsed content and ignores indentation and line breaks. Checksums verify content. Always check who supplied it.

## Write an ignore plugin

Paste this into **Plugin manifest (JSON)**. It skips videos in a `Making of` folder and files such as `Film-interview.mkv`, keeping `Film.mkv`.

```json
{
  "api": 1,
  "id": "home.extras",
  "name": "Home video extras",
  "version": "1.0.0",
  "kind": "ignore",
  "contributes": {
    "rules": [
      {"kind": "folder", "value": "Making of"},
      {"kind": "suffix", "value": "-interview"}
    ]
  }
}
```

- `folder` matches the complete folder name. `suffix` matches the end of the filename without its extension. Both ignore case. Include 1 to 32 rules. They apply to all sources. For a single source, use personal ignore rules.
- Give your plugin a unique ID such as `family.interviews`. Use two to four dot-separated parts. Start each with a lowercase letter. You can include digits and hyphens. The `mediaagent.` prefix is reserved.
- Save the file as UTF-8 with a `.json` extension. The limits are 16 KiB per file and 24 custom plugins. Share only the JSON file. Keep your settings, tokens and media lists private. [Download the example](../../examples/plugins/custom-ignore.json)

## Connect a catalog you control

The bundled **MediaAgent Catalog** uses the [default authorized download API](authorized-downloads.en.md). Searches require a configured service. For a different service, start with the [custom catalog example](../../examples/plugins/custom-catalog.json) and change the paths and fields to match your service.

| Field | What the example does |
|---|---|
| `search` | Calls `GET /v1/find?term=Film&count=5` under the configured base address and reads the `results` array |
| `item` | Checks details with `GET /v1/detail?resource_id=a1`. To put the ID in the path, use `{"path":"/items/{id}"}` instead |
| `fields` | Reads `resource_id`, `name`, `bytes`, `resolution` and `uri` as the resource ID, title, size, quality and download link |

Routes must use fixed path segments on the configured service. An administrator supplies the service address and credentials separately under **Configure resource service**. **Test the connection after switching catalogs.** Only one catalog can be active. After disabling or removing it, choose a replacement yourself. Search again and review any pending download proposals after switching.

Plugin API 1 accepts these two declarative formats. It runs no local plugin scripts. Custom logic can run on a service you maintain. Its detail response must explicitly include the boolean `authorized: true`. MediaAgent still checks the download policy, size, identifier, permissions and destination. Plugins cannot grant approval, change credentials or operate directly on files.

<details>
<summary>Install the same manifest from the command line</summary>

```sh
mediaagent plugins preview custom-ignore.json
mediaagent plugins install custom-ignore.json --digest DIGEST --revision REVISION
mediaagent plugins list
mediaagent plugins enable home.extras --revision NEW_REVISION
```

Replace `DIGEST` and `REVISION` with the preview's `digest` and `revision`. Use the latest `revision` after installation when enabling a plugin. For an update, preview the file again and use `update` in place of `install`. Review again if the file or settings change.

To recalculate an entire pending plan with the current rules, run `mediaagent jobs replan JOB_ID --plan PLAN_ID` using the job ID and the original plan ID.

</details>
