# Changelog

## Unreleased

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
