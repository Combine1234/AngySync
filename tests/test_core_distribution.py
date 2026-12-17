"""A fresh self-host works end to end without a browser bundle."""

import json

import httpx
from test_host import running_host
from test_network import command

from angysync import cli, server
from angysync.paired import parse_link


def test_core_has_no_site(api):
    assert not api.app.state.dashboard
    assert api.get("/").json()["mode"] == "core"
    assert api.get("/health").json()["status"] == "ok"
    for path in (
        "/index.html",
        "/app.js",
        "/app.css",
        "/pricing/",
        "/mcp/",
        "/th/mcp/",
        "/sponsor/",
        "/survey/",
        "/robotarn.png",
        "/google-button.html",
        "/robots.txt",
    ):
        assert api.get(path).status_code == 404
    schema = api.get("/openapi.json").json()
    assert "/v1/projects/{room}/delete" in schema["paths"]
    assert "/v1/projects/{room}/restore" in schema["paths"]


def test_optional_site_registration_is_independent(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    web = tmp_path / "static"
    web.mkdir()
    (web / "index.html").write_text("Extra client", encoding="utf-8")
    monkeypatch.setattr(server, "WEB_ROOT", web)
    with TestClient(server.create_app(tmp_path / "provider", "test-only")) as api:
        assert api.get("/").text == "Extra client"
        assert api.get("/v1/state").status_code == 401
        assert api.get("/health").json()["status"] == "ok"


def test_local_management_pairing_and_recovery_without_dashboard(tmp_path, monkeypatch, capsys):
    import os

    env = {k: v for k, v in os.environ.items() if not k.startswith("ANGYSYNC_")}
    settings = tmp_path / "settings"
    env.update(ANGYSYNC_HOME=str(settings), PYTHONUTF8="1")
    monkeypatch.setenv("ANGYSYNC_HOME", str(settings))
    monkeypatch.chdir(tmp_path)
    project = tmp_path / "Project"
    project.mkdir()
    with running_host(env, tmp_path) as url:

        def manage(*args, code=0):
            assert (cli.main(["--local", "workspace", *args]) or 0) == code
            out = capsys.readouterr().out
            assert "angy_" not in out
            return json.loads(out) if out.strip() else None

        home = manage("list")["projects"][0]
        assert home["name"] in command(tmp_path, env, "--local", "open")
        assert httpx.get(url, trust_env=False).json()["mode"] == "core"
        room = manage("create", "Review")["room"]
        assert manage("rename", room, "Plan")["name"] == "Plan"
        assert manage("bind", room, str(project))["room"] == room
        from angysync.client import config_path

        saved = json.loads(config_path(project).read_text(encoding="utf8"))
        assert saved["room"] == room and saved["name"] == "Plan"
        manage("bind", room, str(project), code=1)
        assert "Plan" in command(project, env, "status")
        link = command(project, env, "agent-link", "codex")
        origin, client, code = parse_link(link)
        assert origin == url and client == "codex"
        with httpx.Client(base_url=origin, trust_env=False) as api:
            pair = api.post("/v1/agent-pair", json={"code": code, "agent": "Codex"})
            assert pair.status_code == 201
            agent = {"Authorization": "Bearer " + pair.json()["token"]}
            assert api.get("/v1/state", headers=agent).json()["room"]["id"] == room
            monkeypatch.setattr("builtins.input", lambda: "Wrong name")
            manage("delete", room, code=1)
            assert not manage("list")["deleted"]
            monkeypatch.setattr("builtins.input", lambda: "Plan")
            assert manage("delete", room)["room"] == room
            assert manage("list")["deleted"][0]["name"] == "Plan"
            assert api.get("/v1/state", headers=agent).status_code == 401
            assert manage("restore", room, "--name", "Restored")["name"] == "Restored"
            assert "Restored" in command(project, env, "status")
            assert api.get("/v1/state", headers=agent).status_code == 401
