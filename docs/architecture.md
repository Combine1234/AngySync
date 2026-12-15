# Architecture

[Documentation](README.md) · [HTTP API](api.md) · [Deployment](provider.md) · [Contributing](../CONTRIBUTING.md)

AngySync connects independent project checkouts through one HTTP service. The browser, CLI and local MCP process use the same project state. Git continues to carry code between developers. Shared file versions travel separately through the AngySync API.

```mermaid
flowchart LR
    subgraph Device["Each developer's computer"]
        Web["Dashboard"]
        Agent["Coding client"] -->|MCP over stdio| Bridge["AngySync bridge"]
        CLI["AngySync CLI"]
        Repo["Local checkout"]
    end
    subgraph Host["One AngySync host"]
        API["FastAPI /v1"]
        DB[("SQLite")]
        Objects[("Shared file versions")]
        API -->|Memberships, tasks, exchanges| DB
        API -->|Chosen files| Objects
    end
    Web -->|HTTP API| API
    Bridge -->|Task coordination| API
    CLI -->|HTTP API| API
    Repo <-->|Fetch and push| Git["Your Git remote"]
```

## Source tree

```text
AngySync/
├── angysync/              Python package and command entry point
│   ├── web/               Dashboard served by the same process
│   │   ├── setup.js       Service and local setup instructions
│   │   ├── pairing.js     Agent-specific setup instructions
│   │   └── vendor/        Local font, hashing library and notices
│   ├── server.py          HTTP entry point
│   ├── store.py           Schema and authorization
│   ├── bridge.py          MCP tools
│   └── cli.py             Command-line interface
├── deploy/                Linux user service and installer
├── docs/                  Guides and API contract
│   ├── service.md         Invite and sign-in flow (Thai in service.th.md)
│   ├── quickstart.md      Local setup and demo (Thai in local.th.md)
│   ├── provider.md        Deployment and operations for server owners
│   └── images/            Product screenshots and repository artwork
├── scripts/               Transfer verification and maintenance tools
│   └── web/               Reproducible build for vendored JavaScript
├── tests/                 API, CLI, MCP, host and browser exercises
├── .github/               CI, issue forms and pull request checklist
├── compose.yaml           Persistent container deployment
├── Dockerfile             Non-root service image
├── pyproject.toml         Package metadata and dependency groups
└── uv.lock                Resolved development and test dependencies
```

| Area | Entry points | Responsibility |
| --- | --- | --- |
| Host and service | [host.py](../angysync/host.py), [server.py](../angysync/server.py) | Persistent personal host, optional tunnel, application factory, HTTP boundaries and static assets |
| Identity | [accounts.py](../angysync/accounts.py), [google_auth.py](../angysync/google_auth.py), [google_identity.py](../angysync/google_identity.py), [room.py](../angysync/room.py), [projects.py](../angysync/projects.py) | Browser sessions, Google identity verification, invitations, memberships, project links, roles and messages |
| Storage | [store.py](../angysync/store.py), [files.py](../angysync/files.py), [transfer.py](../angysync/transfer.py) | Transactions, access checks, budgets, file versions and resumable transfers |
| Flow | [flow.py](../angysync/flow.py), [tracking.py](../angysync/tracking.py), [flow.js](../angysync/web/flow.js) | Publish task events, enforce member consent, filter the timeline and link to immutable versions |
| Studio | [versions.py](../angysync/versions.py), [studio.py](../angysync/studio.py), [repository.py](../angysync/repository.py), [editor.js](../angysync/web/editor.js) | Check the expected version, import selected GitHub files, run bounded transformations and preserve unsaved drafts |
| Community | [contact.py](../angysync/contact.py), [community.py](../angysync/community.py) | Separate private inquiries and aggregate survey results, each with a designated owner |
| Coordination | [coordination.py](../angysync/coordination.py), [exchanges.py](../angysync/exchanges.py), [paths.py](../angysync/paths.py) | Plans, work log, questions, path comparison, reservations and handoffs |
| Coding clients | [bridge.py](../angysync/bridge.py), [pairing.py](../angysync/pairing.py), [paired.py](../angysync/paired.py), [hooks.py](../angysync/hooks.py) | MCP tools and keep-alive, one-time grants, local pairing and opt-in edit guards |
| Terminal | [cli.py](../angysync/cli.py), [client.py](../angysync/client.py), [board.py](../angysync/board.py) | Commands, private folder bindings, HTTP client and terminal map |
| Browser | [app.js](../angysync/web/app.js), [api.js](../angysync/web/api.js), [agent-map.js](../angysync/web/agent-map.js), [activity.js](../angysync/web/activity.js), [merge.js](../angysync/web/merge.js) | Navigation, project selection, graph, history and review before publication |

## Account and project boundaries

An invitation creates a membership in a room. **Set up sign-in** attaches a username to that same membership. The directory links the original membership to other memberships on this server. A member can have different roles in different projects.

- Password and Google sign-in share an HttpOnly cookie. Browser sessions reference an existing membership directly. A tab identifies its original member and, when needed, a linked project membership. Each request rechecks that relationship and role. A second tab can view another project without switching the first.
- A member bearer identifies one membership. A parent key can open its linked projects. A browser session never replaces a project's CLI key. Only the owner of a project can invite or revoke members in that project.
- A paired agent can coordinate its own task and read public project status and history. It may publish events, a permitted prompt and checked images for its own job. It cannot download stored files, change prompt preferences, read private messages or open the project directory.

## What happens when two agents meet

```mermaid
sequenceDiagram
    participant A as Mai's client
    participant S as AngySync
    participant B as Beam's client
    A->>S: Publish plan and reserve a path
    B->>S: Check in and publish plan
    S-->>A: Peer plan request on bridge sync
    A->>S: Share published plan and reservation count
    A->>S: Ask about upload progress
    B->>S: Read agent inbox
    S-->>B: Deliver question and mark received
    B->>S: Answer the question
    S-->>A: Include answer on the next read
    A->>S: Finish task and release paths
```

The graph and work log reflect server events. A bridge exchanges published summaries. The coding client decides what to do with a question. A manual agent label does not start a model. Closing a task retains its public milestones and exchanges.

## Consistency and storage

- One process owns a private data directory. SQLite transactions serialize writes that decide claims, consume invitations, allocate upload space or publish versions.
- File claims compare normalized relative paths within a project across branches. A lease lasts 120 seconds unless renewed. A reservation is cooperative and cannot block a local editor outside the integration.
- Each upload declares a size, SHA-256, path and base version. The host tracks the accepted offset. A completed version stays addressable by its immutable ID. A cross-project merge reads a selected source with its own access and publishes through the destination's ordinary version checks.
- A standard installation shares a storage budget between the home workspace and projects created beneath it. The [hosted policy](provider.md#storage-policy) caps active memberships and gives each workspace an independent byte budget. History, Trash and active uploads consume space. Keep SQLite, the private configuration and object files together in backups.

Start with the [API examples](api.md) when adding a client. Preserve project boundaries and add a regression test for each changed permission or state transition.
