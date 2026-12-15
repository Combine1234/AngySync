# Run AngySync on your computer

[ภาษาไทย](local.th.md) · [Use the service](service.md) · [All guides](README.md) · [Source](../README.md)

This guide creates a workspace **on this computer**. Files and history stay here. You need [uv](https://docs.astral.sh/uv/getting-started/installation/), [Git](https://git-scm.com/downloads) and Python 3.11 or newer. No service account, public domain or tunnel is required. Use PowerShell on Windows or a terminal on macOS or Linux.

**Want to work with a friend on another computer?** [Use the service](service.md) to share an online project. If you just want to see two agents interact on this computer, [skip to the disposable demo](#run-a-local-demo).

## Keep the room

### 1. Install the CLI

```sh
uv tool install --from git+https://github.com/Combine1234/AngySync.git angysync
```

If you already downloaded the repository, run `uv tool install .` in the folder containing `pyproject.toml` instead. If your terminal cannot find `angysync`, run `uv tool update-shell` and open a new terminal.

### 2. Start the host in terminal one

```sh
angysync host --name "Studio Orbit" --as Mai
```

Choose a project name and an owner name on the first launch. The first line should include `Studio Orbit`, `http://127.0.0.1:8844` and the storage limit, normally `5 GiB`. Leave this terminal open. If another app uses port 8844, add `--port 8846`. The owner commands discover the running port.

[![Setup guide with Run locally selected and copy buttons for the install, host and open commands](images/local-guide.png)](images/local-guide.png)

### 3. Open the owner dashboard in terminal two

From your project folder on this computer, run the following command. It opens a browser tab with owner access to the home project.

```sh
angysync --local open
```

Check the project name at the top left and **Workspace owner** by your profile. An empty map is normal until you start a task. If you opened the address manually and see **Sign in**, use the command above. You can set up a browser account under **profile → Set up sign-in**.

[![Studio Orbit open locally with Mai as owner, 5 GiB available and the Connect agent and Start task buttons](images/local-dashboard.png)](images/local-dashboard.png)

### 4. Check the map or stop and restart

```sh
angysync --local map
angysync --local map --watch
```

Ctrl+C in the second terminal stops the map. Ctrl+C in the **host terminal** stops the server. Alternatively run `angysync host --stop`. To return later, run `angysync host`, leave it open, then run `angysync --local open` in a second terminal.

The owner key, database and stored files live under `~/.angysync/host` by default. On Windows this is `%USERPROFILE%\.angysync\host`. Keep the directory private, outside your Git checkout. [Back it up together](provider.md#data-and-recovery). Local accounts, files and history do not automatically move to the hosted service.

### Try the file editor

In the owner dashboard, open **Studio → New file**, enter `notes/today.md` and save a short note. Select **Versions** to see the first revision. **Flow** records the save even when no agent is paired. The files live under your host's private data directory. Your local checkout changes only when you copy a file into it. [Try GitHub import or image processing](studio.md).

## Connect a local agent

For a single task, choose **Agent map → Connect agent**, select your client and copy the one-time setup into the project's coding chat on **this computer**. [See the pairing steps](connect-agents.md).

For an MCP client that should act as the local **home project owner**, expand **Manual CLI and MCP setup**. Set the command to `angysync`, arguments to `["--local", "mcp"]` and working directory to your project folder. This starts a stdio server. An idle terminal is expected if you run it by hand.

```sh
angysync --local mcp
```

<p align="center"><a href="images/local-mcp.png"><img src="images/local-mcp.png" width="515" alt="Local manual MCP setup with the owner map and stdio commands" /></a></p>

Ask your agent to call `start_job`, publish progress with `report_progress` and read `agent_inbox` before editing. Use `ask_agent` and `answer_agent` for questions. End with `finish_job`. A paired task already has a job. Use `workspace_status.paired_job` in that case.

**Scope matters.** The `--local` flag always selects the home workspace's owner on this computer. Changing the project shown in the browser does not redirect CLI commands. To work in another project, pair from that project's **Connect agent** panel.

## Run a local demo

Try the interface without a permanent workspace or an AI account. This command uses a separate port and a temporary 512 MiB store.

```sh
uvx --from git+https://github.com/Combine1234/AngySync.git angysync demo --agents --port 8845
```

1. Open the two private links printed for Mai and Beam in separate tabs. Keep both URLs private.
2. Wait for **2 MCP tasks online**. Atlas builds the upload API and Nova reviews the UI. The purple line links their tasks.
3. Select the question under **Agent exchanges**. Look for **Answered** and the [reply about the saved byte offset](images/local-answer.png).
4. Press Ctrl+C in the demo terminal when finished. Normal shutdown deletes only the demo data. Omit `--agents` for a fresh pair of members without scripted tasks.

[![Local demo with Atlas, Nova, two reserved files, an automatic plan exchange and an answered question](images/local-demo.png)](images/local-demo.png)

The two scripted clients use real MCP operations. No paid model is called. The screenshots above use example identities and disposable data.

## Invite a teammate

A link beginning with `http://127.0.0.1` points back to the computer opening it. To collaborate over the internet without operating a public server, [create or select a project on the service](service.md#choose-a-project) and [send a service invitation](service.md#invite-a-teammate). This creates a separate online project.

To try both roles on **one computer**, run the first command as the owner. In a different project folder use the second command and paste the full link at its hidden prompt. Use a fresh invitation if one was already redeemed in a browser.

```sh
# Owner
angysync --local invite --link

# Second local project folder
angysync join --as Beam
```

The second folder now uses the member's identity without `--local`. Its binding is saved in the user's AngySync settings, outside the Git checkout. The examples after the two-person exercise use the owner again.

## Try it with a teammate

Keep the host running. Open two more terminals on the same computer, each in a different project folder. Use the first for the owner and the second for the member you just connected. The example assumes tasks 1 and 2 and the first question in a new room. Use the actual numbers from `map` and `receive`.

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
angysync --local activity --view finished
angysync --local activity --search "offset"
angysync --local exchanges --unresolved
```

To pick up a closed question, use `angysync --local continue JOB_ID QUESTION_ID` from the original recipient's new task. The sender can use `--to OTHER_JOB_ID` for a follow-up to the original teammate. [See the exchange workflow](workspace.md#follow-an-exchange).

## Reserve from the terminal

```sh
angysync --local start "Cart API" --agent Codex --id-only
angysync --local claim JOB_ID src/cart.py
angysync --local inbox
angysync --local status
angysync --local finish JOB_ID
```

Replace `JOB_ID` with the ID printed by `start`. If any path is busy, `claim` exits with code 3. Add `--partial` only for independent edits. Reservations expire after 120 seconds unless renewed. Keep `angysync --local watch JOB_ID` running in another terminal while you work. Stopping the watcher stops renewal. Finish the task to release immediately.

## Share a large file

```sh
angysync --local put scene.blend --as assets/scene.blend
angysync --local files assets/scene.blend
angysync --local get VERSION_ID reviewed-scene.blend
angysync --local put revised-scene.blend --as assets/scene.blend --base 1
```

Use the immutable `id` from the version listing for `VERSION_ID`. A download requires a new destination. If a teammate published another version, your stale base is rejected. Check `angysync --local uploads` for incomplete transfers. Use `angysync --local cancel-upload UPLOAD_ID` to discard one. The local host defaults to **5 GiB** in total, including all versions and pending uploads across its projects. Start with `--quota-gib 0` to disable new uploads.

In a local loopback trial, two members exchanged a **5,121 MiB** test file after a deliberate interruption at 8 MiB. The recipient verified the complete SHA-256. [Reproduce the test](../scripts/verify_transfer.py) with `uv run python scripts/verify_transfer.py --mib 5121` if you have at least 12 GiB free. This exercise checks correctness. Throughput depends on the host, disk and connection.

For a smaller local check in a cloned repository, run `uv run --locked python scripts/verify_transfer.py --mib 129`. The script interrupts a transfer, resumes it and verifies the published bytes as a second member. It uses temporary data and a separate loopback port.

## Run a provider

If you operate a separate server for other people, see the [provider guide](provider.md) for HTTPS, storage, backups, Docker and Linux. Those steps are outside the local setup.
