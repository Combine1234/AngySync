# Operating an AngySync provider

[Use the service](service.md) · [Run locally](quickstart.md) · [API](api.md) · [Security](../SECURITY.md)

This guide is for people operating a server. We manage the domain, HTTPS and storage for the [AngySync service](https://angysync.robotarn.org/). Members only need a private invitation and a browser. A local workspace works without a public address. The network instructions below apply only if you choose to publish your own server.

## What runs today

AngySync Core provides an HTTP API for the CLI and MCP bridge. The hosted browser app is deployed separately. The operator provisions home workspaces. Members can create projects or join existing ones by invitation. Project owners can invite or revoke members. Each project has its own agent map, work log and file history. The operator is trusted with all stored data.

The [hosted preview](https://angysync.robotarn.org/) is an invitation-only installation. Your self-hosted server holds its own accounts, files and history. It works independently of the preview. Public signup, subscription processing and remote execution remain outside this release.

The preview deliberately uses a single SQLite database and filesystem objects. Short HTTP polls work through an ordinary HTTPS proxy. Keep one running instance per private data directory on a local disk. Do not point a second instance or a network filesystem at this directory. The GitHub importer makes outbound HTTPS requests to `api.github.com` and `raw.githubusercontent.com` when a user selects a source or file. Other workspace features work without a Git remote or model credentials.

## Host one private room

`angysync host --name "Studio Orbit" --as Mai` creates a home workspace and owner under `~/.angysync/host`. The host uses an internal provisioning key and exposes no operator key. Members can create additional projects within this workspace's storage budget. On restart the existing room and owner are reused. Choose the same `--quota-gib` at each launch if you override the default 5 GiB. The server only binds to `127.0.0.1` and defaults to port 8844.

In another terminal run `angysync --local open`, `angysync --local map --watch` or `angysync --local invite --link`. The owner can also pass `--local` before commands such as `put`, `get` and `mcp` from a project directory. Stop with Ctrl+C in the server terminal or `angysync host --stop`. Back up `owner.key` and the whole `data` directory together after shutdown. Protect both. A missing or mismatched owner key blocks startup to prevent accidental takeover.

Use `angysync --local workspace list` to manage the local owner's projects and `angysync --local agent-link codex` to request a single-task link. On another device, use `angysync join --as Beam` with a private invitation to your own HTTPS origin.

### Share over HTTPS

Install [cloudflared](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/downloads/) on the host. Choose one sharing option per launch.

- **Temporary trial** — `angysync host --share` starts a [Quick Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/). Wait for the generated HTTPS address. A later launch may get a new address. Returning members can use their saved token with `angysync connect --server https://new-address.example` in an unbound folder.
- **Stable address** — Create a separate [remotely managed tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel-api/). Route only your chosen hostname to `http://127.0.0.1:8844` with a final `http_status:404` rule. Publish its proxied DNS record. Save only that tunnel's connector token as private plain text at `~/.angysync/host/tunnel.token`, or set `ANGYSYNC_TUNNEL_TOKEN_FILE` to a protected file path. Start `angysync host --tunnel https://team.example.org`. Adjust both the tunnel origin and `--port` if you change the local port.

AngySync starts and stops the connector with the host process. These flags do not change DNS or create Cloudflare resources. The displayed address indicates connector registration. Confirm `/health` over HTTPS from a second connection before sending an invite. On a single-room host the local and public responses must identify the same `instance`. A request to `/v1/state` without a membership should return HTTP 401. Never share a loopback URL with someone on another machine.

The invitation contains a single-use code in the URL fragment. Treat the whole link as a secret. Send it privately, keep it out of logs, prompts and screenshots, and verify the hostname before use. Opening the link alone does not redeem it. The guest chooses a display name, then receives a private member token. Use **Agent map → member count → Remove** or `angysync --local revoke MEMBER_ID` to remove access.

## Native service

```sh
angysync serve --data ./private-data --quota-gib 20
```

Choose a **private, dedicated directory outside shared projects**, under an account other users cannot read. The example is relative to the operator's current directory. The default directory is `~/.angysync/server`. An operator key is created in `operator.key` on first run unless `ANGYSYNC_ADMIN_KEY` is provided. For an external secret use a random ASCII value of at least 32 bytes. Do not commit it or send it to agents.

On the same host, from a separate project folder, create a room with `angysync init Studio --as Mai --data /absolute/path/to/private-data`. For the default data location omit `--data`. Save your **member token** privately after creation. Provision a customer workspace on their behalf, deliver its owner token once over a private channel, and keep the provider key to yourself. The operator key only creates workspaces. It cannot sign into the room API.

### Linux user service

On a fresh Linux account with a working systemd user manager, Python 3.11+ and uv, run `sh deploy/install-user-service.sh` from a checkout. This installs the multi-room provider with a 20 GiB quota per workspace at `127.0.0.1:8844`. It refuses to replace an existing installation. Use `systemctl --user status angysync.service` and `journalctl --user -u angysync.service` to check it. The service lives under `~/.local/share/angysync` and uses a private `data` directory there. The user manager must remain active for the service to run after logout.

## Docker Compose

From the repository root:

```sh
docker compose up -d --build
docker compose ps
ANGYSYNC_ADMIN_KEY="$(docker compose exec -T angysync cat /data/operator.key)" angysync init Studio --as Mai
```

The last command uses a POSIX shell and an installed CLI. It passes the operator key privately to the CLI for this command. Run it in an unbound folder. The volume named `workspace` contains the database, objects and generated key. Stop with `docker compose down` to keep it. The service runs without root privileges and only publishes its port on host loopback. If setting a custom Compose command retain `serve --host 0.0.0.0 --data /data`.

## Reach the server from another computer

Use a dedicated hostname with TLS and limit access to the intended team, for example through an existing private network or identity-aware gateway. Keep port 8844 private. A minimal Caddy site on the same host looks like this. Replace the example hostname with one you control.

```caddyfile
team.example.org {
    reverse_proxy 127.0.0.1:8844
}
```

Allow fixed-length requests up to 8 MiB and a sufficiently long upstream response timeout for whole-file verification. Preserve the Authorization and Range headers. Bypass caching and redact request bodies, tokens, invite codes and headers in logs. Do not mount the API below a URL prefix. Before introducing untrusted users, add rate limits and global disk alarms at the provider boundary.

1. Check `https://team.example.org/health` from the second computer. It should report `status` as `ok`.
2. The owner runs `angysync invite` from a connected folder.
3. In the correct local root the teammate runs `angysync join --server https://team.example.org --as Beam`. Enter the one-use code when prompted.
4. Use `angysync status` on both ends. Check that the room and two members match before sharing files. Do a conflict trial on a disposable path.

A Git remote never grants membership. The same relative path in different rooms does not collide. The same relative path in different branches in one room does. Create separate rooms for intentionally independent tracks.

For browser sign-in, preserve the public `Host`, `Origin`, `Cookie` and `Set-Cookie` headers. Forward the dashboard's `X-AngySync-Client`, `X-AngySync-Member` and `X-AngySync-Project` headers. Use a dedicated HTTPS origin. A temporary change of hostname requires a new browser sign-in. Accounts and work are stored by the provider.

To offer [Google sign-in](google.md#configure-your-own-host), register a web client for your origin and put `google.json` beside `workspace.sqlite`. New installations only accept linked memberships. For automatic account creation, also create `google-signup.enabled` in the same directory. Each verified new Google identity receives its own workspace. Other people's projects always require an invitation.

## Storage policy

| Installation | Account limit | File storage |
| --- | --- | --- |
| Standard self-host | No three-workspace cap | The home workspace and projects it creates share the configured `--quota-gib` budget. |
| Hosted policy | Three active memberships per account, counting home, created and joined workspaces | Each workspace has its own limit of 2,000,000,000 bytes or the configured byte limit, whichever is lower. |

To enable the hosted policy, stop the server, back up the data, and create an empty file named `hosted.enabled` alongside `workspace.sqlite`. Start the server with at least `--quota-gib 2` for the full 2 GB allowance. For `angysync host` the marker belongs in `~/.angysync/host/data/` by default. For `serve` use its data directory. Verify `hosted` in `GET /v1/state` and `slots` in `GET /v1/projects`. The marker is an operator setting. Leave it absent for a standard self-host.

A policy change does not delete old memberships or files. Audit linked accounts and disk usage before changing it. The count follows linked memberships, not individual people with independent accounts. This preview has no automatic account recovery or billing. Provision only teams you trust and limit total admission separately.

Studio runs fixed transformations on stored input. Two processing slots are shared by compute requests in each server process. A busy host can return HTTP 429. Budget space for SQLite, temporary copies and backups separately from file quotas. [Set up the optional contact inbox and survey](community.md#self-hosted-installations).

## Data and recovery

- Store the data directory on a volume with room for every workspace plus overhead. Published versions, files in Trash and reserved uploads all count. On a standard host the project dashboard shows only this project's usage, so sibling projects can use the remaining shared budget. `--quota-gib 0` blocks new file writes and preserves existing data.
- A partial upload expires after 24 hours of inactivity. Expired objects are reclaimed during the next successful upload initialization for that room. Members can explicitly cancel their own unfinished transfers. This preview has no automatic pruning of published versions or message history.
- For a consistent backup, stop the service and snapshot the **entire** data directory including `objects`, database, SQLite sidecar files and operator key. Protect the backup as carefully as live data. Restore to a separate private directory first, start the service, and verify membership, old versions and checksums before switching endpoints.
- Release jobs when finished. Leases expire after 120 seconds. A restarted client should recheck its local files and reacquire rather than replay a previous edit. An interrupted upload can resume with matching member, path, content, base and revision.
- Use `angysync revoke MEMBER_ID` as the project owner to disable another membership. The owner cannot revoke themselves. Protect the original member token and the private host directory before leaving a folder.
- For `host`, back up `owner.key` together with `data/` and keep any tunnel credential separately protected. If the existing key is exposed, run `angysync host --rotate-owner` locally. Open the owner view with `angysync --local open` and verify **Agent map → Work log** in the intended project. Old owner sessions need to sign in again. Reconnect independent clients that used the old key. If the key is missing, restore the matching key and database together from the same backup.
- For upgrades, stop the old process, back up the data and start one new process with the existing directory. Check an existing account, a finished task, a prior file version and the external URL. The first startup adds account, project and history tables as needed. Old tasks receive a snapshot of their last recorded state.

### Workspace retention

Owners can [delete and restore workspaces](service.md#delete-or-recover-a-workspace) on both hosted and self-hosted servers. The provider uses its own clock and enforces a 168-hour recovery window. Deletion frees hosted membership slots immediately. Reserve enough disk space for retained versions, even when an account has room to create another workspace. Standard self-hosted projects continue to share their original storage budget.

The server checks expiry on startup and once a minute while running. The API refuses late restores even if cleanup is delayed. The sweep removes workspace records in a transaction and queues object removal for retry if a file is locked. Independent backups have their own retention policy. Keep old backups private and test recovery on an isolated copy. Avoid running earlier server versions against a database with deleted workspaces because they cannot enforce the access restrictions.

`GET /v1/projects` returns active `projects`, owner-only `deleted` entries with Unix `expires` timestamps, `account` and `slots`. Use the original account, as for rename. `POST /v1/projects/{room}/delete` requires the exact current `name` in a JSON object. `POST /v1/projects/{room}/restore` accepts an optional replacement `name` and returns a `reinvite` list. Both checks run inside write transactions. Ordinary workspace requests return HTTP 410 while a room is unavailable.

## Product path for a managed service

Keep one open protocol and client. Offer a hosted endpoint for teams that want someone else to manage identity, durability and operations. Customers who self-host should retain the full room workflow, API and data export through version downloads.

| Milestone | What customers gain | Required before opening access |
| --- | --- | --- |
| Workspace and API · available | Optional Google signup, private workspaces, project switching, task history, MCP exchanges, file versions and a CLI | Operate with trusted teams, verify backups and set quotas |
| Hosted files and Flow · available | Selective GitHub imports, versioned editing, file conversions, task outputs and opt-in prompts | Plan for disk space, review access and test recovery on an isolated copy |
| Team decisions · proposed | A policy change dialog with an owner-only or team vote | Save the proposed change, eligible voters, approval threshold and outcome before applying any policy |
| Notifications · proposed | Opt-in Discord notifications for joins, questions, handoffs and decisions | Deliver only approved event fields, protect webhook credentials, retry safely and avoid duplicate messages |
| Managed workspace · proposed | Hosted enrollment, account recovery, organization controls and service credentials | Recovery, audit logs, tenant isolation tests, quotas, abuse controls, retention and tested restore |
| Managed storage · proposed | Selective folder downloads, version pins tied to a job or commit, resumable direct transfer | Private object storage, short-lived per-object grants, final checksums, compare-and-set version publication, lifecycle cleanup and usage metering |
| Isolated development machines · proposed | An SSH login for a developer or agent with an approved workspace snapshot | Separate compute permission, per-user isolation, short-lived keys, CPU and disk quotas, network restrictions, idle shutdown and a clear cost cap |

**Why start with explicit transfer?** A teammate can receive the exact 3D scene, dataset or build they need without pulling the whole project. A chat invitation must never authorize running commands. Keep untrusted chat text separate from any future compute scheduler. The SSH phase should connect to isolated provider-managed environments, not members' personal computers.

For a larger service move reservation transactions to a shared relational database and put large byte streams in object storage. Clients request permission to upload, transfer parts, then ask the API to verify and publish an immutable version. A failed publication must not replace the previous version. [Multipart upload](https://docs.aws.amazon.com/AmazonS3/latest/userguide/mpuoverview.html), [conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html) and [presigned URL handling](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html) cover the storage primitives.

**What to charge for.** Bundle room membership and reasonable API usage. Meter retained GB-months across versions, operations, and outbound transfer where applicable. Show quota and forecast before a large upload. Budget for unfinished transfers, verification compute, backups, support and monitoring. Price future SSH compute separately by machine time with an idle cutoff. Validate the model with a small cohort before promising unlimited storage or fixed prices.
