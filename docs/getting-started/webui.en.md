# Open the web app on a NAS

[中文](webui.md) · [User guide](../README.en.md)

Run matching versions of the web and background services and share `config/config.toml`, `state/` and `private/` between them. If you've used v0.3.3 or earlier, read [Existing installations](deploy.en.md#existing-installations) and prepare a separate state directory.

## Create an administrator

1. Start both services from the deployment directory. The background service handles organization jobs. In the example setup, the web service listens for HTTP in its container. Compose maps port 8080 on the NAS to port 8080 in the container.

   ```sh
   docker compose up -d mediaagent web
   docker compose logs web | grep 'WebUI setup code'
   ```

2. From a computer on your LAN, open `http://NAS-IP:8080`, for example `http://192.168.1.10:8080`. A hostname such as `nas` or `diskstation.local` also works if your network resolves it.
3. Enter a username, a password of at least 10 characters and the one-time setup code from the latest startup in the log. If you ran `mediaagent web` in a terminal, look for `WebUI setup code` there. Restarting the web service before creating the administrator generates a new code.
4. Once signed in, the setup code expires. Use the same username and password for future visits. Sessions last up to 12 hours, or 30 days with **Remember me**.

To restrict direct access to the NAS itself, change the web port mapping in `compose.yaml` to `"127.0.0.1:8080:8080"` and run `docker compose up -d mediaagent web` again.

The login form warns you about HTTP when you use a local NAS address. For remote access, configure an HTTPS reverse proxy as described below.

![HTTP notice on the LAN login page](../images/guide-en/19-lan-http.png)

If the page says the address is unavailable, sign in at a working local address. Open **Settings → Account and security → Allowed addresses**, add the domain and port from the browser address bar, save and reopen your original URL. You can also run the suggested command from the rejection page in the deployment terminal. Both methods take effect immediately.

![An unregistered hostname triggers a warning and shows the command to allow it](../images/guide-en/20-host-refused.png)

The web app uses the browser's `Accept-Language` preference for English or Chinese, falling back to Chinese. To choose one language for the web app and CLI, open **Settings → System**. Metadata languages have their own settings. [Language settings](../reference/configuration.en.md#ui)

## Remote access

Create the administrator on your LAN first, then point your domain at the public address of a reverse proxy. In these examples, a browser connects over HTTPS to `media.example.com`. The proxy connects to MediaAgent at `http://192.168.1.10:8080`. Forward public port 443 to the proxy and keep port 8080 internal. Forward the browser's `Origin` unchanged.

Choose one proxy below. In **Settings → Account and security**, add your domain as an access address, enable access through an HTTPS reverse proxy, save and confirm your administrator password when asked. You can also run these commands in the deployment directory on your NAS. Include the port in the registered address if HTTPS uses a nonstandard port. Changes take effect immediately. Sign in at your HTTPS domain after enabling this option, since the browser now sends session cookies only over HTTPS.

```sh
docker compose exec web mediaagent web allow-host media.example.com
docker compose exec web mediaagent config set web.https_reverse_proxy true
```

Run `mediaagent web hosts` to list additional addresses and `mediaagent web disallow-host media.example.com` to remove a domain. Both commands work in the web container and accept `--json`.

### Synology DSM reverse proxy

