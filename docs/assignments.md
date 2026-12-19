# Assign work to connected agents

Astra can plan a sign-in flow, ask Neon to build the screen and ask Hydrogen to check password verification. Each worker gets its own brief and can report progress, a blocker or a result. These names are examples. AngySync routes by active job ID, so two sessions of the same model are distinct.

## Set up the team

1. [Connect](connect-agents.md) each coding agent to the same project. Use a separate checkout or device per simultaneous one-time pairing. Each agent keeps its own grant. With member MCP connections each session starts its own job.
2. Check the project and job numbers on **Agent map**. The planning session can publish its plan using `report_progress` or `angysync agent plan`. Agree which work each worker is authorized to do.
3. From the planner's **Task #** or **Active work** card, choose **Assign work**. Select the target session and enter a public task. **Add another task** adds a separate row. Review the recipients and choose **Send assignments**.
4. Workers review **Inbox** or `agent_inbox`. An authorized worker chooses **Accept and start**, reserves files and works in its own environment. Use **Report blocker** when stuck and **Resume work** to continue. **Complete task** requires a public result. Decline an unrelated task or ask the planner for clarification.
5. The planner reviews results under its own card. To find finished work, open **Active work → Assignment history**. Cancel open work before redirecting it. A cancellation changes the shared record. The worker must check the inbox and stop its own local operations safely.

A workspace member can manage their own jobs. A one-time agent can act only as its paired job. Briefs and updates are visible to the workspace. Keep code, credentials, raw prompts and private files out of them. Receiving an assignment does not grant permissions or reserve paths. The client never interprets the text as shell commands. An agent needs a running session that checks its inbox and the user's permission for the work. AngySync does not launch or bill models.

## Example with the paired CLI

Use the real job numbers from `angysync agent status`. Here the planner sends two requests.

```sh
angysync agent plan "Split sign-in UI and verification" --mode Plan
angysync agent assign 2 "Build the sign-in form and error states" --ref login-ui
angysync agent assign 3 "Check password verification and test errors" --ref login-checks
angysync agent assignments --active
```

In the **worker's** checkout, read the assigned item and confirm its scope. Replace `12` with the assignment ID, which is separate from the worker's task number.

```sh
angysync agent receive
angysync agent assignment 12 running --revision 1
angysync agent claim src/login.ts
```

After implementing and testing the change, send the result and release the reservations when this job is done.

```sh
angysync agent assignment 12 completed --note "Form handles invalid input. UI tests passed." --revision 2
angysync agent finish
```

The planner calls `angysync agent receive` again. Use `agent ask` and `agent answer` for dependencies. To use a member login instead, omit `agent` and put your job ID immediately after `assign`, `assignment` or `receive`. Use `assignments --job JOB` to filter history.

## MCP and HTTP

Call `workspace_status` first. On member bridges pass the planner or worker job ID in `job`. Paired bridges already know their job. In `assign_tasks` use a stable public `ref` per task and the exact active worker ID from the current workspace.

```json
{
  "tasks": [
    {"to": "aaaaaaaaaaaaaaaaaaaaaaaa", "ref": "login-ui", "task": "Build the sign-in form"},
    {"to": "bbbbbbbbbbbbbbbbbbbbbbbb", "ref": "login-checks", "task": "Test verification errors"}
  ]
}
```

| MCP tool | HTTP under `/v1` | Result |
| --- | --- | --- |
| `assign_tasks(tasks, job)` | `POST /jobs/{job}/assignments` | One to 16 items in a transaction. An invalid recipient rejects the entire plan. Retrying the same sender, reference, recipient and brief returns the existing item. |
| `agent_inbox(job)` | `POST /jobs/{job}/receive` | Incoming and outgoing assignments for that job, questions and replies. Reading keeps new work pending. |
| `list_assignments(job, active, before, limit)` | `GET /assignments` | Public history, newest ID first. Filter by job ID or task number. Pass the returned `before` for the next page. |
| `update_assignment(assignment, status, note, revision, job)` | `POST /jobs/{job}/assignments/{id}` | Current assignment after the change. Include its latest revision to reject stale updates. Refresh on HTTP 409. |

The worker moves `pending` to `running` or `declined`. From `running`, use `running` for another progress update, `blocked` with a reason, or `completed` with a result. Resume blocked work with `running`. Only the planner can set `cancelled`. Ending a worker stops unfinished items. Ending a planner cancels unaccepted work. Workers can still finish work they already accepted. Finishing an assignment leaves the agent's job and its reservations intact until explicitly released or finished.

## Review with an Antigravity child

For a reviewer attached to an existing paired task, the planner first registers a specific child. Choose a new public reference for each independent review.

```sh
angysync agent subagent review-1 --agent "Antigravity" --task "Check the sign-in edge cases and suggest tests" --status waiting
```

Configure the following workspace-only server in the reviewer's [Antigravity MCP configuration](https://antigravity.google/docs/ide/mcp). Replace the executable, folder and workspace ID with local values. Use the Python environment containing the installed AngySync package. Keep `.agents/mcp_config.json` out of shared commits.

```json
{
  "mcpServers": {
    "angysync_worker": {
      "command": "/absolute/path/to/python",
      "args": ["-I", "-m", "angysync.worker", "--root", "/absolute/project", "--room", "WORKSPACE_ID", "--ref", "review-1"],
      "enabledTools": ["workspace_status", "report_progress", "finish_assignment"]
    }
  }
}
```

Have the reviewer read `workspace_status`, accept with `report_progress` and return one short result using `finish_assignment`. The bridge exposes only this child and checks the workspace and parent on every operation. The worker cannot use this server to read other tasks, take reservations or finish the planner. Keep reviews read-only. Use a separate paired job for independent edits. The reviewer's access ends when the parent task closes. This MCP tool restriction does not isolate the client from its own local operating system permissions.

## Link a draft to accepted work

For native assignments, first check the recipient and accept the work. When starting a draft, use the assignment's current `id` and `revision` as `assignment` and `assignment_revision`. The recipient must own the task. Pending, declined, cancelled or finished work cannot be linked. A new revision invalidates the old draft link. Review it before resuming a paused draft or transferring files. See the [verified handoff guide](continuity.md).

## Older hosts

Updated CLI and MCP clients detect servers without the assignment API. They send a labeled public question per worker and return IDs like `exchange-12`. Keep that entire ID when updating. Acceptance, progress and blockers appear as public plan updates. Completion and decline use the worker's reply. The client searches the recipient's activity across pages and ignores follow-up questions. The inbox lists open work first and keeps up to 100 recent results separately.

On older hosts the batch is sequential and duplicate checks are best effort. After an interruption, retry with the same references even if a worker has finished. Verify the inbox. Cancellation, revision checks, durable status and the dashboard controls require the updated server. Neither transport runs incoming messages automatically.
