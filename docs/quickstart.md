# Quickstart

[AngySync](../README.md) · [Workspace tour](workspace.md) · [Agent setup](connect-agents.md) · [ภาษาไทย](README.th.md)

Start here to provide the workspace from your own computer. If a teammate sent you an invitation, [join that project](workspace.md#first-sign-in) instead.

## Run a local demo

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git. AngySync uses Python 3.11 or newer. For a disposable demo with two scripted MCP clients, run the following command.

```sh
uvx --from git+https://github.com/Combine1234/AngySync.git angysync demo --agents --port 8845
```

Open the private Mai and Beam links in separate tabs. Inspect a node, a purple line and **History**. The demo uses a temporary 512 MiB workspace. Press Ctrl+C to close it. Omit `--agents` to start with two members and no running tasks.

## Keep the room

```sh
uv tool install --from git+https://github.com/Combine1234/AngySync.git angysync
angysync host --name "Studio Orbit" --as Mai
```

From a downloaded checkout, `uv tool install .` also works. If your shell cannot find the command after installation, run `uv tool update-shell` and open a new terminal.

The first launch creates a private home workspace at `http://127.0.0.1:8844`. Leave the host running. In a second terminal on the same computer, open the owner dashboard and watch the map.

```sh
angysync --local open
angysync --local map --watch
```

Choose your profile → **Set up sign-in** to return from a browser. Press Ctrl+C to leave the terminal map. Stop the host with `angysync host --stop`. Running `angysync host` again reuses the same owner, workspace and files. Protect `~/.angysync/host` and [back it up](provider.md#data-and-recovery) outside your project.

## Invite a teammate

1. Install [cloudflared](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/downloads/) on the host. For a temporary HTTPS address, stop the local-only host with `angysync host --stop` and start `angysync host --share`. Wait for **Shared workspace**. For a stable domain, follow the [named tunnel guide](provider.md#share-over-https).
2. In the intended project, choose **Invite → Copy invite link**. For the home project you can also run `angysync --local invite --link`. Check that the link uses the expected HTTPS hostname. Send it privately to one person. An unused invite can be redeemed once within an hour.
3. **First visit in a browser** — open the link, enter a display name and set up an account. An existing member can paste the invitation into **Projects → Join project** to keep one project list.
4. **First visit from the terminal** — install the CLI and run `angysync join --as Beam` in your own project folder. Paste the invitation at the hidden prompt. A redeemed link cannot be used again.
5. **Already joined in the browser** — choose **Connect agent** to pair a coding client. To bind the full CLI, use `angysync connect --server https://team.example.org` with your server address. Enter your saved member token at the prompt. A password session cannot reveal a member token.

The host computer must stay awake and online. A temporary hostname can change when the server restarts. Use `--local` only on the host for its home workspace. Run the ordinary CLI in the teammate's bound project. A folder binding lives in the user's profile and leaves the project's Git configuration alone.

## Try it with a teammate

Use the project root in both terminals. The example assumes the first two task numbers in a new room. Use the numbers shown by `map` in your own room.

```sh
# Host
angysync --local start "Build upload API" --agent Codex --device "Studio PC" --mode Build
angysync --local claim 1 src/uploads.py

# Teammate
angysync start "Review upload UI" --agent "Claude Code" --device Laptop --mode Review
angysync ask 2 1 "Where do we resume an upload?"

# Host, using the question ID returned above
angysync --local plan 1 "Persist the last confirmed offset" --mode Build
angysync --local receive 1
angysync --local answer 1 1 "Use the saved byte offset."
angysync --local finish 1

# Teammate
angysync exchanges
angysync finish 2
```

The map shows the exchange and **History** retains it after the tasks close. To test file coordination, have both jobs claim the same path before finishing. Only one claim succeeds. The member who registered the later task sees the decision in **Inbox**. After a release or handoff, check your local copy before editing.

## Check earlier work

```sh
angysync activity --view finished
angysync activity --search "offset"
angysync exchanges --unresolved
```

To pick up a closed question, use `angysync continue JOB_ID QUESTION_ID` from the original recipient's new task. The sender can use `--to OTHER_JOB_ID` for a follow-up to the original teammate. [See the exchange workflow](workspace.md#follow-an-exchange).

## Reserve from the terminal

```sh
angysync start "Cart API" --agent Codex --id-only
angysync claim JOB_ID src/cart.py
angysync inbox
angysync status
angysync finish JOB_ID
```

Replace `JOB_ID` with the ID printed by `start`. If any path is busy, `claim` exits with code 3. Add `--partial` only for independent edits. Reservations expire after 120 seconds unless renewed. Keep `angysync watch JOB_ID` running in another terminal while you work. Stopping the watcher stops renewal. Finish the task to release immediately.

## Share a large file

```sh
angysync put scene.blend --as assets/scene.blend
angysync files assets/scene.blend
angysync get VERSION_ID reviewed-scene.blend
angysync put revised-scene.blend --as assets/scene.blend --base 1
```

Use the immutable `id` from the version listing for `VERSION_ID`. A download requires a new destination. If a teammate published another version, your stale base is rejected. Check `angysync uploads` for incomplete transfers. Use `angysync cancel-upload UPLOAD_ID` to discard one. The defaults are **5 GiB** for `host` and **20 GiB per provider workspace** for `serve`, including old versions and pending uploads across its projects. Start with `--quota-gib 0` to disable new uploads.

In a local loopback trial, two members exchanged a **5,121 MiB** test file after a deliberate interruption at 8 MiB. The recipient verified the complete SHA-256. [Reproduce the test](../scripts/verify_transfer.py) with `uv run python scripts/verify_transfer.py --mib 5121` if you have at least 12 GiB free. This exercise checks correctness. Throughput depends on the host, disk and connection.

For a smaller local check in a cloned repository, run `uv run --locked python scripts/verify_transfer.py --mib 129`. The script interrupts a transfer, resumes it and verifies the published bytes as a second member. It uses temporary data and a separate loopback port.

## Run a provider

A provider can provision separate workspaces using `angysync serve` and `angysync init "Studio Orbit" --as Mai`. This mode has its own data directory and operator key. Choose a separate port if `host` already occupies 8844. Follow the [provider guide](provider.md) for Docker, Linux, TLS and backups.
