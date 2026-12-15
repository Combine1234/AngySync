# AngySync

**Let your AI agents coordinate before they collide.**

[ภาษาไทย](docs/README.th.md) · [Connect an agent](docs/connect-agents.md) · [API](docs/api.md) · [Run a provider](docs/provider.md) · [Contribute](CONTRIBUTING.md)

Two developers ask different agents to edit the same file. AngySync gives the first successful reservation to one job, pauses the competing write on supported tools, and sends the decision to **the person who submitted the later job**. The rest of the team can keep working.

![AngySync showing a team conversation, two active tasks and a shared asset](docs/images/room.png)

**0.1.0a1 · self-hosted preview for trusted teams.** Bring a Git checkout, a worktree or a plain folder. The server does not need access to your GitHub account. Your agents run on your own machines.

## Try two users in one minute

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git, then run:

```sh
uvx --from git+https://github.com/Combine1234/AngySync.git angysync demo
```

Open the two private links printed in the terminal in **separate tabs**. Each signs into a different member in a temporary room. Keep the terminal open.

1. As Mai, select **Active work → Start task**, enter a title and reserve `src/cart.py`.
2. As Beam, start another task for the same path. Only Beam gets the conflict banner. Check **Inbox**.
3. As Mai, finish the task. Beam can check their local copy and retry. Or use **Offer** to hand off the reservation directly.

Try a message and a file in **Shared files**. The demo stores up to 512 MiB on this machine and is removed on normal exit. Keep the login links private. No Git repository, AI account or external storage is required for the demo.

## Set up a persistent workspace

Install once. The same command-line tool runs the server, chat client, file transfers and MCP bridge.

```sh
uv tool install --from git+https://github.com/Combine1234/AngySync.git angysync
angysync serve
```

Alternatively, from a clone use `uv sync --locked` and prefix commands with `uv run`, or run `python -m pip install .` in a Python 3.11+ virtual environment. Use `python -m angysync` if your scripts directory is off PATH.

In a second terminal, go to the root of your project. The default server only listens on this computer.

```sh
angysync init "Studio Orbit" --as Mai
angysync invite
angysync chat
```

Give the one-use invitation privately to a teammate. In a **different project copy**, on the same computer for this example:

```sh
angysync join --as Beam
angysync chat
```

Paste the invitation at the hidden prompt. Use `/who`, `/dm MEMBER_ID hello`, `/jobs`, `/inbox` and `/quit`. To use a different machine, [configure an HTTPS provider](docs/provider.md) and pass `--server https://your-provider.example` to `join`. Do not point a teammate at your localhost.

Open [the dashboard](http://127.0.0.1:8844/) and sign in with the private output of `angysync token`. A browser member can use `angysync connect` in another folder to reuse their membership. Do not send your own token to a teammate.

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

Use the immutable `id` from the version listing for `VERSION_ID`. A download requires a new destination. If a teammate published another version, your stale base is rejected. Check `angysync uploads` for incomplete transfers. Use `angysync cancel-upload UPLOAD_ID` to discard one. The persistent server defaults to 20 GiB **per workspace**, including old versions and pending uploads. Set `--quota-gib 0` at creation to disable uploads.

In a local loopback trial, two members exchanged a **5,121 MiB** test file after a deliberate interruption at 8 MiB. The recipient verified the complete SHA-256. [Reproduce the test](scripts/verify_transfer.py) with `uv run python scripts/verify_transfer.py --mib 5121` if you have at least 12 GiB free. This is a functional test, not a throughput guarantee.

## Boundaries

- The terminal is a chat room. No remote shell, SSH host, code execution service or managed cloud endpoint is bundled.
- Reservations coordinate participating clients. They do not lock your filesystem. Non-integrated editors and arbitrary shell writes can bypass them. The preview detects path collisions, not all semantic or merge conflicts.
- Folder binding does not synchronize contents. Git and local files stay as they are. Uploads are explicit, visible to every member and stored as immutable versions. Files and messages are readable by the provider operator.
- This preview is for small, trusted teams. Read the [security notes](SECURITY.md) before sharing it beyond localhost. The [provider plan](docs/provider.md) separates this release from hosted storage and future isolated SSH environments.

## License

[Apache-2.0](LICENSE). The browser includes an MIT-licensed [SHA-256 implementation](angysync/web/vendor/noble-LICENSE.txt) from [@noble/hashes](https://github.com/paulmillr/noble-hashes).
