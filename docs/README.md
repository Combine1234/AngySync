# AngySync documentation

[Open AngySync ↗](https://angysync.org/) · [Updates](https://angysync.org/updates/) · [Changelog](../CHANGELOG.md) · [Repository](../README.md) · [ภาษาไทย](README.th.md)

[▶ Watch the full demo in Thai · ดูคลิปเต็มพร้อมเสียง (1:40)](https://cdn.jsdelivr.net/gh/Combine1234/AngySync@570b72e8085588055c9e960f8a1004d917318596/docs/videos/angysync-demo-th.mp4)

| [Use the service](service.md) | [Run locally](quickstart.md) |
| --- | --- |
| [![Follow an invitation and set up your account](images/service-guide.png)](service.md) | [![Install the CLI and open a local workspace](images/core-terminal.png)](quickstart.md) |
| Join with a browser. We manage the server, storage and domain. [คู่มือใช้บริการ](service.th.md) | Store the workspace on your computer. No domain is needed. [คู่มือรันในเครื่อง](local.th.md) |

## Choose where to start

[Share a Master Goal and hand off unfinished changes](continuity.md) · [คู่มือส่งต่องานภาษาไทย](continuity.th.md)

| I want to… | Start here |
| --- | --- |
| Try the system without an AI account | [Run two scripted MCP clients](quickstart.md#run-a-local-demo) |
| Try two agents on one file | [Run the two-writer example](quickstart.md#try-it-with-a-teammate) · [Reproduce the benchmarks](benchmarks.md) |
| Invite a friend over the internet | [Copy a private invite](service.md#invite-a-teammate) · [Join an existing project](service.md#join-your-team) |
| Sign in with Google | [Start a private workspace or link an existing membership](google.md) · [Configure a web client for your host](google.md#configure-your-own-host) |
| Keep a workspace on my computer | [Start and reopen a local workspace](quickstart.md#keep-the-room) |
| Join and come back from another device | [First sign-in](workspace.md#first-sign-in) · [Switch projects](workspace.md#switch-projects) |
| See who owns an agent and what it is doing | [Read the agent map](workspace.md#follow-an-exchange) · [Find a past task](workspace.md#return-to-a-task) |
| Follow a prompt, action or generated image | [Flow and per-member sharing](studio.md#choose-what-to-share) · [คู่มือภาษาไทย](studio.th.md) |
| Continue from a teammate's file | [Import from GitHub](studio.md#bring-a-file-in-from-github) · [Edit, process and version files](studio.md#save-a-version-another-person-can-open) |
| Connect Codex, Claude Code or Gemini CLI | [One-time links](connect-agents.md#connect-using-hidden-input) · [Existing member setup](connect-agents.md#existing-member-setup) |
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

[Sponsor AngySync or discuss a project](https://angysync.org/sponsor/?lang=en) · [ติดต่อทีม RoboTarn](https://angysync.org/sponsor/?lang=th)

[Tell RoboTarn how your team wants to hand off work](https://angysync.org/survey/?lang=en) · [ตอบแบบสำรวจภาษาไทย](https://angysync.org/survey/?lang=th) · [Contact, data collection and survey results](community.md)

The [provider plan](provider.md#product-path-for-a-managed-service) distinguishes the current self-hosted release from proposals. [Earlier design notes](superpowers/specs/2026-12-15-angysync-self-host-first.md) are available for historical context.
