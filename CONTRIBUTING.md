# Contributing to AngySync

Start with [the local demo](docs/quickstart.md#run-a-local-demo), [source tree](docs/architecture.md) and [API contract](docs/api.md). The original Thai [design draft](docs/superpowers/specs/2026-12-15-angysync-coordination-design.md) records earlier design decisions.

## Local development

Use Python 3.11 or newer with SQLite 3.35+ and [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/Combine1234/AngySync.git
cd AngySync
uv sync --locked
uv run --locked angysync demo --agents --port 8845
```

Test data goes into temporary directories. You do not need an AI account. Do not use real credentials in tests.

```sh
uv run --locked ruff check angysync tests scripts
uv run --locked ruff format --check angysync tests scripts
uv run --locked pytest -q
uv build
uv run --locked python scripts/check_distribution.py
```

For the optional loopback transfer exercise use `uv run python scripts/verify_transfer.py --mib 129`. Large trials require space for both source and destination.

## Documentation and screenshots

Keep the [English entry point](README.md), [Thai guide](docs/README.th.md) and [documentation index](docs/README.md) consistent. Use relative links for repository files. Run `uv run --locked pytest tests/test_docs.py -q` to check local links, image headers and CLI examples.

- Update the service walkthrough in [English](docs/service.md) and [Thai](docs/service.th.md) when the invitation, account or project flow changes.
- Update the local walkthrough in [English](docs/quickstart.md) and [Thai](docs/local.th.md) when installation, host or owner commands change. Keep public deployment steps in the [operator guide](docs/provider.md).
- Capture each step in the real interface with disposable identities and task data. Leave codes concealed. Exclude invitation fragments, pairing links, tokens and private member activity.

## Where to make a change

- `angysync/host.py` runs the personal host. `pairing.py` handles one-time grants and `paired.py` stores the agent binding outside the project. Keep authorization tests for other jobs, roles and expired links when adding routes.
- `angysync/accounts.py` and `projects.py` handle sign-in and linked memberships. Exercise both password and bearer access for project switching and file merges.
- `angysync/exchanges.py` stores public job questions and replies. `board.py` shows the same activity in the terminal.
- `angysync/store.py` owns the serialized write boundary, identities, schema and server clock. `room.py` handles membership and messages. `coordination.py` separates prompt ordering from lease acquisition.
- `angysync/files.py` publishes explicit versions. `transfer.py` is the streaming CLI. Changes to this flow need tests for interruptions, stale bases, digest mismatches and cross-team access.
- `angysync/cli.py` and `chat.py` handle terminal commands. `client.py` locates the nearest bound folder. `bridge.py` exposes MCP tools and `hooks.py` translates local events.
- The hosted website is maintained separately. Keep frontend sources, build inputs and private fixtures out of the public tree. `scripts/check_distribution.py` verifies both the Git index and the built Python archives.

## Pull requests

Use a focused branch and describe what a teammate can do after your change. Add a regression test. Preserve Git-optional operation and keep chat content separate from executable commands. Do not include a local database or credentials. Changes to the API should update its examples and expected failure modes. Contributions are under the project's [Apache-2.0 license](LICENSE).
