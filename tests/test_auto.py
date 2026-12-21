"""Automatic member routing never needs a real user's keys or a Git network connection."""

import json
import subprocess

import pytest
from conftest import auth

from angysync import auto, auto_mcp
from angysync.auto import Project, repository
from angysync.cli import main
from angysync.client import (
    Binding,
    Client,
    PrivateProject,
    Problem,
    config_path,
    read_binding,
    save_binding,
)


def checkout(path, url=None):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    if url:
        subprocess.run(["git", "-C", str(path), "remote", "add", "origin", url], check=True)
    return path


@pytest.fixture
def account(tmp_path, monkeypatch, team, api):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "settings"))
    root = checkout(tmp_path / "source", "https://github.com/team/Engine.git")
    save_binding(Binding(root, "http://localhost:8844", team[0]["token"]))

    def local(binding):
        return Client(binding, http=api)

    monkeypatch.setattr(auto, "Client", local)
    monkeypatch.setattr(auto_mcp, "Client", local)
    return root


def rooms(api, team):
    return api.get("/v1/projects", headers=auth(team[0]["token"])).json()["projects"]


def test_existing_membership_by_name_and_reopen(tmp_path, account, api, team):
    project = api.post("/v1/projects", json={"name": "Moon"}, headers=auth(team[0]["token"])).json()
    root = checkout(tmp_path / "random", "git@github.com:Team/MOON.git")
    (root / "src").mkdir()
    route = Project(root / "src")
    assert route.inspect()["connection"] == "connected"
    assert route.binding.root == root
    assert route.binding.token == project["token"] != team[0]["token"]
    assert read_binding(root / "src") == route.binding
    assert len(rooms(api, team)) == 2
    assert not list(root.glob("**/*angysync*"))
    clone = checkout(tmp_path / "moved", "https://u:secret@github.com/team/moon.git?password=x")
    assert repository(clone)[0] == repository(root)[0]
    assert Project(clone).inspect()["connection"] == "connected"
    assert read_binding(clone).token == project["token"]
    assert "secret" not in config_path(clone).read_text()


def test_primary_by_origin_even_when_room_and_folder_names_differ(tmp_path, account, api, team):
    clone = checkout(tmp_path / "renamed", "git@github.com:team/Engine.git")
    assert Project(clone).inspect()["connection"] == "connected"
    assert read_binding(clone).token == team[0]["token"]
    assert len(rooms(api, team)) == 1


def test_new_project_needs_a_choice_and_sends_no_path(tmp_path, account, api, team, monkeypatch):
    root = checkout(tmp_path / "different-account" / "My new game")
    route = Project(root)
    calls = []
    request = api.request

    def record(method, url, **kwargs):
        calls.append((method, url, kwargs.get("json"), kwargs.get("params")))
        return request(method, url, **kwargs)

    monkeypatch.setattr(api, "request", record)
    with pytest.raises(Problem):
        route.decide("add")
    assert not calls
    assert route.inspect()["connection"] == "needs_choice"
    assert route.inspect()["project"] == root.name
    assert calls == [("GET", "/v1/projects", None, {})]
    assert not config_path(root).exists()
    assert route.decide("add")["connection"] == "connected"
    assert calls[-1] == ("POST", "/v1/projects", {"name": root.name}, None)
    assert route.binding.token != team[0]["token"]
    assert Project(root).inspect()["connection"] == "connected"
    assert [r["name"] for r in rooms(api, team)] == ["Studio", root.name]


def test_pairing_during_choice_stops_member_actions(account, tmp_path, api, team):
    from angysync.paired import _file

    root = checkout(tmp_path / "pending")
    route = Project(root)
    assert route.inspect()["connection"] == "needs_choice"
    _file(root).parent.mkdir(parents=True)
    _file(root).write_text("{}")
    with pytest.raises(Problem, match="task grant"):
        route.decide("add")
    assert not config_path(root).exists()
    assert len(rooms(api, team)) == 1


