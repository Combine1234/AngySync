"""Large file lists and releases use the same bounds in MCP and both CLIs."""

import asyncio
import json

import pytest
from conftest import claim, start
from test_files import commit, publish, upload
from test_pairing import link
from test_pairing_recovery import Host, pair

from angysync import cli, paired
from angysync.bridge import make_bridge
from angysync.client import Binding, Client, Problem


@pytest.mark.parametrize("mode", ["member", "agent"])
@pytest.mark.parametrize("size", [128, 129, 257])
def test_cli_batches_deduplicates_and_retries(mode, size, api, team, monkeypatch, tmp_path, capsys):
    root = tmp_path / "work"
    root.mkdir()
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "private"))
    user = team[0]
    if mode == "agent":
        pair(monkeypatch, Host(api), root, link(api, user), "codex")
        client, job = paired.paired_client(root)
        monkeypatch.setattr(paired, "Client", lambda binding: client)

        def run(ids):
            return paired.paired_command(root, cli.parser().parse_args(["agent", "release", *ids]))
    else:
        job = start(api, user)
        client = Client(Binding(root, "http://localhost", user["token"]), api)

        def run(ids):
            return cli.run(cli.parser().parse_args(["release", job, *ids]), client, root)

    ids = []
    for offset in range(0, size, 128):
        paths = [f"file{i}.txt" for i in range(offset, min(offset + 128, size))]
        ids.extend(item["id"] for item in claim(api, user, job, paths)["acquired"])
    capsys.readouterr()
    batches = []
    post = client.post

    def submit(endpoint, **params):
        if endpoint.endswith("/release"):
            batches.append(params["leases"])
            if size == 257 and len(batches) == 2:
                raise Problem("Interrupted")
        return post(endpoint, **params)

    monkeypatch.setattr(client, "post", submit)
    status = run([*ids, ids[0], ids[-1]])
    result = json.loads(capsys.readouterr().out)
    if size == 257:
        assert status == 1
        assert result == {"released": 128, "error": "Interrupted", "unconfirmed": ids[128:]}
        assert run(result["unconfirmed"]) == 0
        assert json.loads(capsys.readouterr().out) == {"released": 129}
    else:
        assert status == 0 and result == {"released": size}
        assert [item for batch in batches for item in batch] == ids
    assert all(0 < len(batch) <= 128 for batch in batches)
    assert not client.get("/state")["leases"]


def test_cli_and_member_mcp_page_shared_files_and_history(api, team, tmp_path, capsys):
    a = team[0]
    client = Client(Binding(tmp_path, "http://localhost", a["token"]), api)
    bridge = make_bridge(client)
    for i in range(103):
        task = upload(api, a, b"", path=f"data/file{i}.txt")
        commit(api, a, task["id"]).raise_for_status()
    first = asyncio.run(bridge.call_tool("shared_files", {}))[1]
    assert len(first["files"]) == first["next_skip"] == 100
    assert (
        cli.run(
            cli.parser().parse_args(["files", "--skip", "100", "--limit", "3"]), client, tmp_path
        )
        == 0
    )
    last = json.loads(capsys.readouterr().out)
    assert len(last["files"]) == 3 and last["next_skip"] is None
    assert len({r["id"] for r in first["files"] + last["files"]}) == 103
    assert last == asyncio.run(bridge.call_tool("shared_files", {"skip": 100}))[1]
    publish(api, a, b"a")
    publish(api, a, b"b", base=1)
    versions = asyncio.run(bridge.call_tool("shared_files", {"path": "art/map.blend", "limit": 1}))[
        1
    ]
    assert versions["next_skip"] == 1 and versions["files"][0]["version"] == 2
    cli.run(cli.parser().parse_args(["files", "art/map.blend", "--skip", "1"]), client, tmp_path)
    history = json.loads(capsys.readouterr().out)
    assert history["next_skip"] is None and history["files"][0]["version"] == 1
