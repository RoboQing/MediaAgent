# Organize your first movie

[中文](first-run.md) · [User guide](../README.en.md)

We'll use a completed qBittorrent download of *Dune* to see the proposed result before writing to the library.

```text
downloads/Dune.2021.mkv  →  Movies/Dune (2021)/Dune (2021).mkv
```

On the left is the original file in your **source folder**. On the right is the proposed location inside your **library folder**. After you organize it, both paths open the same video and you can keep seeding.

[Install MediaAgent](deploy.en.md) first. If setup is already complete, [pick a movie](#review-your-first-plan). To stay in the terminal, see [Preview, apply and undo from the CLI](first-run-cli.en.md).

## Create an administrator

From the deployment directory, start both the background service that handles jobs and the web app.

```sh
docker compose up -d mediaagent web
```

Open the NAS web address on your LAN. Enter an administrator name and a password with at least 10 characters. Find the one-time setup code in the latest startup log from the web container, enter it and create the administrator. If you see a login form, sign in with an existing administrator account. [Startup and setup code](webui.en.md#create-an-administrator)

![Administrator form with the one-time setup code hidden](../images/guide-en/01-admin.png)

## First-time setup

### 1. Model

For a new model, enter the service URL, model name and API key. You can leave the key blank for Ollama. If you already have a model service, select it. Test and use the model. Wait for the step to show that it is ready, then continue.

![Three model connection fields and the test button](../images/guide-en/02-model.png)

After the model passes the test, you can ask the AI to help with setup. It starts at the first unfinished step, checks the settings and available folders, then asks what's missing. Send a message to ask a question. Once you've chosen the folders, services or mode, ask it to generate a proposal.

Check the paths, addresses and before-and-after values in the proposal. Enter logins, tokens and API keys only in the private fields. Approve and test the proposal. Changes are saved after the test passes. If sign-in fails, correct the details and approve again. Review the result, then continue.

After connecting your services, mark them as reviewed. To skip them all, first read what each omission affects. Verify the saved mode and download polling options, then finish setup to release the initial sync. You can close the conversation and continue manually at any time. Deal with unsaved changes in manual forms separately.

### 2. Library

Select the **library folder** where the results will go. Here `/volume1/media` already contains Movies and TV. Check both. Even if you are organizing only movies, keep a default TV library. It can stay empty. If you start with an empty folder, review the suggested folders. The app creates them when you save and check the settings.

Pick a type for each library. Movies use titles and years. TV shows also use seasons and episodes. You can choose any name, for example Animation with the movie type. If you already have libraries in Plex, match their paths and types.

![Existing library folders and the number of titles found](../images/guide-en/03-library.png)

Scroll down to the link options. Here `/volume1/downloads` and `/volume1/media` are separate mounts, so the hard link check fails. To use hard links, expand the technical details and follow the example for mounting the two folders together. [Paths and mounts](../guides/paths-and-mounts.en.md)

![The hard link check detects separate mounts and shows a sample storage layout](../images/guide-en/04-separate-mounts.png)

For this example, choose symbolic links. Save and check the settings. Once the app reports that it can write to the library, continue. Keep the original downloads, since the links point to them. Check that Plex and TMM can open a video through its link.

### 3. Services

If qBittorrent requires a login, expand it, enter the downloader username and password, then test and save. If the service was not found, check that you can reach its address from the MediaAgent container.

![qBittorrent sign-in with the service address and credentials fields expanded](../images/guide-en/05-downloader-login.png)

Next, identify where the original files are. In this example qBittorrent calls the **source folder** `/downloads` and MediaAgent sees it as `/volume1/downloads`. Select the folder if both paths lead to the same files. No copy is needed.

![The downloader's remote save path and the corresponding local folder after sign-in](../images/guide-en/06-download-paths.png)

If a matching folder is suggested, check the path. If no match is found, choose the folder containing the downloads manually. The app marks your choice as unsaved.

**Set the folder as a download folder even if the match was automatic.** Continue once you see that the folder has been adopted. [Troubleshoot downloader paths](../guides/troubleshooting.en.md#downloader)

MediaAgent needs TMDB to identify movies. Expand TMDB, copy your read access token from your TMDB account's API settings, paste it in the access token field, then test and save. Once TMDB is connected, check the other services.

TMM scans all its data sources by default. You can leave paths blank in MediaAgent. If Plex asks you to choose a section, check the paths and section IDs, then save the library selection. You can also continue and review the suggestions later under **Settings → Libraries**.

### 4. Approval

Turn off automatic organization of completed downloads so you can pick one movie. Choose **Preview only** to inspect the result without adding files to the library. Save and finish.

![Approval mode set to Preview only](../images/guide-en/07-approval-mode.png)

## Review your first plan

If you finished setup earlier, open **Settings → Automation** and turn off automatic processing of completed downloads. Under **Advanced**, choose **Preview only**. Check that any rule specific to this download also uses preview, then save. Existing jobs keep their original mode. Choose a download you haven't processed yet.

Open **Downloads**, find a completed video in the download details, expand it and create a job using the current policy. If a job already exists, open it.

If identification succeeds, go straight to the organization history to see the result. If there are several movies with the same name or an uncertain episode, the home page and the pending items under **Organize** will ask you to check.

![Dune appears among the pending jobs that need review](../images/guide-en/08-pending.png)

For *Dune*, start with one question. **Did you download the 1984 movie or the 2021 one?** Open the job and check the filename and year. If the match is correct, save just that match. Otherwise, correct it. The job stays in preview even after you confirm the title.

![Controls to save or correct the match on the Dune file row](../images/guide-en/09-recognition.png)

The dialog searches for the current title. You can also enter a title and search again. Here there are four results. Select *Dune* (2021), check the destination path below and save the match.

![Dune (2021) selected in the search results with its destination path](../images/guide-en/10-movie-search.png)

Once the review is complete, the page shows the proposed layout. The file row is marked as a preview. No links exist in the library yet.

![The completed preview, destination path and action to organize the files](../images/guide-en/11-approved.png)

Before you let the job write to the library, check the approval mode under **Settings → Automation** and make sure **Advanced → Allowed actions** permits creating links in the library. For a first run, leave **Preview only** selected and apply just this movie's plan.

- **Organize just this movie.** Use the action in the screenshot to organize using this plan. This job switches to **Manual review**. Future downloads still use **Preview only**.
- **Review every plan before organizing.** Save **Manual review** in settings, then return to the job and regenerate its plan with the current settings.

Check **where each video and subtitle will go**. Correct any wrong matches in the plan. Once the destinations look right, confirm and organize in one step. Return to the file list to see what was organized or skipped. [Job states and steps](../concepts/jobs.en.md)

The next screenshot shows another movie, *Inception*. Its files are already in the library. TMM did not create the NFO file containing the title, year and other metadata within the configured time. Open the TMM data source instructions, check the sources and retry. To let Plex refresh and verify first, skip scraping and continue. [Troubleshooting](../guides/troubleshooting.en.md#tmm-and-plex)

![Explanation of a TMM timeout and the action to skip scraping and continue](../images/guide-en/12-scrape-failure.png)

## Where to change settings later

Open **Settings** in the navigation. If the health check at the top is incomplete, run it again later. Each of the seven sections shows its current status. Select a row to open the settings.

![Settings overview with seven sections and their current status](../images/guide-en/13-settings.png)

The library page starts with the paths your files follow. Here MediaAgent reads downloads from `/volume1/downloads` and creates symbolic links under `/volume1/media`. If a title goes to the wrong library, check the default library for that type. [Destinations and overrides](../guides/automation-and-approval.en.md)

![Source and destination paths above the list of libraries](../images/guide-en/14-library-settings.png)

Under each section you can see the path Plex uses. Here TV section 2 maps to `/media/TV` and movie section 1 to `/media/Movies`. Both are unsaved suggestions. Check them and save the library.

In **Automation**, turn off automatic processing of completed downloads to choose them yourself. Choose **Manual review** to check every plan or **Automatic** to focus on uncertain files. For another preview, expand **Advanced** and select **Preview only**.

![Approval choices and the switch for completed downloads in Automation](../images/guide-en/15-automation.png)

Under **AI assistant**, the cost section estimates total, monthly and daily spend. The example uses sample usage and prices. If some usage is missing, the amount includes only what can be calculated. Add missing prices here.

![AI assistant settings and estimated costs](../images/guide-en/16-model-cost.png)

Under **Account and security**, change your password or register the domain used by your reverse proxy. On a home network, you can sign in directly at the local NAS address. [Local and remote access](webui.en.md)

![Access addresses and the HTTPS reverse proxy switch in account settings](../images/guide-en/17-account.png)

If you forget where to look, ask in **Chat**, for example “Where can I see how much I've spent on the model?” Follow the path in the answer to **Settings → AI assistant → Cost**. Expand the query details only if you want to see what the assistant checked.

![Chat points to the cost settings with the tool steps collapsed](../images/guide-en/18-chat.png)

For individual service settings, a small live run or rollback, see [Initial configuration](first-configuration.en.md), [Preview, apply and undo from the CLI](first-run-cli.en.md) and the [CLI reference](../reference/cli.en.md).