def test_pinned_room_mismatch_prevents_first_write(account, api, team):
    wrong = Client(Binding(account, "http://localhost:8844", team[0]["token"], "0" * 24), api)
    with pytest.raises(Problem, match="Workspace mismatch"):
        wrong.post("/jobs", title="Must stay local")
    state = api.get("/v1/state", headers=auth(team[0]["token"])).json()
    assert not state["jobs"]


def test_bound_primary_can_still_restore_after_deletion(tmp_path, account, team, api, monkeypatch):
    from test_workspace_trash import remove

    from angysync import cli

    owner = team[0]
    monkeypatch.setattr(cli, "Client", lambda binding: Client(binding, http=api))
    monkeypatch.setenv("ANGYSYNC_TOKEN", owner["token"])
    for trashed in (False, True):
        root = checkout(tmp_path / str(trashed))
        if trashed:
            remove(api, owner, owner)
        args = ["--root", str(root)]
        assert main([*args, "connect", "--server", "http://localhost:8844"]) == 0
        assert read_binding(root).room == owner["room"]
        assert main([*args, "workspace", "list"]) is None
    first = read_binding(tmp_path / "False")
    assert Client(first, api).get("/projects")["deleted"][0]["room"] == owner["room"]
    other = Binding(account, first.server, first.token, "0" * 24)
    with pytest.raises(Problem, match="Workspace mismatch"):
        Client(other, api).post(f"/projects/{owner['room']}/restore")
    assert main(["--root", str(first.root), "workspace", "restore", owner["room"]]) is None
    assert Client(first, api).get("/state")["room"]["id"] == owner["room"]


def test_nested_repo_private_and_offline(tmp_path, account, monkeypatch, api, team):
    nested = checkout(account / "child", "https://git.example.org/other/Private.git")
    with pytest.raises(Problem):
        read_binding(nested)
    route = Project(nested)
    assert route.inspect()["connection"] == "needs_choice"
    assert route.decide("private")["connection"] == "private"
    with pytest.raises(PrivateProject):
        read_binding(nested)
    assert len(rooms(api, team)) == 1
    assert "token" not in config_path(nested).read_text()
    monkeypatch.setattr(auto, "Client", lambda *_: pytest.fail("Private project contacted a host"))
    assert Project(nested).inspect()["connection"] == "private"
    clone = checkout(tmp_path / "copy", "git@git.example.org:other/Private.git")
    assert Project(clone).inspect()["connection"] == "private"
    assert main(["--root", str(nested), "leave"]) == 0
    assert not config_path(nested).exists()


def test_cli_cancel_then_choose(tmp_path, account, monkeypatch, api, team, capsys):
    root = tmp_path / "Lunar"
    (root / "src").mkdir(parents=True)
    (root / "package.json").write_text("{}")
    args = ["--root", str(root / "src"), "auto"]
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert main(args) == 1
    assert not config_path(root).exists()
    assert len(rooms(api, team)) == 1
    monkeypatch.setattr("builtins.input", lambda _: "p")
    assert main(args) == 0
    assert json.loads(config_path(root).read_text())["private"]
    assert main(["--root", str(root), "leave"]) == 0
    assert main([*args, "--add"]) == 0
    assert read_binding(root).root == root
    out = capsys.readouterr()
    assert "angy_" not in out.out + out.err


def test_different_accounts_and_conflicting_repo_fail_closed(account, tmp_path, team, api):
    other = tmp_path / "other"
    other.mkdir()
    save_binding(Binding(other, "http://localhost:8844", team[1]["token"]))
    root = checkout(tmp_path / "elsewhere", "https://example.org/team/Studio.git")
    with pytest.raises(Problem, match="account"):
        Project(root).inspect()
    with pytest.raises(Problem, match="ambiguous"):
        Project(root, account).inspect()
    with pytest.raises(Problem, match="invitation"):
        Project(root, account).inspect("0" * 24)
    assert not config_path(root).exists()
    assert Project(root, account).inspect(team[0]["room"])["connection"] == "connected"
    assert read_binding(root).token == team[0]["token"]


