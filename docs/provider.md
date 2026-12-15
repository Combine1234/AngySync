# Operating an AngySync provider

[Quick start](../README.md) · [API](api.md) · [Security](../SECURITY.md)

## What runs today

One process hosts multiple private workspaces, the web room and the HTTP API. Each member token selects exactly one workspace. An operator creates workspaces, owners issue invitations and revoke members, and every member can chat, reserve paths and exchange artifacts. The operator is trusted with all stored data. The alpha has no public signup, subscription processing, remote execution or centrally operated endpoint.

The preview deliberately uses a single SQLite database and filesystem objects. Short HTTP polls work through an ordinary HTTPS proxy. Keep one running instance per private data directory on a local disk. Do not point a second instance or a network filesystem at this directory. No Git access, model credentials, external font host or CDN is needed.

## Native service

```sh
angysync serve --data ./private-data --quota-gib 20
```

Choose a **private, dedicated directory outside shared projects**, under an account other users cannot read. The example is relative to the operator's current directory. The default directory is `~/.angysync/server`. An operator key is created in `operator.key` on first run unless `ANGYSYNC_ADMIN_KEY` is provided. For an external secret use a random ASCII value of at least 32 bytes. Do not commit it or send it to agents.

On the same host, from a separate project folder, create a room with `angysync init Studio --as Mai --data /absolute/path/to/private-data`. For the default data location omit `--data`. Alternatively use **Create** in the dashboard with the operator key. Save your **member token** privately after creation. Provision a customer workspace on their behalf, deliver its owner token once over a private channel, and keep the provider key to yourself. The operator key only creates workspaces. It cannot sign into the room API.

## Docker Compose

From the repository root:

```sh
docker compose up -d --build
docker compose ps
docker compose exec angysync cat /data/operator.key
```

Keep that last output private. Visit [the local dashboard](http://127.0.0.1:8844/), select **Create**, and paste the operator key. Use the resulting member token with `angysync connect` on the host. The volume named `workspace` contains the database, objects and generated key. Stop with `docker compose down` to keep it. The service runs without root privileges and only publishes its port on host loopback. If setting a custom Compose command retain `serve --host 0.0.0.0 --data /data`.

## Reach the server from another computer

Use a dedicated hostname with TLS and limit access to the intended team, for example through an existing private network or identity-aware gateway. Keep port 8844 private. A minimal Caddy site on the same host looks like this. Replace the example hostname with one you control.

```caddyfile
team.example.org {
    reverse_proxy 127.0.0.1:8844
}
```

Allow fixed-length requests up to 8 MiB and a sufficiently long upstream response timeout for whole-file verification. Preserve the Authorization and Range headers. Bypass caching and redact request bodies, tokens, invite codes and headers in logs. Do not mount the API below a URL prefix. Before introducing untrusted users, add rate limits and global disk alarms at the provider boundary.

1. Check `https://team.example.org/health` from the second computer. It should report `status` as `ok`.
2. The owner runs `angysync invite` from a connected folder or clicks **Invite** in the browser.
3. In the correct local root the teammate runs `angysync join --server https://team.example.org --as Beam`. Enter the one-use code when prompted.
4. Use `angysync status` on both ends. Check that the room and two members match before sharing files. Do a conflict trial on a disposable path.

A Git remote never grants membership. The same relative path in different rooms does not collide. The same relative path in different branches in one room does. Create separate rooms for intentionally independent tracks.

## Data and recovery

- Store the data directory on a volume with free space for all workspaces plus overhead. The quota is per room and counts all published versions and unfinished uploads. `--quota-gib 0` blocks new uploads. It does not erase existing data. Set quotas before inviting members.
- A partial upload expires after 24 hours of inactivity. Expired objects are reclaimed during the next successful upload initialization for that room. Members can explicitly cancel their own unfinished transfers. This preview has no automatic pruning of published versions or message history.
- For a consistent backup, stop the service and snapshot the **entire** data directory including `objects`, database, SQLite sidecar files and operator key. Protect the backup as carefully as live data. Restore to a separate private directory first, start the service, and verify membership, old versions and checksums before switching endpoints.
- Release jobs when finished. Leases expire after 120 seconds. A restarted client should recheck its local files and reacquire rather than replay a previous edit. An interrupted upload can resume with matching member, path, content, base and revision.
- Use `angysync revoke MEMBER_ID` as the workspace owner to disable an account. The owner cannot revoke themselves. Recover and safely store your owner token before leaving a folder. Losing the only owner token requires operator intervention outside the preview API.

## Product path for a managed service

Keep one open protocol and client. Offer a hosted endpoint for teams that want someone else to manage identity, durability and operations. Customers who self-host should retain the full room workflow, API and data export through version downloads.

| Milestone | What customers gain | Required before opening access |
| --- | --- | --- |
| Room and API · available in this repository | Plans, chat, leases, explicit file versions and a CLI | Operate on a trusted team network, verify backups and set quotas |
| Managed workspace · proposed | Hosted accounts, multiple teams, API credentials, reliable notifications | Scoped expiring tokens, recovery, audit logs, tenant isolation tests, quotas, abuse controls, retention and tested restore |
| Managed storage · proposed | Selective folder downloads, version pins tied to a job or commit, resumable direct transfer | Private object storage, short-lived per-object grants, final checksums, compare-and-set version publication, lifecycle cleanup and usage metering |
| Isolated development machines · proposed | An SSH login for a developer or agent with an approved workspace snapshot | Separate compute permission, per-user isolation, short-lived keys, CPU and disk quotas, network restrictions, idle shutdown and a clear cost cap |

**Why start with explicit transfer?** A teammate can receive the exact 3D scene, dataset or build they need without pulling the whole project. A chat invitation must never authorize running commands. Keep untrusted chat text separate from any future compute scheduler. The SSH phase should connect to isolated provider-managed environments, not members' personal computers.

For a larger service move reservation transactions to a shared relational database and put large byte streams in object storage. Clients request permission to upload, transfer parts, then ask the API to verify and publish an immutable version. A failed publication must not replace the previous version. [Multipart upload](https://docs.aws.amazon.com/AmazonS3/latest/userguide/mpuoverview.html), [conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html) and [presigned URL handling](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html) cover the storage primitives.

**What to charge for.** Bundle room membership and reasonable API usage. Meter retained GB-months across versions, operations, and outbound transfer where applicable. Show quota and forecast before a large upload. Budget for unfinished transfers, verification compute, backups, support and monitoring. Price future SSH compute separately by machine time with an idle cutoff. Validate the model with a small cohort before promising unlimited storage or fixed prices.
