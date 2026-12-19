# AngySync API · v1

[Home](../README.md) · [Operating a provider](provider.md)

The HTTP server exposes `GET /health` and a machine-readable [OpenAPI schema](http://127.0.0.1:8844/openapi.json). All paths below start with `/v1`. Use the same origin for every member of a workspace. Remote clients must use HTTPS. Times are Unix seconds. IDs are opaque. Error responses use a `detail` field. Request bodies normally have a 64 KiB limit. Upload chunks and task image outputs allow 8 MiB. The Studio save envelope allows 2 MiB of JSON with at most 256 KiB of decoded UTF-8 text. Send a fixed Content-Length.

## A complete client in Python

Use a member token from the CLI or a tab that opened with a member token. A password session cannot display the key. This example prompts for it without writing it into the shell history. It posts only a short description, paths and an optional coordination message.

```python
from getpass import getpass
from uuid import uuid4
import httpx

headers = {"Authorization": "Bearer " + getpass("Member token: ").strip()}
with httpx.Client(base_url="http://127.0.0.1:8844/v1/", headers=headers) as api:
    state = api.get("state").raise_for_status().json()
    print(state["room"]["name"], state["jobs"])
    job = (
        api.post(
            "jobs", json={"title": "Review cart rounding", "agent": "Example", "ref": uuid4().hex}
        )
        .raise_for_status()
        .json()
    )
    prefix = "jobs/" + job["id"]
    try:
        result = (
            api.post(prefix + "/claim", json={"paths": ["src/cart.py"], "atomic": True})
            .raise_for_status()
            .json()
        )
        if result["ok"]:
            print("Granted", result["acquired"])
        else:
            print("Wait", result["blocked"])
            print(api.get("inbox", params={"job": job["id"]}).raise_for_status().json())
    finally:
        api.post(prefix + "/finish").raise_for_status()
```

## Browser accounts

These endpoints support the [dashboard sign-in flow](workspace.md#first-sign-in). Password setup requires an existing membership. A provider can allow first-time Google sign-in to provision an independent owner membership. Joining an existing project requires an invitation.

| Endpoint | Request and response |
| --- | --- |
| `POST /auth/account` | With the original membership, send `username` and `password` once. Returns 201 with `member` and `username`. A duplicate account or username returns 409. |
| `POST /auth/login` | Send `username` and `password` as JSON. Sets an HttpOnly cookie and returns the membership ID and username. Incorrect credentials return 401. Observe `Retry-After` on 429. |
| `GET /auth/session` | Returns `member`, `username` (nullable), `browser`, `devices` and `google` with `enabled` and a nullable `email_hint`. |
| `POST /auth/password` | Send `current` and `password`. A successful change ends all browser sessions. |
| `POST /auth/logout` | Ends the current browser session and clears its cookie. |
| `POST /auth/logout-all` | Ends the original membership's browser sessions on all devices. |

Username matching uses Unicode normalization and case folding. Use 3–48 letters, digits, dots, underscores or hyphens with at least one letter or digit. New passwords accept 15–256 characters. A session lasts up to seven days, with twelve sessions per membership.

For login, logout and requests authenticated with a cookie, send `X-AngySync-Client: web` from the same origin. Serve remote sites over HTTPS and preserve the public host header at the proxy. The dashboard sends `X-AngySync-Member` with the original membership ID so a tab opened under another identity must sign in again.

Browser clients use the original session for `/auth/*` and `/projects` routes. Creating, joining or opening a project in this mode returns membership metadata without a token. For project data operations, set `X-AngySync-Project` to the linked **membership ID** (`id`), or omit it for the home project. The server checks the active link every time. An ended link returns 403 and `X-AngySync-Project-Ended: 1`. A bearer client uses a project token instead. Do not mix these modes.

### Optional Google sign-in

Use the [configured dashboard](google.md) on the registered origin. Send `X-AngySync-Client: web`, the original browser cookies and the browser's matching `Origin` on POST. A challenge lasts ten minutes and authorizes one attempt. Never include a credential in a URL, CLI argument, log or AI prompt.

| Endpoint | Request and response |
| --- | --- |
| `GET /auth/google` | Returns `enabled` for this origin. When `enabled` is true and `invite_only` is false, verified Google identities can create private workspaces. |
| `POST /auth/google/start` | Sets a temporary HttpOnly cookie and returns `client_id` and `nonce` for the Google button. |
| `POST /auth/google/login` | Send `nonce` and Google's signed `credential`. A linked member receives a browser cookie and `member`. On first sign-in, a host with registration enabled creates a private workspace and also returns `created: true`. Invitation-only hosts return 403 for unlinked accounts. |
| `POST /auth/google/link/start` | Authenticate as the original member. Send `current` with the existing password or `{}` if there is no password. Returns a challenge bound to that sign-in. |
| `POST /auth/google/link` | With the same membership and browser, send `nonce` and `credential`. Returns `linked` and `email_hint`. Duplicate links return 409. |
| `POST /auth/google/unlink` | Confirm `current` with the existing password. This removes the link and ends every browser session. It also works when the provider has been disabled. |

## Community

| Method and path | Purpose | Access |
| --- | --- | --- |
| `GET /community` | Returns `survey` and `donation_url`. Defaults are `false` and `null`. | Public |
| `POST /community/survey` | Counts fixed choices on an enabled host. A repeated receipt within 24 hours returns the same success without adding votes. | Same-origin form with `X-AngySync-Client: web`, no credentials needed |
| `GET /community/results` | Returns `total` and `counts` grouped by question and choice. Missing choices have zero votes. | Designated owner in the configured project |

The [survey guide](community.md) covers opt-in configuration, rate limits and privacy. The [request schema](../angysync/community.py) defines the accepted choice codes.

## Partnership inquiries

| Request | Contract |
| --- | --- |
| `GET /contact` | Public. Returns `open`. The form lives at `/sponsor/` outside the API prefix. |
| `POST /contact` | Same-origin form with `X-AngySync-Client: web`. Send a random 32-character lowercase hex `receipt`, `topic` (`sponsor`, `project` or `other`), `name`, `email`, optional `organization`, a 10–2,000 character `message` and `consent: true`. Returns a `reference`. Reuse the receipt only when retrying the same submission. |
| `GET /contact/inbox` | Designated owner only. Filter by `closed` (default false) and `skip`. Returns open and closed counts and up to 15 items. |
| `POST /contact/inbox/{uid}` | Designated owner. Send `{"closed":true}` to close or `false` to reopen the item. |
| `DELETE /contact/inbox/{uid}` | Designated owner. Permanently delete the inquiry. |

Inquiries and survey data are separate. The service stores inquiries for manual follow-up. No email or payment is issued by these routes. [Operator settings and data handling](community.md)

## Identity and messaging

| Request | Contract |
| --- | --- |
| `POST /workspaces` | Operator bearer key. JSON `{"name":"Studio","display":"Mai"}`. Returns the owner's `id`, `token`, `room`, `role`, `display` and workspace `name` once. |
| `POST /invites` | Owner bearer. Returns `invite` and `expires`. The invite expires in an hour or when used. |
| `POST /join` | No bearer. JSON `{"invite":"…","display":"Beam"}`. Returns a new member token once. |
| `GET /projects` | Returns active `projects`, the original `account` and owner-only `deleted` entries with `expires` timestamps, without tokens. On managed installations `slots` describes `used`, `max`, `bytes` and `primary`. A standard self-host returns `slots: null`. |
| `POST /projects` | Member bearer. JSON `{"name":"Orbit"}`. Creates a project with the caller as owner and returns the membership and token. Hosted accounts create and join from their primary membership, up to three active memberships including home. [Storage policy](provider.md#storage-policy) |
| `POST /projects/join` | Member bearer. JSON `{"invite":"join_…","display":"Beam"}`. Links a project using the same one-use invitation as `/join`. Duplicate membership or display name rolls back redemption. |
| `POST /projects/{room}/rename` | Owner only. Send `name` and optionally `previous` to reject a stale edit. |
| `POST /projects/{room}/delete` | Owner only. Send the exact current `name` to confirm. Releases the slot and revokes room access, invitations and agents immediately. Returns `room`, `deleted` and `expires`. |
| `POST /projects/{room}/restore` | Owner only, strictly before `expires`. Optionally send `name` to resolve a collision. Returns `room`, `name` and the display names to `reinvite`. A hosted owner at capacity gets 409. |
| `POST /projects/{room}/open` | Original member bearer. Returns the linked membership and its token. Returns 404 for an inaccessible room. Use the returned bearer for that project's files, jobs, agent pairing and messages. |
| `DELETE /members/{member_id}` | Owner only. Revoke the member and invalidate active reservations. Already downloaded data cannot be recalled. |
| `GET /overview` | Compact room, member, role, prompt-sharing preference, active job roster, counts of live reservations and pending questions, and the approved goal's version and title. Use the brief for the complete goal and the state for lease details. |
| `GET /brief` | Complete goal, activity and open work. With `?after=N` the changes page starts after event N and echoes `page_after`. Follow `cursor` while `more_changes` is true. Each page contains up to 12 consecutive visible changes, newest first on the page. Reading does not advance the membership's `seen` position. |
| `POST /brief/seen` | Send `{"through":N}` to advance the member's shared read position through at most the current unread page. |
| `GET /state` | Caller identity, members, room, active jobs, live leases, server time, storage, `hosted`, the calling membership's `share_prompts` preference, pending question count, `demo_agents` and the optional tunnel `public_url`. Jobs include optional source/device/model/mode labels and a `bridge` flag for a check-in within 20 seconds. |
| `POST /messages` | JSON `{"text":"Use grandTotal in cents","to":null}`. Use a member ID instead of null for a direct message. Up to 2,000 characters on one line. |
| `GET /messages` | Latest 60 visible messages by default. Send `after=CURSOR` to read forward. Use `limit` from 1 to 200. Keep the last returned cursor to reconnect. |

For CLI and API clients, use `Authorization: Bearer MEMBER_TOKEN` for member operations. The server derives the workspace from the authorized membership. Names are unique among active members of one workspace. Direct messages are visible through the API only to sender and recipient. The operator can read stored data.

Keep your original token private. It can reopen every project you linked through it. A linked project token cannot open its parent or siblings. Membership and revocation are per room. Use a scoped agent link for a single task. A merge reads an immutable source file using its own bearer and uses the upload protocol with the reviewed destination version and destination bearer.

A deleted home membership can still authenticate and use the project directory. Room requests return HTTP 410 and `X-AngySync-Workspace-Removed: 1` while access is unavailable. Use the [retention guide](provider.md#workspace-retention) for the seven-day cutoff.

### Connection signals

`GET /state` and `GET /brief` include a per-job `signal`. The fields `mcp`, `watch` and `legacy` use `unknown` until a check-in, `online` for under 45 seconds, `late` from 45 seconds and `offline` at 90 seconds. Each has a matching `_at` timestamp. `work` and `work_at` describe recent explicit activity. Treat all signals as client reports. The compatibility fields `bridge`, `last_sync` and `connection` include untyped clients and cannot establish MCP presence on their own.

After an hour of inactivity, look for unfinished agent jobs under `quiet_jobs` in `/state`. Never infer a lease from a task. Only live `leases` are authoritative.

## Jobs, conflicts and handoffs

| Request | Contract |
| --- | --- |
| `POST /jobs` | `{"title":"Build cart","agent":"Codex","ref":"turn-42"}`. Register early. The optional per-member ref is an idempotency key. A fresh human request needs a fresh ref. Returns `id` and workspace-local `seq`. |
| `POST /jobs/{job}/plan` | `{"role":"Backend","title":"Calculate totals"}`. Publish a short summary without changing prompt order. |
| `POST /jobs/{job}/subagents` | Upsert a child on your active task. Send `{"ref":"qa-1","agent":"Reviewer","task":"Check keyboard navigation","status":"running","progress":"Checking the project list"}`. Reuse the same ref for updates. |
| `POST /jobs/{job}/claim` | `{"paths":["a","b"],"atomic":true}`. Up to 128 paths. Returns `ok`, `acquired` and `blocked`. Each blocked entry has the reserved `path` and the `requested` path it overlaps. Use `atomic:false` for independent edits only. |
| `GET /inbox` | Live conflicts grouped by job pair and `holding`, ended waits and pending offers. A folder request tracks each blocking lease from that attempt. Each pair alerts the later job. A retry notice appears once all recorded blockers have ended. Always claim again before writing. Use `?job=ID` to limit decisions to the caller's job. Account-wide handoffs are omitted when filtered. |
| `POST /jobs/{job}/heartbeat` | `{"leases":["LEASE_ID"]}`. Renew only the listed live lease IDs for 120 seconds. Confirm that the response includes each expected ID in `renewed`. |
| `POST /jobs/{job}/release` | Same input as heartbeat. Both endpoints reject more than 128 IDs with HTTP 422. Release keeps the job open and returns `{"released":1}` for one removed lease. Repeated, expired and other jobs' IDs add nothing to the count. |
| `POST /jobs/{job}/finish` | Release reservations, clear outgoing waits and close the job. Repeated finish is safe. |
| `POST /handoffs` | `{"lease":"LEASE_ID","to":"MEMBER_ID"}`. The current holder remains responsible until acceptance or expiry. |
| `POST /handoffs/{offer}/accept` | Recipient only. Send `{"checked":true}` after checking the local copy. Returns the target job and a new lease. A general offer creates a job. Old lease IDs are invalid. HTTP 409 preserves the offer when a parent or child reservation would overlap. Release the conflicting reservation before retrying. |

A busy claim intentionally returns HTTP 200 with `ok:false`. Only the `acquired` entries grant permission. A failed atomic batch grants no new paths. Read-only work needs no reservation. All members must agree on matching project roots. Path comparison uses slash separators, Unicode normalization and case folding. The service treats a whole file as a unit, even across Git branches. A reserved folder covers every path below it, and a folder is busy while another job holds anything inside.

The first committed claim holds the path. The larger registration sequence in the conflicting pair receives the human notification, including when that member already holds the lease. For example, job 42 can claim faster than job 41. Job 41 receives a machine-readable busy result and job 42 sees a decision in the inbox. Job 43, unrelated, sees neither alert. The inbox shows current state.

Each conflict has an opaque `id`. Use `job` and `other_job` to identify the pair. When both jobs wait on each other, the later job gets two entries with distinct IDs. Paths that job needs appear first. For example, if A started first and holds `A.py` while B holds `B.py`, B sees `holding: false` for `A.py` followed by `holding: true` for `B.py`. A release removes only the affected paths from live conflicts.

The `available` list means the lease that blocked the request ended. A third job may already hold the path. Verify your copy, claim again and wait for the path to appear in `acquired` before writing. When both jobs are waiting, agree which file to release first. Reading the inbox leaves all reservations intact.

Both participants see `file_requests` with the exact holder, requester, path, lease and any linked question ID. A scoped job sees only its own requests, including in `POST /jobs/{job}/receive`. To ask about a blocked claim, send the `lease` with `to` and `text` in `POST /jobs/{job}/ask`. A changed wait or duplicate open question returns 409. Read the new state before retrying.

A member may include the exact `waiting_job` in a handoff offer. Acceptance rechecks the wait and transfers the reservation to that task. Files covered by an active draft require the draft workflow. The reservation API never writes to a local checkout.

## Work history

`GET /activity` returns `updates` in reverse order and a `before` cursor for the next page. The default `limit` is 30 and the allowed range is 1–100. A null cursor means the last page. Use `job` for an ID or task number and `q` for a task number prefixed by `#`, a name, title, agent, device, mode or model. URL-encode `#` as `%23`. Search accepts up to 120 characters.

| Example | Result |
| --- | --- |
| `GET /activity?view=updates&job=4` | Public milestones for task 4, including start, progress and finish when recorded. |
| `GET /activity?view=finished&limit=10` | Last known state for each of the ten most recent completed tasks. |
| `GET /activity?view=mine&q=uploads` | Latest state per task for the caller, filtered by text. |

Upgraded workspaces have a `snapshot` for a task that predates the log. Use the job ID with `GET /exchanges` to read the associated questions and replies.

## Task-scoped pairing

| Request | Contract |
| --- | --- |
| `POST /agent-links` | Member bearer. Returns a single-use `code`, `expires`, `ttl` (600 seconds) and a non-authorizing `pair_ref` for matching the resulting job in the issuing member’s view. Replaces this member's unused link. |
| `DELETE /agent-links` | Member bearer. Cancel your outstanding unused link. |
| `POST /agent-pair` | No bearer. Send `{"code":"…","agent":"Codex"}` and optional `mode`, `device` and `model` labels. Add `room` with the workspace ID you expect to get HTTP 409 for a different workspace without using the link. Atomically consumes the link, creates one job and returns its `id`, `seq`, `agent`, `expires` and a scoped `token` once. |

The browser builds a private URL with the code in the fragment. A GET of the setup guide contains no credential or workspace data. The scoped bearer allows `GET /state`, `GET /overview`, `GET /brief`, work and exchange history, `GET /inbox?job=ID` and the addressed job's plan, prompt, events, outputs, subagents, claim, heartbeat, release, ask, receive, continue, answer, sync and finish operations. It expires after 24 hours or when the task ends or the member is revoked. Web clients can end an agent session with the existing job finish route. The optional `mode` and `model` fields on a plan update the displayed labels. Pairing cannot turn on prompt sharing or grant Studio, inbox administration or general file access.

## Agent exchanges

Use full job IDs in API calls. A member may ask or reply only as one of their own active jobs. Exchanges are visible **within the workspace** and survive the end of a job. Direct messages remain separate. Jobs can include optional `source` (`web`, `cli`, `mcp`, `codex-hook` or `api`), `device`, `model` and `mode` fields at creation. The client supplies these labels. The bearer credential determines the member and workspace.

| Request | Contract |
| --- | --- |
| `POST /jobs/{job}/ask` | Send `{"to":"OTHER_JOB_ID","text":"What is the response field?","via":"api"}`. Returns HTTP 201 with the integer question `id` and status `waiting`. |
| `GET /jobs/{job}/questions?wait=20&after=98` | Return up to 50 open incoming questions after the supplied ID. Wait 0 to 20 seconds without acknowledging questions. When `more_questions` is true use `questions_after` as the next `after`. Only the addressed job may use a task grant here. |
| `GET /jobs/{job}/updates?cursor=...` | Omit the cursor for the initial snapshot. Reuse the opaque cursor to check for changes to plans, claims, permissions and questions. Routine renewals leave the cursor stable. Expiry, release, replacement, partial votes and handoff offers visible to the member also cause changes. Task grants cannot see member offers. A read neither renews leases nor acknowledges questions. |
| `POST /jobs/{job}/receive` | Mark only the returned page of up to 50 open questions received. Use `?after=N` with the returned `questions_after` when `more_questions` is true. The latest 20 exchanges are independent of this cursor. Questions involving idle jobs remain in history and leave the actionable inbox until both jobs are active. |
| `POST /jobs/{job}/answer` | Send `{"question":1,"text":"Use grandTotal.","via":"api"}`. A second answer or an inactive sender returns 409. Only the addressed job can reply. |
| `GET /exchanges` | Latest 30 by default. Optional `job`, `question`, `q`, `mine=true` for questions addressed to your jobs, `pending=true`, `unresolved=true` for closed questions without a reply or continuation, `limit` from 1 to 100, and the previous response's `before` for older pages. Reading history does not acknowledge receipt. |
| `POST /jobs/{job}/continue` | Send `{"question":1}` to pick up an unanswered closed question as its original recipient while the sender is active. The original sender may include `"to":"ACTIVE_JOB_ID"` to follow up with the same member. Returns 201 with a linked question. An original exchange can be continued once. |
| `GET /exchanges/activity` | One link per active pair, prioritizing unanswered exchanges, and the five most recent changes in the room. |
| `POST /jobs/{job}/sync` | Pass `{"channel":"mcp"}` for a bridge or `{"channel":"watch"}` for a file watcher. An empty request keeps legacy behavior. A watcher only checks in. On bridge connection, ask up to eight recently connected peers for their plans, at most once per pair. The receiving bridge gets plan `requests`, its published `plan` and `reserved` count. It submits a summary through `answer` with `via` set to `bridge`. |

Question and answer bodies accept one line up to 2,000 characters. `via` defaults to `api` for explicit exchanges and also accepts `web`, `cli` or `mcp`. Only a plan exchange accepts a `bridge` answer. The statuses are `waiting`, `received`, `answered`, `idle` and `closed`. No exchange grants a reservation or executes commands.

## Activity flow

All project members can read Flow. A paired grant can publish only against its assigned job. Pass opaque job IDs to the API, even if the dashboard displays a short task number.

| Request | Contract |
| --- | --- |
| `GET /flow` | Optional `job`, `member`, `kind`, `before` and `limit` (1–100, default 60). Returns events, tasks, the next `before` cursor and `share_prompts`. Use the first page again for live updates. |
| `POST /flow/preferences` | A member sets their own `{"enabled":true}` or `{"enabled":false}` in this project. The initial value is false. |
| `POST /jobs/{job_id}/prompt` | Send `text` up to 6,000 characters, with optional per-turn `ref` for deduplication. Check the member's preference before transmitting. The server rechecks and may return `shared: false`. |
| `DELETE /flow/prompts/{uid}` | Withdraw one of the caller's shared prompts by event ID. |
| `POST /jobs/{job_id}/events` | Send `kind` (`process`, `test`, `image`, `file`, `git` or `review`), `label`, `status` (`running`, `waiting`, `done` or `failed`), optional `progress` (0–100), `detail` and an active `file_id` in this room. |
| `POST /jobs/{job_id}/outputs?name=cover.png` | Send `application/octet-stream` with a PNG, JPEG, WebP or GIF of up to 8 MiB. Use a new single filename. Returns the version created under `outputs/task-<number>/`. |

## Studio and GitHub

Studio reads and writes workspace versions. A member can browse the pinned source and import files. Only the project owner can connect, refresh or disconnect a repository. Include `job` on a save, import or processing request to associate an active task you own.

| Request | Contract |
| --- | --- |
| `GET /repository` | Current `repository` or null and the import limit in `max_bytes`. |
| `POST /repository` | Send `repo` (a public GitHub URL or `owner/repo`) and optional `branch`. Include the expected 40-character `previous` head when replacing or refreshing an existing source. |
| `DELETE /repository?head=SHA` | Remove the matching source. Published files remain. |
| `GET /repository/tree` | List compatible regular files for the pinned commit. Filter with `q` and page with `skip`. |
| `POST /repository/import` | Send `head`, `path` and `base`. Fetch and verify one file before creating a workspace version. |
| `GET /studio/files` | Search the latest published versions using `q` and `skip`. Check `more` before paging. |
| `GET /studio/version/{file_id}` | File metadata, latest version and any GitHub origin. |
| `GET /studio/text/{file_id}` | UTF-8 contents up to 256 KiB. |
| `GET /studio/preview/{file_id}` | Image preview after validation and decoding. |
| `POST /studio/save` | Send `path`, UTF-8 `text` and `base`. Returns a new version. |
| `POST /studio/process` | Send `source` (version ID), destination `path`, `base` and `operation` (`format-json`, `csv-json`, `normalize`, `thumbnail` or `webp`). Returns the result as a version. |

For a new path use `base: 0`. For an existing path supply the last version number you reviewed. On HTTP 409, preserve your draft and inspect the latest version. On HTTP 429, wait before retrying. [Worked examples and file limits](studio.md)

## Versioned file transfer

1. Read `GET /files?path=assets%2Fscene.blend`. Versions are newest first. Review the latest before updating. Omit `path` to get one latest version per path. Page with `limit` (1–500) and `skip`. Use `next_skip` until it is null. Results exclude Trash. Check `can_manage` on the latest version and the response's `trash_count`.
2. Compute the full SHA-256 locally. Send `POST /uploads` with `path`, `size` in bytes, lowercase hexadecimal `sha256`, `base` (0 for new, otherwise the reviewed integer version) and optional 7–64 digit hex Git `revision`. The reply includes `id`, `offset`, `chunk_bytes` and `expires`. Repeating identical metadata as the same member resumes the upload.
3. Send `PATCH /uploads/{id}` with `Content-Type: application/octet-stream`, `Upload-Offset: N` and up to 8 MiB of bytes. Wait for the returned `offset` before advancing. After a lost response, repeat step 2 instead of guessing. Do not send parallel chunks for a single upload.
4. Send `POST /uploads/{id}/complete`. Allow time to hash the entire file. Only a matching hash, current base and no competing member's reservation allow publication. The result includes an immutable `id`, path, author, version, digest and size.
5. Download via `GET /files/{id}` using a member bearer token. Range requests are supported. Verify the complete file against the metadata `sha256` before replacing any local work. `GET /uploads` and `DELETE /uploads/{id}` list and cancel the caller's pending transfers.

### Trash and recovery

Only the project owner or the member who published every version of a path can move, restore or permanently delete its history. These actions need a member session or token. Paired agents cannot manage Trash.

| Method and path | Effect |
| --- | --- |
| `POST /files/{id}/trash` | Pass the latest file ID. Moves all versions out of file lists and downloads. Returns a new trash entry `id` for this move. A stale head, pending upload or conflicting reservation returns 409. |
| `GET /trash` | List entries with `limit` and `skip`. Returns `files`, newest deletion first, and `more`. Entries include the path, version count, total bytes, who moved it, deletion time, `can_manage` and `purging`. |
| `POST /trash/{id}/restore` | Restore the entire history by trash entry ID. Resolving a path conflict is up to the caller. An occupied path returns 409 without overwriting anything. |
| `DELETE /trash/{id}` | Permanently remove this entry and its stored objects. Confirm the path and all versions with the user first. If a file is busy, close downloads and retry the same request. An entry marked `purging` can no longer be restored. |

Trashed versions count toward the quota until permanently deleted. Moving a restored history to Trash again assigns a different entry ID so an old confirmation cannot remove it.

Typical failures are 401 for invalid membership, 403 for missing permission or invalid invitation, 404 for inaccessible objects, 409 for stale base or offset, 413 for size or quota, 422 for invalid data or checksum and 507 for storage failure. Never silently retry a stale-base publication with a newer version number.