def test_worktree_and_folder_reused_for_another_remote(account, tmp_path, team):
    subprocess.run(
        [
            "git",
            "-C",
            str(account),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=dev@example.org",
            "commit",
            "--allow-empty",
            "-m",
            "first",
            "-q",
        ],
        check=True,
    )
    clone = tmp_path / "checkout"
    subprocess.run(
        ["git", "-C", str(account), "worktree", "add", "--detach", "-q", str(clone)], check=True
    )
    assert Project(clone).inspect()["connection"] == "connected"
    assert read_binding(clone).token == team[0]["token"]
    subprocess.run(
        ["git", "-C", str(account), "remote", "set-url", "origin", "https://example.org/xyz/B.git"],
        check=True,
    )
    with pytest.raises(Problem, match="changed"):
        Project(clone).inspect()
    with pytest.raises(Problem, match="changed"):
        read_binding(clone)


def test_two_bridges_cannot_overwrite_private_decision(tmp_path, account, team, api):
    root = tmp_path / "fresh"
    root.mkdir()
    left, right = Project(root), Project(root)
    assert left.inspect()["connection"] == right.inspect()["connection"] == "needs_choice"
    left.decide("private")
    assert right.decide("add")["connection"] == "private"
    assert len(rooms(api, team)) == 1
    with pytest.raises(Problem, match="already configured"):
        save_binding(Binding(root, "http://localhost:8844", team[0]["token"]))
    assert Project(root).inspect()["connection"] == "private"


def test_no_account_needed_to_keep_work_private(tmp_path, monkeypatch):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "settings"))
    root = tmp_path / "offline"
    root.mkdir()
    assert main(["--root", str(root), "auto", "--private"]) == 0
    assert Project(root).inspect()["connection"] == "private"


def test_no_upgrade_from_paired_grant(tmp_path, account, team, api):
    from angysync.paired import _file

    root = checkout(tmp_path / "guest")
    grant = _file(root)
    grant.parent.mkdir(parents=True)
    grant.write_text("{}")
    with pytest.raises(Problem, match="agent mcp"):
        Project(root).inspect()
    assert not config_path(root).exists()
    assert len(rooms(api, team)) == 1


def test_reservations_cannot_expose_a_nested_project(account):
    from angysync.paths import local_path

    nested = checkout(account / "child")
    Project(nested).decide("private")
    with pytest.raises(ValueError, match="separate project"):
        local_path(account, "child/src/secret.py")
    assert local_path(account, "src/new.py") == "src/new.py"


def test_changed_account_cannot_use_old_approval(tmp_path, account, team, api):
    root = tmp_path / "fresh"
    root.mkdir()
    project = Project(root)
    assert project.inspect()["connection"] == "needs_choice"
    config_path(account).unlink()
    save_binding(Binding(account, "http://localhost:8844", team[1]["token"]))
    with pytest.raises(Problem, match="account changed"):
        project.decide("add")
    assert len(rooms(api, team)) == 1
    assert not config_path(root).exists()


def test_skill_resume_and_named_create(tmp_path, account, api, team, capsys):
    root = checkout(tmp_path / "game", "https://github.com/team/game.git")
    args = ["--root", str(root), "auto"]
    assert main([*args, "--resume"]) == 0
    assert "unlinked" in capsys.readouterr().out
    assert not config_path(root).exists()
    assert main([*args, "--create", "My Game"]) == 0
    assert Project(root).inspect()["connection"] == "connected"
    assert main([*args, "--create", "Other"]) != 0
    clone = checkout(tmp_path / "clone", "https://github.com/team/game.git")
    assert main(["--root", str(clone), "auto", "--resume"]) == 0
    assert read_binding(clone).token == read_binding(root).token
    assert len(rooms(api, team)) == 2


def test_skill_never_joins_by_name_or_overrides_private(tmp_path, account, api, team):
    api.post("/v1/projects", json={"name": "Moon"}, headers=auth(team[0]["token"]))
    root = checkout(tmp_path / "Moon")
    args = ["--root", str(root), "auto"]
    assert main([*args, "--resume"]) == 0
    assert main([*args, "--create", "Moon"]) != 0
    assert not config_path(root).exists()
    assert main([*args, "--private"]) == 0
    assert main([*args, "--create", "Other"]) != 0
    assert Project(root).inspect()["connection"] == "private"
    assert len(rooms(api, team)) == 2
