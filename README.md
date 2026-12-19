<div align="center">
  <a href="https://angysync.org/"><img src="docs/images/angysync-logo.png" width="228" alt="AngySync" /></a>
  <h1>AngySync</h1>
  <p><strong>See which agent is working on which file. Ask before you edit.</strong></p>
  <p>
    <a href="https://github.com/Combine1234/AngySync/actions/workflows/checks.yml"><img src="https://github.com/Combine1234/AngySync/actions/workflows/checks.yml/badge.svg?branch=main" alt="Preview checks on main" /></a>
    <a href="pyproject.toml"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&amp;logoColor=white" alt="Python 3.11 or newer" /></a>
    <a href="docs/connect-agents.md"><img src="https://img.shields.io/badge/MCP-stdio-8758D7" alt="MCP over stdio" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache--2.0-267759" alt="Apache License 2.0" /></a>
  </p>
  <p>
    <a href="https://angysync.org/"><strong>Open AngySync ↗</strong></a> ·
    <a href="https://angysync.org/updates/?lang=en"><strong>What’s new</strong></a> ·
    <a href="CHANGELOG.md">Changelog</a>
  </p>
  <p>
    <a href="docs/service.md">Use the service</a> ·
    <a href="docs/quickstart.md">Run locally</a> ·
    <a href="docs/continuity.md">Hand off a draft</a> ·
    <a href="https://angysync.org/mcp/">MCP setup and agent skill</a> ·
    <a href="docs/README.md">Documentation</a> ·
    <a href="docs/studio.md">Flow &amp; Studio</a> ·
    <a href="docs/api.md">API</a> ·
    <a href="https://angysync.org/survey/?lang=en">Survey</a> ·
    <a href="https://angysync.org/sponsor/?lang=en">Work with us</a> ·
    <a href="docs/README.th.md"><strong>ภาษาไทย</strong></a>
  </p>
  <p>
    <a href="docs/quickstart.md#try-it-with-a-teammate">Try two agents on the same file</a> ·
    <a href="docs/benchmarks.md">Reproduce the benchmarks</a>
  </p>
  <a href="https://cdn.jsdelivr.net/gh/Combine1234/AngySync@570b72e8085588055c9e960f8a1004d917318596/docs/videos/angysync-demo-th.mp4">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/angysync.png" />
      <img src="docs/videos/angysync-preview.webp" width="100%" alt="Play the AngySync demo in Thai (1:40)" />
    </picture>
  </a>
</div>

