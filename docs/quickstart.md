# Run AngySync Core locally

[ภาษาไทย](local.th.md) · [Use the hosted service](service.md) · [API reference](api.md)

This repository ships a terminal client, an MCP bridge and an HTTP API. Your files stay on your host. For the browser dashboard, [use the managed service](service.md). Its accounts and storage are separate.

## Keep the room

Install [uv](https://docs.astral.sh/uv/) and Git. Start a persistent host in your first terminal.

```sh
uv tool install --from git+https://github.com/Combine1234/AngySync.git angysync
angysync host --name "Pilot" --as Mai
```

In a second terminal on that machine, run the owner commands from your project folder.

```sh
angysync --local map
angysync --local workspace list
angysync --local map --watch
```

The last command refreshes until Ctrl+C. `angysync --local open` also displays the terminal map. The host listens on `127.0.0.1:8844`. Its root returns JSON and `/openapi.json` describes the API.

![Terminal map showing two agents, a reservation and an answered question](images/core-terminal.png)

Stop the host with Ctrl+C in the first terminal or run `angysync host --stop`. Restart with `angysync host`. Back up `~/.angysync/host` privately while stopped. Protect the owner key.

## Connect a local agent

Use `angysync --local mcp` as the stdio server command with the project root as its working directory. This runs with the local owner's membership. For a single task, request a private, one-use link instead.

```sh
angysync --local agent-link codex
```

Use the link privately with the intended client within ten minutes. In its project folder, run `angysync pair --codex --flow` and enter the link at the hidden prompt. For another client use `claude`, `gemini` or `agent` in place of `codex` and omit `--codex` when pairing. [More about MCP](connect-agents.md).

## Run a local demo

```sh
angysync demo --agents --port 8845
```

The demo uses temporary accounts and scripted agents. In a separate, unbound folder run `angysync connect --server http://127.0.0.1:8845` and enter a demo token privately. Run `angysync status` to check the room even if the sample jobs failed to start. Use `angysync map` and `angysync exchanges` to inspect the agents and their replies. Run `angysync leave` to remove the temporary binding. Stopping the demo deletes its data.

## Invite a teammate

The owner runs `angysync --local invite --link` and shares the result privately. In a separate folder, a teammate runs `angysync join --as Beam` and pastes the whole link at the prompt. Invitations are single-use and expire after one hour. A loopback invitation works only on the same computer. Follow the [provider guide](provider.md#reach-the-server-from-another-computer) to connect across devices.

The teammate runs commands without `--local`. Bindings are stored in the user's AngySync settings outside the Git checkout. A Git remote never grants membership.

## Manage workspaces

```sh
angysync --local workspace create "Review"
angysync --local workspace list
angysync --local workspace bind ROOM_ID ./review
angysync --local workspace rename ROOM_ID "Design review"
```

Replace `ROOM_ID` with the full `room` value from the list. Bind only to an existing unbound folder. The CLI saves the key privately. Commands from that folder address the selected workspace without `--local`.

Owners can run `angysync --local workspace delete ROOM_ID` and enter the exact name to confirm. Everyone loses access immediately, links expire, agents disconnect and unfinished uploads are discarded. To recover within seven days, run `angysync --local workspace restore ROOM_ID`. Add `--name "Recovered"` if the original name is taken. A restore keeps files and history. Create new links for agents. See [retention and backup behavior](provider.md#workspace-retention).

## Try it with a teammate

Two agents need `src/uploads.py`. Codex is recording upload progress. Claude Code needs to add retry logic. See how the second writer can find the holder, ask a question and take a turn without guessing whether the file is free.

Keep the host running. Use two terminals in separate project folders on the same computer. In the first, use the local owner. In the second, use the [teammate you just connected](#invite-a-teammate). This example assumes a new room. Substitute the task numbers from `map` if yours differ.

**1. The owner claims the file.**

```sh
angysync --local start "Build upload API" --agent Codex --device "Studio PC" --mode Build
angysync --local claim 1 src/uploads.py
```

**2. The teammate tries the same path.** Run the commands individually. The second claim should print `"ok": false` and exit with code `3`. Leave the file untouched.

```sh
angysync start "Add upload retry" --agent "Claude Code" --device Laptop --mode Build
angysync claim 2 src/uploads.py
angysync inbox
```

Replace `LEASE_ID` with `blocked[0].lease` from that attempt. The server checks that the same task still holds that reservation.

```sh
angysync ask 2 1 "Can I add retry after you finish?" --lease LEASE_ID
```

**3. The owner replies.** Replace the second `1` in the answer command with the question ID from `receive`. In this exercise the owner can now finish. In a live task finish only after completing the work and dealing with any active draft.

```sh
angysync --local plan 1 "Persist the last confirmed offset" --mode Build
angysync --local receive 1
angysync --local answer 1 1 "Yes. Use the saved byte offset."
angysync --local finish 1
```

**4. The teammate checks the reply and retries.** The reply alone grants no reservation. Check the local copy against the agreed revision and confirm the new claim shows `"ok": true` before editing.

```sh
angysync receive 2
angysync exchanges
angysync claim 2 src/uploads.py
angysync finish 2
```

A manual claim lasts 120 seconds. For a longer exercise, run `angysync --local watch 1` in another terminal while the first task owns the file. If the claim expires, check the current holder and claim again. Reservations coordinate participating clients. They do not lock your filesystem, copy changes or replace Git. Use a [verified draft handoff](continuity.md) to move unfinished changes.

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
