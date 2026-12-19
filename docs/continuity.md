# Try a workspace handoff with Core

[Thai walkthrough](continuity.th.md) · [HTTP API](api.md) · [Local setup](quickstart.md)

Use the [hosted workspace](https://angysync.org/) for the browser dashboard, or [run Core yourself](quickstart.md) for the CLI, stdio MCP and HTTP API. Use the same revision for a self-hosted provider and both developers. Each teammate needs a separate membership and a one-time agent link. Check that `angysync agent --help` includes `brief`, `remember` and `sync`. With uvx, run `uvx --refresh --from git+https://github.com/Combine1234/AngySync.git angysync agent --help` once to refresh a cached installation.

Start with two test memberships and matching, clean Git checkouts. Pick files you can share with the entire workspace. An agent edits its local files. The provider keeps a verified draft until a member submits it to Studio. Your team chooses when to commit or push to Git.

## Pair each workstation

1. On the hosted service use **Connect agent**. For Core, request a single-use code as the member with `POST /v1/agent-links`. Build the link locally with the provider origin, `/connect/codex#` and that code. Each developer needs a separate link. Keep the link out of logs, source files and shared messages.
2. Run these commands at the root of the corresponding test checkout. Paste the link into the hidden prompt. The Codex option writes project-local configuration. For Claude Code use `/connect/claude#`, omit `--codex` and configure the returned stdio command in that client.

```sh
angysync pair --codex --flow
angysync agent status
angysync agent remember --device Desk --folder src
```

3. Check the room ID, public device nickname and relative folders. Repeat the last command with `--confirm` to request approval. Verify the matching device ID and folder list in the member's `GET /v1/brief` response. Within ten minutes, approve that request with `POST /v1/devices/{id}/approve`. Omitting the folder list leaves draft syncing disabled.
4. Open the configured MCP client or run `angysync agent watch`. Check `angysync agent brief` before selecting work. A new session on an approved computer has no file selections until a member chooses them.

## Set a Master Goal

Use member authorization for the review actions below. Keep member keys in the trusted member client. An agent can propose a change through MCP with `propose_goal`. The owner makes the decision or opens a ballot.

Send this body to `POST /v1/goals`. Set `base` to the current goal version, or zero for the first proposal.

```json
{
  "base": 0,
  "title": "Resume interrupted uploads",
  "scope": "Upload handler and regression tests",
  "criteria": "A retry sends only the missing bytes",
  "reason": "A teammate needs to finish the network test"
}
```

Use the returned ID in `POST /v1/goals/{id}/approve`, `/reject` or `/vote`. A ballot accepts one `/yes` or `/no` per eligible member. It closes after 24 hours or once everyone eligible has voted. Approval requires more than half of eligible members. Removal before closure takes the member out of the count.

The brief lists up to twelve unseen updates per page. Acknowledge the page you reviewed with `POST /v1/brief/seen` and `{"through": 123}`, using its actual `cursor`. If `more_changes` is true, read the next page. Prompt sharing is a separate personal setting.

## Complete one handoff

All paths in this table start with `/v1`. Keep the member session separate from the task credential. The watcher handles data transfer with its task credential.

| Step | Member request | What to check |
| --- | --- | --- |
| Choose work | `POST /drafts` with `{"job":"SENDER_JOB","title":"Retry upload","paths":["src/api.py","src/test_api.py"]}` | Use the job on the approved device. Select only files the team may read. |
| Verify | `GET /brief`, then `GET /drafts/{id}/diff` | Check the file list, batch ID, revision and latest reported result. A warning or partial upload can leave a newer edit on the sender. |
| Pause | `POST /drafts/{id}/pause` with `{"job":"SENDER_JOB","revision":2,"note":"Check the retry offset","outcome":"failed"}` | Use the revision you just reviewed. The last complete batch remains available after the sender leaves. |
| Take over | `POST /drafts/{id}/take` with `{"job":"RECEIVER_JOB","revision":3}` | Read the new revision first. Wait for the receiving job to become holder and its `installing` warning to clear. The watcher confirms after every file is in place. Resolve any other warning before editing. Cancel a pending request with `/cancel` and the same body. |
| Submit | `POST /drafts/{id}/publish` with `{"job":"RECEIVER_JOB","revision":5,"goal":1}` | Review the latest diff, goal and test result. Supply the current values. Only a successful submission updates Studio and ends the task. |

If the goal changed, explicitly acknowledge the change with `reviewed` set to true. A failed test requires a separate `confirm_failed` acknowledgment. A new batch resets the recorded test result. These fields record a person's decision. Never set them automatically on a retry.

## Reservations during draft review

A draft can reuse a reservation that its job already holds. Pausing or discarding the draft releases only the reservations the draft created. Releasing and claiming the same path again gives it a new ID. Discarding an older draft leaves that new ID alone. Older databases cannot prove which reservations a draft created. Those reservations stay with the job until explicitly released, expired or finished.

To hand over a pre-existing claim, a member can pause with a reviewed `file_request` containing the exact `lease` and `requester`. The provider rechecks that request and releases just that additional lease. Check the inbox before taking over. Publishing ends the job and releases all its reservations.

A draft cannot list both a file and a path below that file. The brief checks parent folders and children for conflicts using the same rules as resume.

## Check each connection

A redeemed link creates a task. Run `angysync agent status` in the same project and find its `signal`. A watcher can sync selected drafts. A separate MCP check-in confirms the bridge process. Only explicit progress, file requests and tool reports indicate recent activity. A model may still be idle.

For a combined device signal from an older client, refresh once with `uvx --refresh --from git+https://github.com/Combine1234/AngySync.git angysync agent ask --help`. Check for `--lease` and restart the project’s existing MCP process or watcher. Check the workspace and task number before resuming.

## Recovery checks

- The watcher sends only selected UTF-8 source files under approved folders. The limits are 100 files per batch and 2 MiB per file. Review existing local edits before using `angysync agent sync --include-existing`. Keep credentials and personal data outside shared folders.
- If a conflict occurs, keep both copies. Check Git HEAD, staged changes, local deletions and Studio versions before retrying. Re-read the brief after a conflict. A Studio version change can require a new draft.
- After the old reservation expires, the first eligible client whose entire handoff succeeds gets the files. After returning offline, the previous editor can use `angysync agent compare DRAFT_ID --save` to save a private copy of differences, even after submission.
- Finishing releases the job. To end remembered access, use member authorization for `DELETE /v1/devices/{id}`, then run `angysync agent forget` in the original project. Keep the project-local Flow hooks only on machines that should report workspace activity.