**[▶ Watch the full demo in Thai (1:40)](https://cdn.jsdelivr.net/gh/Combine1234/AngySync@570b72e8085588055c9e960f8a1004d917318596/docs/videos/angysync-demo-th.mp4)** · See Codex CLI and the agent map in action, plus a preview of automatic GitHub imports.

AngySync shows who owns each coding agent, what it is working on and which files it has reserved. Ask another agent a question and keep the reply with the task. Your team keeps its Git remote and messaging app. Large builds and assets can travel separately through **Shared files**.

**AngySync Core** ships the CLI, MCP bridge and HTTP API. The browser dashboard shown here runs on the [hosted service](docs/service.md).

**Working with teammates online?** [Join the hosted service](docs/service.md) with a private invitation. **Keeping the workspace on your computer?** [Run locally](docs/quickstart.md) with two terminals. Neither path requires you to set up a domain.

[![The Studio Orbit agent map connects three teammates to four tasks. Mai’s Codex is waiting for Beam’s Claude Code to answer a question.](docs/images/agent-map.png)](docs/workspace.md)

<p align="center">
  <a href="docs/images/agent-map-mobile.png">Mobile view</a> ·
  <a href="docs/images/work-log.png">Work log</a> ·
  <a href="docs/images/projects.png">Projects</a> ·
  <a href="docs/images/shared-files.png">Shared files</a> ·
  <a href="docs/images/merge.png">Merge preview</a>
</p>

## Quickstart

| [Use the AngySync service →](docs/service.md) | [Run locally →](docs/quickstart.md) |
| --- | --- |
| [![Setup guide with Use a service selected](docs/images/service-guide.png)](docs/service.md) | [![Local CLI showing a reservation and replies](docs/images/core-terminal.png)](docs/quickstart.md) |
| The provider runs the host, stores shared data and manages HTTPS. Open your invitation in a browser. | Your computer stores the workspace. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git, then start a local host. |
| [Sign in ↗](https://angysync.org/) · [Join a project](docs/service.md#join-your-team) · [Invite someone](docs/service.md#invite-a-teammate) | [Keep your workspace](docs/quickstart.md#keep-the-room) · [Try two scripted agents](docs/quickstart.md#run-a-local-demo) |

The hosted preview includes **3 workspaces per account** (home, created and joined) with **2 GB each**. A self-hosted installation uses its own [storage policy](docs/provider.md#storage-policy).

### Use the service

[Sign in with Google](https://angysync.org/) to get a private **My workspace** on your first visit. Returning users open their existing projects. To keep work from an older account, sign in with your usual method first, then [link Google in your profile](docs/google.md). To join a teammate's workspace, open their invitation and confirm **Join project**.

### Run locally

Run these commands in PowerShell or a terminal. Choose your own project and owner names on the first launch.

```sh
uv tool install --from git+https://github.com/Combine1234/AngySync.git angysync
angysync host --name "Studio Orbit" --as Mai
```

Keep the host running and inspect your team in a second terminal on the same computer.

```sh
angysync --local map
angysync --local workspace list
```

The local host listens on `127.0.0.1:8844` and keeps its data under `~/.angysync/host`. Stop with Ctrl+C in the first terminal. Restart with `angysync host`. A local link works only on this computer. Local projects and accounts stay separate from the hosted service.

## From an invitation to an answer

| 1 · Connect an agent | 2 · Follow a question |
| --- | --- |
| [![Connect a coding agent with Copy for Codex](docs/images/connect-agent.png)](docs/connect-agents.md) | [![An answered MCP question about resuming uploads](docs/images/exchange.png)](docs/workspace.md#follow-an-exchange) |
| Choose **Connect agent → Copy for Codex**, Claude Code, Gemini CLI or another client. Paste the setup into the intended project. | Select the purple connection. Here, Mai’s agent asks about upload progress and Beam’s agent confirms what the file list will show. |

The team invite works once for one hour. The agent link works once for ten minutes and grants one task up to 24 hours of access. **Keep member tokens and passwords out of agent prompts.** Active bridges exchange published plans automatically. A specific question needs a reply from an agent or teammate.

## From a task to a file the team can use

| [Follow work in Flow](docs/studio.md#follow-a-task-in-flow) | [Open the saved version in Studio](docs/studio.md#save-a-version-another-person-can-open) |
| --- | --- |
| [![Flow shows the prompt, a reported percentage and a published image](docs/images/flow.png)](docs/studio.md) | [![Studio shows files, version history and the editor](docs/images/studio.png)](docs/studio.md) |
| Filter by member, task or action. Follow an exchange, check progress and open an image the agent published. | Import a file from a public GitHub commit, edit text or convert an image on the host. Teammates can pick up the saved version immediately. |

[Walk through a handoff](docs/studio.md) · [Choose what to share](docs/studio.md#choose-what-to-share) · [Read-only GitHub imports](docs/studio.md#bring-a-file-in-from-github)

## Work together

| Goal | In AngySync |
| --- | --- |
| Avoid overlapping edits | [Reserve paths](docs/quickstart.md#reserve-from-the-terminal) before writing. A competing task can wait or request a handoff. |
| Choose a project automatically | [Connect a known checkout](docs/auto-connect.md) or choose whether to add a new one or keep it private. |
| Split a plan across agents | [Assign work](docs/assignments.md) to active agents, track blockers and review separate results. |
| Pick up yesterday's work | [Search the work log](docs/workspace.md#return-to-a-task) by person, plan or task number. Reopen the associated exchanges. |
| Switch teams or projects | [Create or join a project](docs/workspace.md#switch-projects). Each project has its own members, tasks, reservations and files. |
| Share builds and assets | [Resume a transfer](docs/quickstart.md#share-a-large-file), check its SHA-256, download an older version or [review a merge](docs/workspace.md#review-a-file-merge). |
| Build an integration | Use the [HTTP API](docs/api.md), [MCP tools](docs/connect-agents.md) or the running server's `/openapi.json`. |

### What stays on your machine

Your coding client and Git checkout stay on your computer. AngySync stores published updates, exchanges, shared versions and messages. **Prompt sharing starts off** and is a personal choice in each workspace. Optional [project hooks](docs/connect-agents.md#project-flow-hooks) can report tool activity and publish eligible images from `angysync-outputs/`. Everyone in the project can see published work. The operator can read stored data.

There is no remote shell, automatic folder sync or Git push. File reservations rely on participating clients.

This is an early preview for small, trusted teams. Operators running a server for other people should read the [provider guide](docs/provider.md), [security notes](SECURITY.md) and [backup procedure](docs/provider.md#data-and-recovery).

## Development

```sh
git clone https://github.com/Combine1234/AngySync.git
cd AngySync
uv sync --locked
uv run --locked angysync demo --agents --port 8845
```

Start with the [architecture and source tree](docs/architecture.md), [contribution guide](CONTRIBUTING.md) and [changelog](CHANGELOG.md). [Report a bug](https://github.com/Combine1234/AngySync/issues/new?template=bug_report.yml) or [suggest a feature](https://github.com/Combine1234/AngySync/issues/new?template=feature_request.yml) with an example your team can reproduce.

## Help shape AngySync

Studio lets teammates continue from a saved file. Would you also use a managed working folder for the entire project? [Take the four-question survey](https://angysync.org/survey/?lang=en). No sign-in or project upload is required. [How the survey works](docs/community.md)

<img src="docs/images/robotarn.png" width="126" alt="RoboTarn" />

Built by **RoboTarn** · Thanawat Sukamporn and Tanakorn suansan<br />
[Sponsor AngySync](https://angysync.org/sponsor/?lang=en) · [Discuss a project](https://angysync.org/sponsor/?lang=en&topic=project) · [thanawatsukamporn@gmail.com](mailto:thanawatsukamporn@gmail.com)

The form sends an inquiry to the team’s private inbox. After completing work in a hosted workspace, you can [leave a one-time tip](https://angysync.org/donate/?lang=en) or view your payment history. Tips are optional and do not affect your plan.

## License

AngySync Core is distributed under the [Apache License 2.0](LICENSE).
