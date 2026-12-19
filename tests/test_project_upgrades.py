"""Offline migration is explicit, scoped to one root and safe to retry."""

import json
import os
import tomllib
from types import SimpleNamespace

import pytest

from angysync import cli, paired, tracking
from angysync.client import Problem, config_path, private_write
from angysync.credentials import unlock


@pytest.fixture
def project(monkeypatch, tmp_path):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "settings"))
    root = tmp_path / "work"
    (root / ".codex").mkdir(parents=True)
    (root / "child").mkdir()
    private_write(
        paired._file(root),
        json.dumps(
            {
                "room": "b" * 24,
                "server": "https://example.org",
                "job": "a" * 24,
                "token": "synthetic-local-value",
                "flow": "codex",
            }
        ),
    )
    return root


@pytest.mark.parametrize(
    "body,expected",
    [
        ("", "absent"),
        ("mcp_servers = 4", "invalid"),
        ('[mcp_servers]\nangysync = "string"', "invalid"),
        ('[mcp_servers.angysync]\nurl="other"', "invalid"),
        ('[mcp_servers.angysync]\ncommand="ok"\nurl="other"', "invalid"),
        ('[mcp_servers.angysync]\ncommand="ok"\nenv={ FLAG = false }', "invalid"),
        ('[mcp_servers.angysync]\ncommand = "   "', "invalid"),
        ('[mcp_servers.angysync]\ncommand = "ok"\nargs=[1]', "invalid"),
        ('[mcp_servers.angysync]\ncommand = "ok"\nenabled="no"', "invalid"),
        ('[mcp_servers.angysync]\ncommand = "ok"\nenabled=false', "disabled"),
        ('[mcp_servers.angysync]\ncommand = "ok"\nargs=["agent","mcp"]', "valid"),
        ("[not closed", "invalid"),
    ],
)
def test_project_mcp_status_and_safe_configuration(project, body, expected):
    path = project / ".codex/config.toml"
    path.write_bytes(body.encode())
    diagnosis = paired.doctor(project / "child")
    assert diagnosis == paired.doctor(project)
    assert diagnosis["project_mcp_state"] == expected
    assert diagnosis["project_mcp"] == (expected == "valid")
    assert diagnosis["task_storage"] == "file"
    assert "synthetic" not in json.dumps(diagnosis)
    if expected != "absent":
        with pytest.raises(Problem):
            paired.configure_codex(project, {"command": "other", "args": []})
        assert path.read_bytes() == body.encode()


def test_preview_apply_and_restore_managed_revision_only(project, monkeypatch):
    path = project / ".codex/config.toml"
    extra = b'\xef\xbb\xbf[mcp_servers.other]\r\ncommand = "custom"\r\n'
    path.write_bytes(extra)

    def config(revision):
        return {
            "command": "uvx",
            "args": [
                "--from",
                paired.PACKAGE + "@" + revision,
                "angysync",
                "--root",
                str(project),
                "agent",
                "mcp",
            ],
        }

    old, new = "a" * 40, "b" * 40
    paired.configure_codex(project, config(old))
    before = path.read_bytes()
    assert before.startswith(extra)
    assert paired.doctor(project)["mcp_revision"] == old
    monkeypatch.setattr(paired, "_mcp_config", lambda root: config(new))
    assert paired.upgrade(project, "mcp")["revision"] == new
    assert path.read_bytes() == before
    paired.upgrade(project, "mcp", apply=True)
    assert paired.doctor(project)["mcp_revision"] == new
    assert tomllib.loads(path.read_text("utf-8-sig"))["mcp_servers"]["other"] == {
        "command": "custom"
    }
    monkeypatch.setattr(paired, "_mcp_config", lambda root: config(old))
    paired.upgrade(project, "mcp", apply=True)
    assert path.read_bytes() == before


@pytest.mark.parametrize("target", ["member", "task"])
def test_credential_upgrade_previews_and_rolls_back_on_replace_failure(
    project, monkeypatch, target, capsys
):
    task = paired._file(project)
    member = config_path(project)
    private_write(member, task.read_text("utf-8"))
    path, other = (task, member) if target == "task" else (member, task)
    saved = path.read_bytes()
    args = ["--root", str(project), "agent", "upgrade", target]
    assert not cli.main(args)
    assert not json.loads(capsys.readouterr().out)["applied"]
    assert path.read_bytes() == saved

    def fail(*args):
        raise OSError("synthetic interrupted save")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail)
        assert cli.main([*args, "--apply"]) == 1
    assert path.read_bytes() == saved
    assert not cli.main([*args, "--apply"])
    output = capsys.readouterr()
    assert "synthetic-local-value" not in output.out + output.err
    assert unlock(json.loads(path.read_bytes())) == json.loads(saved)
    if os.name == "nt":
        assert "synthetic-local-value" not in path.read_text()
        assert paired.doctor(project)[target + "_storage"] == "windows_dpapi"
    else:
        assert path.stat().st_mode & 0o077 == 0
    assert other.read_bytes() == saved
    with pytest.raises(Problem):
        paired.upgrade(project / "child", target, apply=True)


@pytest.mark.parametrize("kind", ["codex", "claude", "gemini"])
def test_interpreter_relocation_only_replaces_the_installed_command(project, kind, monkeypatch):
    first = str(project / "first env" / "python.exe")
    second = str(project / "second env" / "python.exe")

    def install(exe, remove=False):
        with monkeypatch.context() as patch:
            patch.setattr(tracking, "sys", SimpleNamespace(executable=exe))
            patch.setattr(paired, "_mcp_config", lambda root: {"command": exe})
            return project / tracking.configure_flow(project, kind, remove=remove)

    target = install(first)
    config = json.loads(target.read_text("utf-8"))
    user = {"hooks": [{"type": "command", "command": f"my-python -I -m angysync flow-hook {kind}"}]}
    for handlers in config["hooks"].values():
        handlers.insert(0, user)
    target.write_text(json.dumps(config), encoding="utf-8")
    install(second)
    updated = target.read_bytes()
    install(second)
    assert target.read_bytes() == updated
    for handlers in json.loads(updated)["hooks"].values():
        assert len(handlers) == 2 and handlers[0] == user
        assert second in handlers[1]["hooks"][0]["command"]
    install(first, remove=True)
    assert all(items == [user] for items in json.loads(target.read_bytes())["hooks"].values())