1. Under **Control Panel → Login Portal → Advanced → Reverse Proxy**, add a rule. Set the source to HTTPS, `media.example.com` and port 443. Set the destination to HTTP, the NAS LAN IP and port 8080.
2. In custom headers, preserve the original `Host` (`$http_host`) and select **Create → WebSocket**. Disable response buffering if available so chat events (SSE) appear promptly. [DSM reverse proxy instructions](https://kb.synology.com/en-us/DSM/help/DSM/AdminCenter/system_login_portal_advanced)
3. Under **Control Panel → Security → Certificate**, add a certificate from Let's Encrypt for the same domain and supply your email. For public HTTP validation, forward port 80 to DSM. Once issued, assign the certificate to your reverse proxy domain in the certificate settings. [DSM certificate instructions](https://kb.synology.com/en-us/DSM/help/DSM/AdminCenter/connection_certificate)

Register the domain in MediaAgent and enable the HTTPS reverse proxy setting.

### Nginx Proxy Manager

Under **Proxy Hosts → Add Proxy Host**, enter `media.example.com` for Domain Names. Set Scheme to `http`, Forward Hostname / IP to the NAS LAN IP and Forward Port to 8080. Preserve the browser's `Host`, enable Websockets Support and add `proxy_buffering off;` under Advanced for live SSE updates. In SSL, select or request the certificate, enable Force SSL and save.

For HTTP validation with Let's Encrypt, forward public port 80 to the proxy. If only port 443 is open, choose DNS validation or import an existing certificate. For public ports other than 443, use a recent version. Older versions can strip the port from the address and prevent login. Register the domain in MediaAgent and enable the HTTPS reverse proxy setting.

### Lucky

Add a web service rule listening on port 443 with TLS and a certificate for your domain. Add a reverse proxy subrule with `media.example.com` as the front-end domain and `http://192.168.1.10:8080` as the backend. Keep the original `Host`. Lucky supports WebSocket by default. Disable response buffering if available for live SSE updates. [Lucky web service guide](https://www.lucky666.cn/docs/modules/web/)

Register the domain in MediaAgent and enable the HTTPS reverse proxy setting.

### Caddy

Enter your domain and the NAS LAN address in the Caddyfile. Caddy requests and renews certificates automatically, preserves the original `Host` when forwarding to an HTTP backend and supports WebSocket. Use `flush_interval -1` to send SSE events immediately. [Caddy reverse proxy guide](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)

```caddyfile
media.example.com {
    reverse_proxy http://192.168.1.10:8080 {
        flush_interval -1
    }
}
```

Register the domain in MediaAgent and enable the HTTPS reverse proxy setting.

### nginx

Put the following configuration in the `http` section. Replace the domain, certificate and private key paths and NAS LAN IP. It preserves the browser's `Host`, forwards WebSocket upgrade requests and disables buffering for SSE. The `client_max_body_size` matches MediaAgent's default upload limit. Adjust both together if you change the limit.

```nginx
map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}

server {
    listen 443 ssl;
    server_name media.example.com;
    ssl_certificate     /etc/nginx/certs/fullchain.pem;
    ssl_certificate_key /etc/nginx/certs/privkey.pem;

    location / {
        proxy_pass http://192.168.1.10:8080;
        proxy_set_header Host $http_host;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_buffering off;
        client_max_body_size 64m;
    }
}
```

Register the domain in MediaAgent and enable the HTTPS reverse proxy setting.

### Other ways to connect

**Built-in TLS.** For HTTPS directly from the web service, set `tls_certificate` and `tls_key` under `[web]` to certificate and private key paths readable in the container. Register the domain and restart the web service. [Web listener settings](../reference/configuration.en.md#web)

**SSH tunnel.** Connect to the NAS from the computer running your browser. Replace the SSH username and NAS address. Keep the SSH session open, then visit `http://127.0.0.1:8080` on that computer.

```sh
ssh -N -L 127.0.0.1:8080:127.0.0.1:8080 nas-user@nas-host
```

## Navigation

- **Home** lists pending jobs, proposals and storage issues first. Correct a match or review the plan to check the destination of each video and subtitle, then confirm and organize. To return later, save the matches. Recent completions show up to three verified files, newest jobs first by creation time. Rerun the health check after storage comes back online.
- **Organize** shows failed jobs, jobs awaiting input or approval and pending proposals. Open details to review each file, provide input and approve. Search the history for jobs, goals, settings changes and audit records.
- **Downloads** groups items by downloader instance. Select an instance or download source to filter immediately. Enter a keyword or part of a save path, then search. Path matching ignores case. When existing mappings identify a source, its name appears with the download. Counts of organized, remaining and uncertain videos apply to an entire download across pages. Downloads with videos left to process expand automatically. Correct a match to check a title or episode. Open a job to review its plan. Expand file locations to see paths and subtitles, or linked jobs to see earlier results.
- **Library** lets you search titles, check links and preview conversions. Open subtitles and staged attachments on the same page.
- **Chat** lets you create, search, rename and delete conversations, upload attachments and follow progress. Open job and settings proposal cards to go to their details.
- **Settings** shows status for each section. The sections are Libraries, Automation, Downloaders, Plex and metadata, AI assistant, Account and security, and System. First-time setup walks through a model, the library, service connections and approval. [Initial configuration](first-configuration.en.md)

Ask the AI about your settings from the settings overview or an individual page. When you follow a link to a setting, the assistant focuses on that field or instance. Each page keeps its own conversation across closing, reopening or refreshing. A settings conversation reopened from history still handles settings only. It cannot accept attachments or run organization jobs.

Send a message to ask a question. For a change, describe what you want and generate a proposal. Enter logins and keys in private fields, review the changes, then approve and test. Changes are saved once the test passes. Close the conversation to resume editing an unsaved form. Follow the page instructions to manage model, account and deployment options manually.

Open the change history on a settings page or the settings changes under **Organize → History** to compare before and after values. Credential entries show whether a credential was configured at that time. An unset value means the setting was absent on that side. Some older records lack change details. Expand the advanced fields to see the configuration keys.

Use the NAS or deployment terminal to start containers, adjust mounts, find the initial setup code or reset a forgotten password. Set optional harness keys in the deployment directory's `.env` file. Settings show their status and instructions.

## Web and CLI equivalents

Run the commands in the deployment container. Substitute your IDs, paths and arguments for uppercase placeholders. In browser addresses, replace `ID` with the relevant job or proposal ID.

| Task | Web app | CLI example |
|---|---|---|
| Check pending items and recent completions | Home (`#/workbench`) | `mediaagent overview` or `mediaagent --json overview` for scripts |
| Create the first administrator | Open the web app and enter the setup code | Required only for a web account |
| Configure a model and its use | Settings → AI assistant → Chat model, then test and use (`#/settings/models`) | `mediaagent models add main --preset deepseek --model MODEL`, `mediaagent config set intelligence.routing.chat main` |
| Configure storage | Choose a library folder during setup. Manage download folders at `#/settings/storage` | `mediaagent config set library.path /data/media`, `mediaagent storage browse [PATH]`, `mediaagent storage` |
| Set up qBittorrent or rotate credentials | Settings → Downloaders (`#/settings/downloader`) | `mediaagent services add qbittorrent nas1 --url http://qbittorrent:8080`, `mediaagent credentials set qbittorrent nas1 --field password` |
| Approve a settings proposal | Organize → Settings proposals (`#/workbench/proposals/ID`) | `mediaagent call get_setup_proposal --args '{"proposal_id":"ID"}'`, `mediaagent call approve_setup --args '{"proposal_id":"ID"}'` |
| Choose a completed download and start a job | Downloads (`#/workbench/browse/downloads`) | `mediaagent call list_downloads --args '{"instance":"nas1","state":"completed"}'`, `mediaagent notify nas1 HASH` |
| Organize a remaining video separately | Downloads → File list, then organize separately | Run `mediaagent download-files nas1 HASH`. Check the video, then copy its command with `--organize` and `--review-version`. [Detailed steps](../guides/automation-and-approval.en.md#organize-remaining-files) |
| Review, remap and approve | Organize → Job details (`#/workbench/jobs/ID`) | Get `review_version` with `mediaagent call get_job_status --args '{"job_id":"JOB","review":true}'`. Remap with `mediaagent jobs resume JOB --mappings mappings.json --plan REVIEW_VERSION`. Once the plan is ready, review it with `mediaagent show PLAN_ID` and approve with `mediaagent jobs resume JOB --approve --plan PLAN_ID` |
| Undo an applied plan | Home → History → Jobs. Select rollback on the row and review the list | `mediaagent call preview_rollback --args '{"plan_id":"PLAN"}'`, `mediaagent rollback PLAN --digest DIGEST` |
| Search the library, check and convert links | Library (`#/workbench/browse/library`) | `mediaagent call library_search`, `mediaagent check`, `mediaagent migrate --to symlink --target TARGET` |
| Subtitles and attachments | Library → Subtitles (`#/workbench/browse/subtitles`) or Attachments (`#/workbench/browse/attachments`) | `mediaagent call subtitle_inventory`, `mediaagent upload FILE`. See [Subtitles](../guides/subtitles.en.md) for checks and execution |
| Set a goal and handle proposals | Chat for goals, Organize for pending decisions and linked goals | `mediaagent goal "Organize selected files" --harness dsh --files refs.json --execution dry_run`, `mediaagent goals status ID`, `mediaagent goals approve ID PROPOSAL` |
| Check history and audit | Home → History (`#/workbench/history`) | `mediaagent jobs list`, `mediaagent config history`, `mediaagent audit` |
| Check model usage and cost | Settings → AI assistant → Cost (`#/settings/models`) | `mediaagent usage --by model` |
| Choose an interface language | Settings → System | `mediaagent config set ui.language en`, `mediaagent config unset ui.language` |
| Check manual edits | Home warning or Settings → System for another check | `mediaagent config check` |
| Change the administrator password | Settings → Account and security (`#/settings/account`) | Run `mediaagent web reset-password` in an interactive terminal |

## Change or reset a password

When signed in, change your password from the account menu. For a forgotten password, open an interactive terminal in the deployment directory on the NAS, run this command and enter your new password twice.

```sh
docker compose exec web mediaagent web reset-password
```

Changing or resetting the password ends all browser sessions. Sign in again with the same username and the new password.
