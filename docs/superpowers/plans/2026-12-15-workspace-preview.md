# AngySync workspace preview implementation plan

**Goal** — Let two humans and their agents join a private room, coordinate edits and exchange chosen large artifacts from separate folders through a self-hostable service.

**Architecture** — One local-first client and one HTTP API serve both deployments. The preview uses one SQLite database with serialized reservations and a local object directory. Network clients poll a cursor for messages. A separate provider can later replace the database and object backing without changing clients.

**Stack** — Python 3.11+, FastAPI, SQLite, httpx, MCP stdio, prompt_toolkit, a static browser client, pytest and uv.

**Spec** — [Coordination design](../specs/2026-12-15-angysync-coordination-design.md). The December 15 follow-up adds a room and explicit file exchange. Background folder sync, hosted billing and remote command execution remain separate milestones.

## Constraints

Keep Apache-2.0. Never capture raw prompt text, scan a directory for upload, or treat chat as a command. Keep one eligibility check per workspace and one owner per normalized path. Distinguish the order of submitted jobs from the order in which paths are claimed. Never commit runtime data.

## 1. Workspace and coordination

- [x] Add failing API tests in tests/test_coordination.py for an owner, two members and an unrelated team. Exercise single-use invitations, reverse-order claims, expiry, revocation and partial vs atomic batches.
- [x] Run the module with uv run pytest tests/test_coordination.py and confirm it cannot import the application before creation.
- [x] Create angysync/server.py, store.py, paths.py and coordination.py. Factory create_app(data_dir, admin_key) exposes /v1 endpoints. Check a transaction with two concurrent writes and assert one winner and exactly one private notification to the later prompt.
- [x] Verify the module passes, inspect stored data for tokens and commit the service.

## 2. File exchange

- [x] In tests/test_files.py attempt a stale revision, access from another member of a different team, a resumed chunk, an overflowing size and a checksum mismatch. Verify routes are missing before implementation.
- [x] Add angysync/files.py. Accept only bounded chunks with matching offsets. Reserve quota before writes, verify SHA-256 before publication, require an exact base revision and serve immutable downloads with byte ranges.
- [x] Run uv run pytest tests/test_files.py and commit only passing behavior.

## 3. Clients and room

- [x] In tests/test_clients.py verify folder resolution, hook decisions for two concurrent users, disabled upload by agents and no raw prompt in the HTTP request. Run before introducing the CLI.
- [x] Create angysync/client.py, cli.py, hooks.py and bridge.py. Provide owner setup, one-use join, conversation, explicit publish/fetch, and MCP. Expose the same workspace in angysync/web/. Keep credentials in a user config directory outside the project.
- [x] Exercise a loopback service through two real clients, confirm correct release and renewal, and inspect narrow and wide browser flows before committing.

## 4. Distribution

- [x] Write English and Thai setup guides, hosted service boundaries, security notes, packaging, container and CI configuration.
- [x] Build and install a wheel in a clean environment. Verify the CLI, packaged assets, browser access, API schema, large upload and download and production defaults. Run the full suite and git diff --check.
Release check: compare origin/main, publish without force and verify the remote quick start.
