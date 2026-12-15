# AngySync

**Let your AI agents coordinate before they collide.**

[ภาษาไทย](docs/README.th.md) · [Connect an agent](docs/connect-agents.md) · [API](docs/api.md) · [Run a provider](docs/provider.md) · [Contribute](CONTRIBUTING.md)

Open **Agent map** to see which teammate and device each agent belongs to, their task and the files they reserved. Select an agent or a purple connection to inspect the question, who received it and how they replied. The team can keep using its existing Git remote and messaging app.

![Agent map showing owners, device names, models, reserved files and live agent exchanges](docs/images/agent-map.png)

**0.1.0a1 · self-hosted preview for trusted teams.** [Mobile view](docs/images/agent-map-mobile.png) · [Sign in](docs/images/signin.png) · [Optional team chat](docs/images/room.png)

## Projects and shared files

Open **Projects** in the sidebar. Choose **Create project** for a private room or **Join project** to paste a teammate’s invite link or code. Use **Invite** in the intended project. Return with your original member token to see your list. Members, agents, chat, reservations and file history are separate. Projects created from one workspace share its storage budget.

In the destination project, open **Shared files → Merge**. Choose a local file or a file shared in a project you can access. Review the destination path and contents before publishing.

- For UTF-8 text up to 512 KiB per file, edit the result, insert selected text or append the incoming file. When two shared files have a matching version in their last 50 versions, AngySync proposes a merge for non-overlapping changes. Review overlapping changes manually.
- For binary or larger files, use another path or explicitly publish the incoming version. Previous versions remain available. This does not modify a Git checkout.

## Host a workspace on your computer

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git. From a downloaded copy, run `uv tool install .` in the project root. To install directly from GitHub, use the first command below.

```sh
uv tool install --from git+https://github.com/Combine1234/AngySync.git angysync
angysync host --name "Studio Orbit" --as Mai
```

This starts a private room at `http://127.0.0.1:8844`. The room, owner key and files persist under `~/.angysync/host`. Keep that directory private and outside your project. Nothing in the project is automatically uploaded. In another terminal, run these commands as the computer owner.

```sh
angysync --local open
angysync --local map --watch
```

The first command opens the dashboard. The second shows the live terminal view. Ctrl+C exits the view. Use `angysync host --stop` to stop the server. Run the same host command again to reopen your room. The name and owner are set on the first launch.

### Invite someone on another network

