# Changelog

## Unreleased

- After joining, copy a short-lived link and instructions for Codex, Claude Code, Gemini CLI or another client. The `pair` command creates a task-scoped agent grant, with opt-in project MCP setup for Codex. The `agent` commands work in the current session.

- `angysync host` creates a persistent, single-room workspace on the current computer. Use `--local open`, `--local invite --link` and `--local map --watch` to operate it without a project binding. Optional sharing supports temporary or preconfigured Cloudflare tunnels.
- Agent map is the first view. Inspect a member, device nickname, source, model, mode, task, reservation or question on desktop and mobile. Owners can remove a member from the roster.
- Task-to-task questions, receipts, replies and history share one HTTP API across the dashboard, terminal and MCP. Active bridges exchange published plans automatically. Try `demo --agents` locally.
- Added a Linux user service installer and an end-to-end test for host restarts, guest permissions and retained work.
- Dark dashboard with a collapsible sidebar, compact terminal windows and locally bundled display type.
- Sign-in now includes a CLI guide and a button to copy the command for retrieving a member token.

## 0.1.0a1 · first workspace preview

- One server for terminal chat, a responsive dashboard and a versioned API.
- Workspace-scoped member tokens, single-use invitations and revocation.
- Role summaries, per-file reservations, private conflict decisions and accepted handoffs.
- Git-optional local bindings, MCP stdio, and opt-in edit guards for selected Codex and Claude Code events.
- Chunked, explicitly selected files with version history, SHA-256 verification and workspace quotas.

This preview uses a single host. Managed accounts, automatic folder synchronization and isolated SSH compute are future work.
