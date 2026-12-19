"""Real project hooks and MCP calls use the same scoped grant and personal preference."""

import asyncio
import json
from contextlib import closing

import pytest
from test_exchanges import get
from test_flow import preference
from test_network import command, live  # noqa: F401
from test_pairing import link, redeem
from test_studio import image_bytes

from angysync.bridge import make_bridge
from angysync.client import Binding, Client, Problem
from angysync.tracking import (
    EXPORTS,
    configure_flow,
    observe,
    prompt_if_enabled,
    publish_image,
)


@pytest.fixture(autouse=True)
def local_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "private"))


def connected(api, owner, root):
    data = redeem(api, link(api, owner)).raise_for_status().json()
    return Client(Binding(root, "http://testserver", data["token"]), http=api), data["id"]


def test_observers_never_send_unshared_text_or_tool_inputs(api, team, tmp_path, monkeypatch):
    a, b, _ = team
    client, job = connected(api, a, tmp_path)
    sent = []
    original = client.post

    def collect(path, **values):
        sent.append((path, values))
        return original(path, **values)

    monkeypatch.setattr(client, "post", collect)
    prompt = {"hook_event_name": "UserPromptSubmit", "prompt": "never shared"}
    observe(client, job, prompt)
    assert not prompt_if_enabled(client, job, "skip this")["shared"]
    assert "never shared" not in str(sent) and "skip this" not in str(sent)
    preference(api, a, True).raise_for_status()
    assert client.get("/state")["share_prompts"]
    for secret in (
        "Authorization: Bearer hiddencredential",
        "sk-" + "x" * 36,
        "TOKEN = secret value",
    ):
        assert not prompt_if_enabled(client, job, "private " + secret)["shared"]
        assert secret not in str(sent)
    tick = {**prompt, "prompt": "ตรวจภาพปก", "turn_id": "private-turn"}
    observe(client, job, tick)
    observe(client, job, tick)
    observe(client, job, {"hook_event_name": "BeforeAgent", "prompt": "Try again"})
    for name in ("PreToolUse", "PostToolUse", "PostToolUseFailure", "BeforeTool", "AfterTool"):
        observe(
            client,
            job,
            {
                "hook_event_name": name,
                "tool_name": "write_file",
                "tool_input": {"path": "hidden.file", "body": "private source"},
                "tool_response": {"message": "private transcript"},
                "cwd": str(tmp_path),
            },
        )
    observe(client, job, {"hook_event_name": "Stop", "last_assistant_message": "private note"})
    preference(api, a, False).raise_for_status()
    observe(client, job, {**prompt, "prompt": "closed again"})
    assert "closed again" not in str(sent)
    assert "private" not in str(sent) and "hidden.file" not in str(sent)
    rows = get(api, b, "/flow", job=job)["events"]
    assert [e["detail"] for e in rows if e["kind"] == "prompt"] == ["Try again", "ตรวจภาพปก"]
    assert {e["status"] for e in rows if e["label"] == "write_file"} == {
        "running",
        "done",
        "failed",
    }
    assert all("private" not in str(e) for e in rows)
    assert not get(api, b, "/state")["share_prompts"]


def test_paired_mcp_actions_and_images_require_deliberate_export(api, team, tmp_path):
    a, b, _ = team
    client, job = connected(api, a, tmp_path)
    mcp = make_bridge(client, paired_job=job)

    def call(tool, **args):
        return asyncio.run(mcp.call_tool(tool, {"job": job, **args}))[1]

    tools = {t.name for t in asyncio.run(mcp.list_tools())}
    assert {"share_current_prompt", "report_action", "publish_image_output"} <= tools
    assert not call("share_current_prompt", text="private message")["shared"]
    preference(api, a, True).raise_for_status()
    assert call("share_current_prompt", text="Design an illustration")["shared"]
    call("report_action", kind="image", label="Rendering", progress=35)
    folder = tmp_path / EXPORTS
    folder.mkdir()
    original = tmp_path / "original.png"
    original.write_bytes(image_bytes())
    for path in (
        "../original.png",
        "original.png",
        "/original.png",
        r"..\original.png",
        "image.json",
    ):
        with pytest.raises(Problem):
            publish_image(client, job, path)
    (folder / "fake.png").write_bytes(b"private file")
    with pytest.raises(Problem):
        publish_image(client, job, "fake.png")
    (folder / "preview.png").write_bytes(original.read_bytes())
    version = call("publish_image_output", name="preview.png")
    assert version["path"].endswith("/preview.png")
    assert get(api, b, "/studio/version/" + version["id"])["file"]["author"] == a["display"]
    observe(
        client,
        job,
        {
            "hook_event_name": "PostToolUse",
            "tool_name": "generate_image",
            "tool_response": {"output_path": str(original)},
        },
    )
    assert len(get(api, b, "/files")["files"]) == 1
    (folder / "auto.png").write_bytes(original.read_bytes())
    observe(
        client,
        job,
        {
            "hook_event_name": "AfterTool",
            "tool_name": "image_gen",
            "tool_response": {"image_path": EXPORTS + "/auto.png"},
        },
    )
    assert len(get(api, b, "/files")["files"]) == 2
    events = get(api, b, "/flow", job=job, kind="image")["events"]
    assert any(e["file_id"] == version["id"] for e in events)
    assert any(e["progress"] == 35 and e["origin"] == "reported" for e in events)


