# Changelog

[Open AngySync](https://angysync.org/) · [Product updates](https://angysync.org/updates/?lang=en) · [อัปเดตภาษาไทย](https://angysync.org/updates/?lang=th) · [RSS](https://angysync.org/updates/feed.xml)

## Unreleased

### Core and connected agents

- [Connect a project](docs/auto-connect.md) or keep a new checkout private. [Assign public work](docs/assignments.md) to a specific task and link a draft to its accepted revision. An assignment alone grants no file access.
- A paused or discarded draft releases only its own claims. The draft list checks folder overlaps, and a batch cannot contain both a file and a path beneath it.
- Edit guards reuse the verified paired task. A confirmed finish retires that task’s local grant without removing a replacement session.
- Read only the complete brief or a compact overview from MCP. Page changes, pending questions and shared files. Polls notice partial votes and visible handoff offers without flagging every lease renewal.
- Both CLIs batch large releases and report unconfirmed IDs. Project diagnostics and [offline migration previews](docs/connect-agents.md#check-and-upgrade-one-project) help review launcher pins, hook setup and credential storage.
- The [two-writer example](docs/quickstart.md#try-it-with-a-teammate) and [local benchmarks](docs/benchmarks.md) cover a blocked claim, renewal and a successful retry after release.

## 2026-12-18

### Core and connected agents

- Reserving a folder now covers every path below it. Claims, shared files and drafts all respect the overlap.
- Pairing a folder that belongs to another workspace no longer uses up the link or leaves an unreachable task.
- The optional edit guards work in folders paired by link, using the paired task.
- Codex MCP settings created through uvx start the commit you paired with instead of the latest `main`.
- `agent watch` renews files claimed by separate commands.
- Prompt sharing and drafts accept ordinary prose and source that mentions passwords or tokens. Literal credentials are still withheld.
- Pairing, MCP check-ins, the file watcher and recent agent actions now have separate signals. Open tasks that have gone quiet remain discoverable. Reconnecting preserves the current file owner.
- Both sides of a blocked claim can see the waiting task, holder and path. Use [a reservation-specific question](docs/connect-agents.md#when-two-tasks-need-the-same-file) to agree on the next step. The server checks the reservation again when you send.
- A member can offer a reservation directly to the waiting task. Transferring a draft still requires [a verified handoff](docs/continuity.md) on an approved device.
- Update self-hosted Core and both clients together. Run `angysync agent ask --help` and check for `--lease`, then restart the project MCP client or watcher.

## 2026-12-17

### Hosted service

- **[angysync.org](https://angysync.org/) is the new home of AngySync.** Sign in with your existing account to find the same workspaces, files and history. The previous address now shows a move notice with a link to the matching page. Existing agent connections can keep using their API endpoints.
- Look for the new pixel art logo and open **[Updates](https://angysync.org/updates/?lang=en)** from the sign-in screen or a workspace. The feed is public, so teammates can read it before joining.
- The [one-time tip page](https://angysync.org/donate/) now opens inside the workspace app. Members can review their own payment history there.

### Core and connected agents

- Set a **Master Goal** with completion criteria. Agents and members can propose changes. The owner can approve a change or put it to a vote.
- Approve a device and folders, reconnect, then choose what to resume from the workspace brief. [Try a handoff](docs/continuity.md) with a teammate. Sync a verified draft of selected files and submit it to Studio when it is ready. The draft leaves the shared version and Git history unchanged.
- Flow hooks can reuse the CLI revision cached at pairing time when offline. Self-hosted operators can allow explicit Google sign-in origins during a domain move.

**ภาษาไทย** ใช้บัญชีเดิมที่ [angysync.org](https://angysync.org/?lang=th) เพื่อเปิดงานเดิมได้เลย ตั้งเป้าหมายกลางให้ทีม เลือกงานค้างเมื่อเชื่อมต่อใหม่ และ[ส่งต่อฉบับร่าง](docs/continuity.th.md)ให้เพื่อนทำต่อได้ ไฟล์หลักจะเปลี่ยนเมื่อส่งงานเข้า Studio

## 2026-12-16

- Owners can rename workspaces and recover them from Trash within seven days if they have a free slot. A deleted workspace frees its slot immediately.
- Core now distributes the CLI, MCP bridge and HTTP API. The browser dashboard runs on the hosted service. Read the [English](https://angysync.org/mcp/) or [Thai](https://angysync.org/th/mcp/) MCP setup guide.
- The repository’s Sponsor button opens the [team inquiry form](https://angysync.org/sponsor/?topic=sponsor).

## 2026-12-15

- First-time Google sign-in on the hosted service creates a private workspace. Existing members can [link Google from their profile](docs/google.md) to keep their projects together.

## Earlier preview changes

### Flow and Studio

- Follow tasks, agent exchanges, delegated work, progress, storage changes and saved outputs in [Flow](docs/studio.md). Opt in to prompt sharing separately per workspace and withdraw individual prompts.
- Added project observers for Codex, Claude Code and Gemini CLI, plus MCP tools to report actions and publish selected task images.
- Import selected files from a public GitHub commit. Edit, review versions, keep a copy after conflicting edits, format text and convert images on the host.
- Added an optional [hosted policy](docs/provider.md#storage-policy) with three workspace memberships per account and up to 2 GB per workspace. Standard self-hosted budgets remain configurable.

### Community

- Find the RoboTarn team and business email under **Team & contact**. Hosts can configure an external Ko-fi link when donations open.
- Added a [sponsorship and work inquiry form](docs/community.md) with an opt-in private owner inbox and manual email follow-up.
- Added a [multilingual workspace survey](docs/community.md) with aggregate results and CSV export for a designated owner. Collection is off by default on self-hosted installations.

### Accounts and project history

- The managed service creates a private workspace on first verified [Google sign-in](docs/google.md). Existing members can link their account from the profile. New self-hosted installations can enable automatic registration separately. A team invitation still requires confirmation.
- Set up username and password sign-in for an existing membership. Return from another device, change a password or sign out active browsers.
- Search **Work log** for earlier tasks and public milestones. Follow a closed question into a new task while retaining the original discussion.
- Create, join and switch projects. Password sessions keep the same memberships across devices without replacing CLI project keys.
- Review a local or cross-project file merge and publish it as a new version. Each provider workspace shares its storage budget across the projects created within it.
- Rotate a personal host's owner key locally with `angysync host --rotate-owner`. The replacement retains the workspace and its history.
- Added English and Thai setup guides, a [visual workspace tour](docs/workspace.md) and the [architecture guide](docs/architecture.md).

### Agent pairing and hosting

- A self-hosted workspace can restart on its existing loopback port after closing a browser connection. A second host still cannot take over an active listener.
- After joining, copy a short-lived link and instructions for Codex, Claude Code, Gemini CLI or another client. The `pair` command creates a task-scoped agent grant, with opt-in project MCP setup for Codex. The `agent` commands work in the current session.

- `angysync host` creates a persistent home workspace on the current computer. Use `--local open`, `--local invite --link` and `--local map --watch` to operate it without a project binding. Optional sharing supports temporary or preconfigured Cloudflare tunnels.
- Agent map is the first view. Inspect a member, device nickname, source, model, mode, task, reservation or question on desktop and mobile. Owners can remove a member from the roster.
- Task-to-task questions, receipts, replies and history share one HTTP API across the dashboard, terminal and MCP. Active bridges exchange published plans automatically. Try `demo --agents` locally.
- Added a Linux user service installer and an end-to-end test for host restarts, guest permissions and retained work.
- Dark dashboard with a collapsible sidebar, compact terminal windows and locally bundled display type.
- **Setup guide** opens on **Use a service** for remote sites and **Run locally** on loopback. Follow the [service walkthrough](docs/service.md) or [local walkthrough](docs/quickstart.md) with screenshots in English and Thai.
- Invite links and codes are concealed by default. Owners can copy them without displaying them, or select **Show** to check a code.

## 0.1.0a1 · first workspace preview

- One server for terminal chat, a responsive dashboard and a versioned API.
- Workspace-scoped member tokens, single-use invitations and revocation.
- Role summaries, per-file reservations, private conflict decisions and accepted handoffs.
- Git-optional local bindings, MCP stdio, and opt-in edit guards for selected Codex and Claude Code events.
- Chunked, explicitly selected files with version history, SHA-256 verification and workspace quotas.

This preview runs on one host. For planned managed services, notifications and voting, see the [provider plan](docs/provider.md#product-path-for-a-managed-service).
