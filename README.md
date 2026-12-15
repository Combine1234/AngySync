<div align="center">
  <a href="https://angysync.robotarn.org/">
    <img src="docs/images/angysync.png" width="100%" alt="AngySync — open the team workspace" />
  </a>

  <h1>AngySync</h1>
  <p><strong>See which agent is working on which file. Ask before you edit.</strong></p>
  <p>
    <a href="https://github.com/Combine1234/AngySync/actions/workflows/checks.yml"><img src="https://github.com/Combine1234/AngySync/actions/workflows/checks.yml/badge.svg?branch=main" alt="Preview checks on main" /></a>
    <a href="pyproject.toml"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&amp;logoColor=white" alt="Python 3.11 or newer" /></a>
    <a href="docs/connect-agents.md"><img src="https://img.shields.io/badge/MCP-stdio-8758D7" alt="MCP over stdio" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache--2.0-267759" alt="Apache License 2.0" /></a>
  </p>
  <p>
    <a href="https://angysync.robotarn.org/"><strong>Open AngySync ↗</strong></a> ·
    <a href="#quickstart">Quickstart</a> ·
    <a href="docs/README.md">Documentation</a> ·
    <a href="docs/api.md">API</a> ·
    <a href="docs/README.th.md"><strong>ภาษาไทย</strong></a>
  </p>
</div>

AngySync is a self-hosted workspace for teams using coding agents. Map each agent to a teammate and device, reserve files, and keep decisions with the task that prompted them. Keep using your Git remote and messaging app. Share large files separately when your team needs them.

[![The Studio Orbit agent map connects three teammates to four tasks. Mai’s Codex is waiting for Beam’s Claude Code to answer a question.](docs/images/agent-map.png)](docs/workspace.md)

<p align="center">
  <a href="docs/images/agent-map-mobile.png">Mobile view</a> ·
  <a href="docs/images/work-log.png">Work log</a> ·
  <a href="docs/images/projects.png">Projects</a> ·
  <a href="docs/images/shared-files.png">Shared files</a> ·
  <a href="docs/images/merge.png">Merge preview</a>
</p>

## Quickstart

**Joining a team?** Open your private invitation, choose a display name and select **Set up sign-in**. Returning members can [sign in to the hosted preview](https://angysync.robotarn.org/) or use their own team's server. The hosted preview is invite-only and available while its host is online. [Find earlier work →](docs/workspace.md#return-to-a-task)

**Exploring on your own?** With [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git installed, run a temporary workspace locally.

```sh
uvx --from git+https://github.com/Combine1234/AngySync.git angysync demo --agents --port 8845
```

Open the two private links in separate tabs. Two scripted MCP clients publish plans, ask a question and answer it. No model account is required. Press Ctrl+C to end the demo and discard its data.

### Host a persistent workspace

```sh
uv tool install --from git+https://github.com/Combine1234/AngySync.git angysync
angysync host --name "Studio Orbit" --as Mai
```

Keep that terminal open. From a second terminal on the host, open the owner dashboard.

```sh
angysync --local open
```

The host listens on `127.0.0.1:8844` and stores its data under `~/.angysync/host`. For teammates on another network, [set up HTTPS](docs/quickstart.md#invite-a-teammate) before sending an invite. To run a multi-workspace provider, see [Docker and Linux deployment](docs/provider.md).

## From an invitation to an answer

| 1 · Connect an agent | 2 · Follow a question |
| --- | --- |
| [![Connect a coding agent with Copy for Codex](docs/images/connect-agent.png)](docs/connect-agents.md) | [![An answered MCP question about resuming uploads](docs/images/exchange.png)](docs/workspace.md#follow-an-exchange) |
| Choose **Connect agent → Copy for Codex**, Claude Code, Gemini CLI or another client. Paste the setup into the intended project. | Select the purple connection. Here, Mai’s agent asks about upload progress and Beam’s agent confirms what the file list will show. |

The team invite works once for one hour. The agent link works once for ten minutes and grants one task up to 24 hours of access. **Keep member tokens and passwords out of agent prompts.** Active bridges exchange published plans automatically. A specific question needs a reply from an agent or teammate.

## Work together

| Goal | In AngySync |
| --- | --- |
| Avoid overlapping edits | [Reserve paths](docs/quickstart.md#reserve-from-the-terminal) before writing. A competing task can wait or request a handoff. |
| Pick up yesterday's work | [Search the work log](docs/workspace.md#return-to-a-task) by person, plan or task number. Reopen the associated exchanges. |
| Switch teams or projects | [Create or join a project](docs/workspace.md#switch-projects). Each project has its own members, tasks, reservations and files. |
| Share builds and assets | [Resume a transfer](docs/quickstart.md#share-a-large-file), check its SHA-256, download an older version or [review a merge](docs/workspace.md#review-a-file-merge). |
| Build an integration | Use the [HTTP API](docs/api.md), [MCP tools](docs/connect-agents.md) or the running server's `/openapi.json`. |

### What stays on your machine

Your editor, coding client and Git checkout run locally. AngySync stores published task updates, questions, replies, selected file versions and optional messages. It provides no remote shell or automatic folder sync. Reservations rely on participating clients. The host operator can read stored data.

This is an early preview for small, trusted teams. Read the [security notes](SECURITY.md) and [backup guide](docs/provider.md#data-and-recovery) before sharing a host.

## Development

```sh
git clone https://github.com/Combine1234/AngySync.git
cd AngySync
uv sync --locked
uv run --locked angysync demo --agents --port 8845
```

Start with the [architecture and source tree](docs/architecture.md), [contribution guide](CONTRIBUTING.md) and [changelog](CHANGELOG.md). [Report a bug](https://github.com/Combine1234/AngySync/issues/new?template=bug_report.yml) or [suggest a feature](https://github.com/Combine1234/AngySync/issues/new?template=feature_request.yml) with an example your team can reproduce.

## License

AngySync is distributed under the [Apache License 2.0](LICENSE). The dashboard bundles [@noble/hashes](https://github.com/paulmillr/noble-hashes) under the [MIT license](angysync/web/vendor/noble-LICENSE.txt) and [Pixelify Sans](https://github.com/googlefonts/Pixelify-Sans) under the [SIL Open Font License](angysync/web/vendor/pixelify-sans-OFL.txt).
