# Contributing to AngySync

Start with [the quick start](README.md) and [the API contract](docs/api.md). The working code and these preview docs supersede the original Thai [design draft](docs/superpowers/specs/2026-12-15-angysync-coordination-design.md). The draft describes some longer-term goals.

## Local development

Use Python 3.11 or newer with SQLite 3.35+ and [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/Combine1234/AngySync.git
cd AngySync
uv sync --locked
uv run angysync demo
```

Test data goes into temporary directories. You do not need an AI account. Do not use real credentials in tests.

```sh
uv run ruff check angysync tests scripts
uv run ruff format --check angysync tests scripts
uv run pytest -q --ignore=tests/test_dashboard.py
uv run --group browser playwright install chromium
uv run --group browser pytest tests/test_dashboard.py -q
uv build
```

For an installed Chrome channel set `ANGYSYNC_BROWSER=chrome` in your environment and skip the Chromium download. Set `ANGYSYNC_SHOTS` to a local output directory to capture sample dashboard screenshots. For the optional loopback transfer exercise use `uv run python scripts/verify_transfer.py --mib 129`. Large trials require space for both source and destination.

## Where to make a change

- `angysync/store.py` owns the serialized write boundary, identities, schema and server clock. `room.py` handles membership and messages. `coordination.py` separates prompt ordering from lease acquisition.
- `angysync/files.py` publishes explicit versions. `transfer.py` is the streaming CLI. Changes to this flow need tests for interruptions, stale bases, digest mismatches and cross-team access.
- `angysync/cli.py` and `chat.py` handle terminal commands. `client.py` locates the nearest bound folder. `bridge.py` exposes MCP tools and `hooks.py` translates local events.
- `angysync/web/` contains browser modules, HTML and CSS served from the same origin. No Node runtime or CDN is required to run the dashboard. To rebuild the vendored browser SHA-256 module use `npm ci --ignore-scripts` followed by `npm run build` in `scripts/web`. Commit the generated JS and copyright notice together. Do not place user data in HTML strings.

## Pull requests

Use a focused branch and describe what a teammate can do after your change. Add a regression test. Preserve Git-optional operation and keep chat content separate from executable commands. Do not include a local database or credentials. Changes to the API should update its examples and expected failure modes. Contributions are under the project's [Apache-2.0 license](LICENSE).