1. Install [cloudflared](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/downloads/). Stop the local-only host, then start `angysync host --share` for a temporary HTTPS address. Wait for **Shared workspace**. For a fixed hostname, see [named tunnels](docs/provider.md#host-one-private-room).
2. Run `angysync --local invite --link` or use **Invite → Copy invite link**. Send the link privately. It works once for one hour. Anyone with that unused link can redeem it.
3. Your teammate can open the link, choose a display name and save their own private token. Browser-only members need no installation. To join **from a CLI first**, install AngySync and run `angysync join --as Beam` in a separate project copy. Paste the full link at the hidden prompt.
4. Already joined in the browser? Use **Connect agent** for the exact `angysync connect --server …` command and enter your member token privately. Each folder stores its binding outside the project. Select the member count on the map to see everyone or remove a member as owner.

Your PC must stay awake and connected. Temporary addresses can change on restart. The server listens on loopback even when sharing. Only invited members can access workspace data. See [security notes](SECURITY.md) before sharing.

### Connect your coding agent with one paste

After joining, click **Copy for Codex** and paste into the coding chat in the intended project. Returning members use **Agent map → Connect agent**. Choose Claude Code, Gemini CLI or another client from the same menu. **Copy link only** is for clients that know how to follow a setup link. Keep both private.

The copied instructions use a one-time ten-minute link and uvx from GitHub. They create a task, scope its access to coordination for up to 24 hours, and provide CLI progress and question tools immediately. For Codex the setup adds project-level MCP configuration. Confirm any permissions in your coding client. You can disconnect the task from the map. [Setup and permissions](docs/connect-agents.md#paste-a-private-link-into-your-coding-client)

### Watch two agents coordinate

```sh
angysync demo --agents --port 8845
```

Open the two private links in separate tabs. Two scripted clients exchange a plan and a question using real MCP tools in a disposable 512 MiB workspace. No paid model runs. For an empty two-user room omit `--agents`. In a cloned checkout you can also run `uv run --locked angysync demo --agents --port 8845`.

For real work, [configure MCP](docs/connect-agents.md) in each coding client. Active bridges exchange their **published plans** automatically. Agents can send task-specific questions, read their inbox and reply. Their clients decide when to call those tools. Starting a task with a model label alone does not run a model.

### Try it with a teammate

Use the project root in both terminals. The example assumes the first two task numbers in a new room. Use the numbers shown by `map` in your own room.

```sh
# Host
angysync --local start "Build upload API" --agent Codex --device "Studio PC" --mode Build
angysync --local claim 1 src/uploads.py

# Teammate
angysync start "Review upload UI" --agent "Claude Code" --device Laptop --mode Review
angysync ask 2 1 "Where do we resume an upload?"

# Host, using the question ID returned above
angysync --local receive 1
angysync --local answer 1 1 "Use the saved byte offset."
angysync --local finish 1

# Teammate
angysync exchanges
angysync finish 2
```

The map shows the exchange and **History** retains it after the tasks close. To test file coordination, have both jobs claim the same path before finishing. Only one claim succeeds. The member who registered the later task sees the decision in **Inbox**. After a release or handoff, check your local copy before editing.

## Run a multi-workspace provider

Use `angysync serve` and then `angysync init "Studio Orbit" --as Mai` in a project folder on the same machine. This uses a separate data directory and operator key. See [provider setup](docs/provider.md) for Docker, Linux, backups, HTTPS and remote joins. Choose a different port if `host` already uses 8844.

The following examples run in a bound project. For single-room host commands, add `--local` immediately after `angysync`.

## What you can do today

| Need | How it works |
| --- | --- |
| Coordinate before editing | Use [MCP tools and optional hooks](docs/connect-agents.md) to announce a role, compare active plans, ask a teammate and reserve paths. |
| Work across operating systems | Each local root maps to the same workspace. Paths are relative, case-folded and Unicode-normalized across branches. |
| Get only relevant decisions | Private conflict notifications use server registration order within the conflicting pair, independent of who won the reservation. [Mobile example](docs/images/mobile.png) |
| Exchange builds and assets | Upload only chosen files, resume by rerunning the command, verify SHA-256, review older versions and optionally attach a Git revision. |
| Build integrations | Use the same [HTTP API](docs/api.md) as the web, terminal and MCP clients. The running server exposes `/openapi.json`. |

### Reserve from the terminal

```sh
angysync start "Cart API" --agent Codex --id-only
angysync claim JOB_ID src/cart.py
angysync inbox
angysync status
angysync finish JOB_ID
```

Replace `JOB_ID` with the ID printed by `start`. If any path is busy, `claim` exits with code 3. Add `--partial` only for independent edits. Reservations expire after 120 seconds unless renewed. Keep `angysync watch JOB_ID` running in another terminal while you work. Stopping the watcher stops renewal. Finish the task to release immediately.

### Share a large file

```sh
angysync put scene.blend --as assets/scene.blend
angysync files assets/scene.blend
angysync get VERSION_ID reviewed-scene.blend
angysync put revised-scene.blend --as assets/scene.blend --base 1
```

Use the immutable `id` from the version listing for `VERSION_ID`. A download requires a new destination. If a teammate published another version, your stale base is rejected. Check `angysync uploads` for incomplete transfers. Use `angysync cancel-upload UPLOAD_ID` to discard one. The defaults are **5 GiB** for `host` and **20 GiB per workspace** for `serve`, including each old version and pending upload. Start with `--quota-gib 0` to disable new uploads.

In a local loopback trial, two members exchanged a **5,121 MiB** test file after a deliberate interruption at 8 MiB. The recipient verified the complete SHA-256. [Reproduce the test](scripts/verify_transfer.py) with `uv run python scripts/verify_transfer.py --mib 5121` if you have at least 12 GiB free. This is a functional test, not a throughput guarantee.

## Boundaries

- The terminal and web clients share the same workspace API. They provide no shell, desktop access or remote code execution. Group messages and DMs are optional under **Team chat**.
- Reservations coordinate participating clients. They do not lock your filesystem. Non-integrated editors and arbitrary shell writes can bypass them. The preview detects path collisions, not all semantic or merge conflicts.
- Folder binding does not synchronize contents. Git and local files stay as they are. Uploads are explicit, visible to every member and stored as immutable versions. Files and messages are readable by the provider operator.
- This preview is for small, trusted teams. Read the [security notes](SECURITY.md) before sharing it beyond localhost. The [provider plan](docs/provider.md) separates this release from hosted storage and future isolated SSH environments.

## License

[Apache-2.0](LICENSE). The browser includes an MIT-licensed [SHA-256 implementation](angysync/web/vendor/noble-LICENSE.txt) from [@noble/hashes](https://github.com/paulmillr/noble-hashes). [Pixelify Sans](https://github.com/googlefonts/Pixelify-Sans) is bundled locally under the [SIL Open Font License 1.1](angysync/web/vendor/pixelify-sans-OFL.txt).
