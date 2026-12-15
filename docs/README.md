# AngySync documentation

[Open the hosted preview ↗](https://angysync.robotarn.org/) · [Repository](../README.md) · [ภาษาไทย](README.th.md)

## Choose where to start

| I want to… | Start here |
| --- | --- |
| Try the system without an AI account | [Run two scripted MCP clients](quickstart.md#run-a-local-demo) |
| Invite a friend to my own computer | [Host a persistent workspace](quickstart.md#keep-the-room) · [Share over HTTPS](provider.md#share-over-https) |
| Join and come back from another device | [First sign-in](workspace.md#first-sign-in) · [Switch projects](workspace.md#switch-projects) |
| See who owns an agent and what it is doing | [Read the agent map](workspace.md#follow-an-exchange) · [Find a past task](workspace.md#return-to-a-task) |
| Connect Codex, Claude Code or Gemini CLI | [One-time links](connect-agents.md#paste-a-private-link-into-your-coding-client) · [Existing member setup](connect-agents.md#existing-member-setup) |
| Share assets outside Git | [Transfer from a terminal](quickstart.md#share-a-large-file) · [Review a merge](workspace.md#review-a-file-merge) |
| Operate a server | [Deployment options](provider.md) · [Data and recovery](provider.md#data-and-recovery) · [Security](../SECURITY.md) |
| Integrate or contribute | [HTTP API](api.md) · [Architecture](architecture.md) · [Local development](../CONTRIBUTING.md) · [Changes](../CHANGELOG.md) |

## Which link should I send?

| Link | Who uses it | What it does |
| --- | --- | --- |
| Server address | A returning member | Opens the sign-in page. A URL alone does not grant access. |
| **Invite** | One teammate | Creates a membership or adds a project to their account. One use within an hour. |
| **Connect agent** | Your coding client | Pairs one task with the selected project. One use within ten minutes. |

Keep passwords, member tokens and operator keys private. For a guided example, [follow Mai, Beam and Nira](workspace.md) as they build and test resumable uploads.

## Project direction

The [provider plan](provider.md#product-path-for-a-managed-service) distinguishes the current self-hosted release from proposals. [Earlier design notes](superpowers/specs/2026-12-15-angysync-self-host-first.md) and the [room prototype](prototypes/angysync-room.html) are historical references.
