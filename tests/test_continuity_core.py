"""The API-only distribution can run the pilot without exposing the hosted dashboard."""

import tomllib
from pathlib import Path

from conftest import ADMIN, auth, workspace
from fastapi.testclient import TestClient

from angysync import server


def test_pilot_packaging_keeps_the_dashboard_private():
    config = tomllib.loads(Path("pyproject.toml").read_text("utf8"))
    assert "/angysync/web" in config["tool"]["hatch"]["build"]["exclude"]


def test_api_only_provider_can_serve_the_brief(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "WEB_ROOT", tmp_path / "no-website")
    with TestClient(server.create_app(tmp_path / "data", ADMIN)) as api:
        assert api.get("/").json()["mode"] == "core"
        assert api.get("/continuity.js").status_code == 404
        owner = workspace(api)
        data = api.get("/v1/brief", headers=auth(owner["token"])).raise_for_status().json()
        assert data["me"] == owner["id"] and not data["drafts"]