@pytest.mark.parametrize("kind", ["codex", "claude", "gemini"])
def test_uvx_hooks_use_the_installed_commit_and_replace_only_owned_entries(
    tmp_path, monkeypatch, kind
):
    import importlib.metadata
    import os
    import shlex
    import subprocess
    import sys

    from angysync import tracking
    from angysync.paired import PACKAGE

    sha = "a" * 40
    direct = {"url": PACKAGE[4:], "vcs_info": {"vcs": "git", "commit_id": sha}}

    class Installed:
        def read_text(self, name):
            assert name == "direct_url.json"
            return json.dumps(direct)

    monkeypatch.setattr(importlib.metadata, "distribution", lambda package: Installed())
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "archive-v0" / "uvx"))
    monkeypatch.setattr(tracking.shutil, "which", lambda name: name)
    path = tmp_path / configure_flow(tmp_path, kind)
    entry = json.loads(path.read_text("utf8"))
    event = next(iter(entry["hooks"]))
    template = f"uvx --offline --from {PACKAGE} angysync flow-hook {kind}"

    def handler(command):
        return {"hooks": [{"type": "command", "command": command}]}

    def pinned(commit):
        return handler(template.replace(PACKAGE, PACKAGE + "@" + commit))

    assert entry["hooks"][event] == [pinned(sha)]
    custom = {**pinned(sha), "matcher": "Write"}
    entry["hooks"][event].extend([handler(template), custom])
    path.write_text(json.dumps(entry), encoding="utf8")
    direct["vcs_info"]["commit_id"] = "b" * 40
    configure_flow(tmp_path, kind)
    assert json.loads(path.read_text("utf8"))["hooks"][event] == [custom, pinned("b" * 40)]
    # Without a verified revision, use the installed interpreter, never a floating Git ref.
    args = [sys.executable, "-I", "-m", "angysync", "flow-hook", kind]
    fallback = handler(subprocess.list2cmdline(args) if os.name == "nt" else shlex.join(args))
    direct["vcs_info"]["commit_id"] = sha + " && echo unexpected"
    configure_flow(tmp_path, kind)
    assert json.loads(path.read_text("utf8"))["hooks"][event] == [custom, fallback]
    direct["vcs_info"]["commit_id"] = sha
    direct["url"] = "https://example.org/other.git"
    configure_flow(tmp_path, kind)
    assert json.loads(path.read_text("utf8"))["hooks"][event] == [custom, fallback]
    configure_flow(tmp_path, kind, remove=True)
    assert json.loads(path.read_text("utf8"))["hooks"][event] == [custom]


@pytest.mark.parametrize("kind", ["codex", "claude", "gemini"])
def test_hook_configuration_is_reversible_without_touching_other_commands(tmp_path, kind):
    root = tmp_path / "project"
    root.mkdir()
    path = root / configure_flow(root, kind)
    config = json.loads(path.read_text(encoding="utf-8"))
    name = next(iter(config["hooks"]))
    other = {"matcher": "Edit", "hooks": [{"type": "command", "command": "existing"}]}
    existing = {"settings": True, "hooks": {name: [other]}}
    path.write_text(json.dumps(existing), encoding="utf-8")
    for _ in range(2):
        configure_flow(root, kind)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["settings"] and len(data["hooks"][name]) == 2
    assert data["hooks"][name][0] == other and "angysync flow-hook " + kind in str(data)
    configure_flow(root, kind, remove=True)
    assert json.loads(path.read_text(encoding="utf-8")) == existing
    path.write_text('{"hooks": "custom"}', encoding="utf-8")
    with pytest.raises(Problem):
        configure_flow(root, kind)
    assert json.loads(path.read_text(encoding="utf-8"))["hooks"] == "custom"


def test_flow_cli_respects_pairing_scope_and_live_changes(live, tmp_path):  # noqa: F811
    url, env = live
    with closing(Client(Binding(tmp_path, url, env["ANGYSYNC_ADMIN_KEY"]))) as admin:
        owner = admin.post("/workspaces", name="Demo", display="Mai")
    with closing(Client(Binding(tmp_path, url, owner["token"]))) as member:
        root = tmp_path / "workspace"
        root.mkdir()
        code = member.post("/agent-links")["code"]
        output = command(root, env, "pair", url + "/connect/claude#" + code, "--flow")
        assert "Project Flow hooks configured" in output and code not in output
        assert "agent_" not in (root / ".claude" / "settings.local.json").read_text(
            encoding="utf-8"
        )

        def submit(where, text, client="claude"):
            event = json.dumps(
                {"cwd": str(where), "hook_event_name": "UserPromptSubmit", "prompt": text}
            )
            assert json.loads(command(root, env, "flow-hook", client, stdin=event)) == {}

        submit(root, "off")
        member.post("/flow/preferences", enabled=True)
        submit(tmp_path, "outside")
        submit(root, "wrong observer", "codex")
        submit(root, "visible")
        member.post("/flow/preferences", enabled=False)
        submit(root, "disabled")
        assert [row["detail"] for row in member.get("/flow", kind="prompt")["events"]] == [
            "visible"
        ]
        command(root, env, "agent", "finish")
        code = member.post("/agent-links")["code"]
        command(root, env, "pair", url + "/connect/claude#" + code)
        member.post("/flow/preferences", enabled=True)
        submit(root, "old hook")
        assert [row["detail"] for row in member.get("/flow", kind="prompt")["events"]] == [
            "visible"
        ]
        command(root, env, "flow-setup", "claude")
        submit(root, "new authorization")
        command(root, env, "flow-setup", "claude", "--remove")
        submit(root, "removed observer")
        assert [row["detail"] for row in member.get("/flow", kind="prompt")["events"]] == [
            "new authorization",
            "visible",
        ]
        assert "flow-hook" not in (root / ".claude" / "settings.local.json").read_text(
            encoding="utf-8"
        )
