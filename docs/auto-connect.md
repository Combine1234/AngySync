# Automatic project connection

Use one member MCP server in trusted checkouts. Start it in the active project, or use a client that advertises one local MCP root. The server reads a saved member login from this device. A browser session or a task grant alone does not provide that login.

```json
{
  "mcpServers": {
    "angysync": {
      "command": "angysync",
      "args": ["mcp"]
    }
  }
}
```

If you have multiple member logins, use `["mcp", "--account", "/path/to/connected-folder"]` to select the account for new checkouts. An explicit `--root` before `mcp` pins the **working project**. Leave it out for automatic switching. A client that opens several roots at once needs a separate pinned bridge for each. The account folder supplies authorization only. No keys belong in the server arguments.

Some clients launch servers from a temporary folder. If such a client cannot advertise MCP roots, use `["mcp", "--client-root"]` **only for trusted member sessions**. The agent supplies its runtime working directory to `workspace_status(project_dir=...)` once. A different working directory needs a fresh session. The folder stays local. A task-scoped bridge never accepts this option.

## What happens when you start work

1. Call `workspace_status`. A saved folder decision wins. Discovery walks up to the nearest Git checkout, including worktrees. Outside Git, common package markers or the working folder identify the project.
2. A previously linked Git origin can match a differently named checkout. Otherwise AngySync looks for a unique normalized project name in the account's active memberships. It uses the last part of the origin path or the folder name. Conflicting repo identities or duplicate names require explicit selection. A workspace outside your memberships still requires an invitation.
3. For a new project, the client displays **Add** or **Private**. With a chat-only client the tool returns `needs_choice`. Ask the user first, then call `choose_project` with their explicit `add` or `private` answer. A cancelled form makes no decision. While waiting, do not start jobs or share task content.
4. **Add** creates a workspace in the selected account and connects the checkout. It sends the proposed name without uploading code or adding teammates. **Private** remembers a local decision without creating a workspace. Work locally without calling coordination tools. Further launches in this folder skip the question.
5. Finish active jobs before switching roots. Call `workspace_status` again in the new project. A changed root cannot reuse a pending answer.

The first lookup can read the account's project list. Matching is local. AngySync keeps the decision, a Git identity hash when available, and any member credentials under `ANGYSYNC_HOME` (normally `~/.angysync`). Private choices contain no member token. Git remote URLs and absolute checkout paths are not sent in a project lookup. Only use automatic routing for trusted checkouts. A matching Git origin or project name is a routing hint, not proof of ownership.

## One-time agent access

A saved private decision blocks pairing. If a checkout has both a task grant and an older member login, the MCP bridge selects the paired task. Check `workspace_status.paired_job` before acting. A paired session that finishes or loses access never silently switches to a different membership. The dedicated `angysync agent mcp` bridge reports `needs_pairing` until you pair again and reload it. A new pairing never accepts an [assignment](assignments.md) automatically.

Saved workspace IDs are checked against the provider before sharing work. If the repository or credential changes while a choice is pending, reopen the intended checkout. Explicit member CLI commands and project-local agent commands use separate credentials.

## Terminal controls

Run these from the project you want to connect.

| Command | Effect |
| --- | --- |
| `angysync auto` | Connect to a known project or ask for a choice. Enter cancels. |
| `angysync auto --account /path/to/connected-folder` | Choose which existing member login to use for lookup. |
| `angysync auto --private` | Mark an unbound folder private without contacting a server. |
| `angysync auto --add` | Explicitly approve creation if no project matches. |
| `angysync auto --room ROOM_ID` | Bind an unbound folder to an existing membership you specify. |
| `angysync leave` | Forget the setting at the project root. Server membership and files stay intact. |

To change a decision, run `angysync leave` at the folder where it was saved, then `angysync auto` or `angysync auto --private`. Close running jobs first. An explicitly selected one-time task still uses `angysync agent mcp`. The personal owner's `angysync --local mcp` stays pinned to the local host.

## Codex chat shortcuts

Install the repository's skills/angysync directory in your Codex skills directory and start a new session with this version of the CLI. In a trusted member project, use `$angysync` to resume or `$angysync create My Game` to create and bind a workspace. The equivalent terminal commands are:

```sh
angysync auto --resume
angysync auto --create "My Game"
```

Resume can save a binding for a known Git origin. Only invoke it in trusted checkouts because remote URLs can be copied. Unknown projects return unlinked without a prompt. Neither command opts into prompt sharing. Existing interactive auto and MCP matching rules are unchanged. These shortcuts run when invoked, not on every chat startup.
