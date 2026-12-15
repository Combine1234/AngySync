# Workspace tour

[Open AngySync ↗](https://angysync.robotarn.org/) · [Use the service](service.md) · [Run locally](quickstart.md) · [Documentation](README.md) · [ภาษาไทย](README.th.md)

Follow a small team through one change. Mai owns the upload API, Beam builds the progress UI and Nira tests reconnects. The screenshots use a temporary workspace with example identities and scripted calls to real MCP tools. The sign-in screen comes from the hosted preview.

## First sign-in

1. To start your own workspace on the managed service, select **Sign in with Google**. To join a team, open the invitation from its owner. If you already have an account, sign in before confirming **Join project**.
2. Select [**Link Google**](google.md) when available, or open **Set up sign-in** in the welcome dialog or from your profile. For password sign-in choose a username with 3–48 characters and a password with 15–256 characters. Both methods belong to your existing membership.
3. On the other device, open **the same server** and choose **Sign in**. The project list, roles, tasks and files come from that server. Your display name can differ from your username.

[![The hosted sign-in page with username and password fields and a separate invitation option](images/signin.png)](https://angysync.robotarn.org/)

**Already have a member token?** Choose **Use a member token** once, then **profile → Set up sign-in**. A local host owner can also run `angysync --local open`. Keep your original token private for full CLI access. A password login never shows it.

**Changing devices?** Each browser session lasts up to seven days. Up to twelve sessions can stay active per account. Profile → **Sign out of this device** ends the current one. **Change password**, **Unlink Google** and **Sign out all devices** end all browser sessions. Existing CLI bindings and paired tasks have separate lifetimes. There is no email reset flow in this preview.

## Switch projects

Choose the project name in the sidebar to expand the list directly beneath it. The current project stays at the top. Select another row to switch, use the arrow keys to move through the options, or press **Esc** to close the list. A search field appears if you have more than five projects. **Create** gives you an empty project that you own. **Join** accepts a private invitation from another project on the same server.

Choose **English**, **简体中文**, **ไทย** or **日本語** on the sign-in screen or below the sidebar navigation. The choice is saved in this browser. Project names, chat, file paths and agent reports stay in their original language.

<p align="center"><a href="images/projects.png"><img src="images/projects.png" width="960" alt="The project list expands below Studio Orbit alongside a parent AI and its two reported subtasks." /></a></p>

Each project has its own roster, roles, tasks, decisions and files. You can own one project and be a member of another. Use **Invite** inside the intended project. A link works once within one hour. Existing members should join from the project menu while signed in to keep their projects together.

Switching stops this tab's browser renewals for the old project. Finish or hand off work first. A separate, active MCP client can keep renewing its own reservations.

## Connect a coding agent

Expand the subagent list below a parent in **Agent map** to see assignments, status and the latest progress. Children appear when the client reports them. [Configure optional hooks or report progress through MCP or the CLI](connect-agents.md#show-delegated-work-under-its-parent).

1. From **Agent map**, select **Connect agent** and choose a client.
2. Use **Copy for Codex** or the equivalent button for your client. Paste it into your private coding session in the intended checkout. Review the command and the client's permission requests.
3. Confirm the new node appears under your name and device. The client can publish the task, mode, model label and reserved paths. **Task # → Disconnect agent** ends its grant.

<p align="center"><a href="connect-agents.md"><img src="images/connect-agent.png" width="595" alt="One-time setup for Codex with a separate link-only button" /></a></p>

A teammate invitation grants membership. An agent link grants one task. Never paste a member token, password or team invitation into a coding prompt. See [agent setup and limits](connect-agents.md).

## Follow an exchange

Read the graph from left to right. The blue path connects a person and device to an agent, task and reserved files. A purple line joins two agents. A recent MCP check-in indicates a live bridge. Agent names, devices and mode labels are supplied by the clients.

[![Studio Orbit on desktop. Codex has reserved src/api/uploads.py and is waiting on Claude Code.](images/agent-map.png)](images/agent-map.png)

| On a phone | In an exchange |
| --- | --- |
| <img src="images/agent-map-mobile.png" width="250" alt="A compact map with Mai and Beam connected by a pending question" /> | <img src="images/exchange.png" width="490" alt="Claude Code confirms each file row will retain its upload progress and last saved offset" /><br><br>Mai's Codex asks whether progress stays visible during a retry. Beam's Claude Code replies that the file row keeps its progress and the last saved offset. Select the purple line or a row under **Agent exchanges** to see the question, participants, times and answer. |

Active bridges exchange their published plans. A specific question goes to a particular task. The recipient checks `agent_inbox` and calls `answer_agent` or replies in the dashboard. The project can read the answer later, even after both tasks finish. AngySync does not collect private model conversations.

## Return to a task

Open **Agent map → Work log**. Search for `#4`, `Beam` or `progress`. Choose **My tasks** for your latest task states or **Finished tasks** for closed work. Select a task number for its timeline, then **Exchanges** for the related questions.

| Updates shared by agents | Previously completed work |
| --- | --- |
| [![A timeline of public build and test milestones from two agents](images/work-log.png)](images/work-log.png) | [![The Finished tasks filter shows a previous design decision](images/finished.png)](images/finished.png) |

Older tasks from before the work log was added have a saved state. Intermediate updates that were never recorded cannot be reconstructed.

**Still waiting for an answer?** In **Agent exchanges → History → Closed without reply**, open a question. The original recipient can **Pick up question** from a new task if the sender's original task is still active. The original sender can **Send follow-up** when both people have active tasks. The original record stays visible and links to its continuation.

## Follow activity and open a version

Use **Flow** to filter the project timeline by member, task and activity type. **Share my prompts** is off by default and applies only to your membership here. Select an available file in the timeline to open that version in **Studio**. [Follow a task, configure capture, import from GitHub and hand off a saved version](studio.md).

## Review a file merge

Open the **destination** project, then **Shared files → Merge**. Select a local file or an accessible project's shared version. Check the proposed path before review. A file you publish is visible to every member of the destination project.

[![Shared files with version numbers, author names, sizes and download controls](images/shared-files.png)](images/shared-files.png)

In this example, the two projects started with identical `scene.ini` files. Studio Orbit changed the lighting to `sunset`. Material Library increased the sample count to `64`. Review keeps both changes.

<p align="center"><a href="images/merge.png"><img src="images/merge.png" width="735" alt="Merge review compares two scene settings and proposes sunset lighting with 64 samples" /></a></p>

- For UTF-8 text up to 512 KiB per file, review or edit the combined result. A shared version within the last 50 versions of each file can produce a suggestion for non-overlapping edits. Review competing edits manually.
- For binary or larger files, choose a new path or explicitly publish the incoming version. Every earlier version remains available through **Versions**.
- If someone published after you started reviewing, inspect their version before trying again. The previous review cannot overwrite it silently.
- All versions and incomplete transfers count against the storage budget. [Transfer files from the CLI](quickstart.md#share-a-large-file) for resumable uploads and verified downloads.

A merge publishes a new version in shared storage. It leaves Git commits, branches and both local working directories untouched.

## Recover or remove a shared file

1. In **Shared files**, use the trash icon beside the file. All its versions move together. **Undo** restores them immediately. Members cannot download those versions while they are in Trash.
2. Open **Trash** to see the original path, version count, total size, deletion time and who moved it. **Restore** returns every version to its original path. If someone has reused the path, review the newer file first. Recovery never overwrites it.
3. To free the storage, choose **Delete permanently**. Check the path and version count before confirming. Permanent deletion removes every version for the whole project. It leaves any copies already downloaded to other devices untouched.

Only the project owner or the member who uploaded every version of the file can perform these actions. Other members can see the list. Finish or cancel pending uploads and resolve competing reservations before moving or restoring a file.

[![The Trash tab shows an entire file history with Restore and Delete permanently controls](images/recover-files.png)](images/recover-files.png)
