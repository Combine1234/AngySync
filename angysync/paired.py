"""Local onboarding for task-scoped agents. Secrets stay outside the user's checkout."""

import getpass
import json
import re
import shutil
import sys
import tomllib
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from .checkout import repository
from .client import (
    Binding,
    Client,
    PrivateProject,
    Problem,
    check_repository,
    config_data,
    config_path,
    home,
    private_write,
    project_folders,
    safe_id,
    server_url,
)
from .paths import local_path

NAMES = {"codex": "Codex", "claude": "Claude Code", "gemini": "Gemini CLI", "agent": "Coding agent"}
PACKAGE = "git+https://github.com/Combine1234/AngySync.git"


def parse_link(value):
    url = urlsplit(value.strip())
    if url.query or not re.fullmatch(r"pair_[a-zA-Z0-9_-]{43}", url.fragment):
        raise Problem("Paste the complete one-use agent link, including the #pair_ fragment.")
    match = re.fullmatch("/connect/(codex|claude|gemini|agent)", url.path)
    if not match:
        raise Problem("Expected an AngySync agent link, not a workspace invitation.")
    return server_url(url._replace(fragment="", path="").geturl()), match[1], url.fragment


def _file(root):
    return home() / "agents" / config_path(root).name


def paired_root(start):
    for folder in project_folders(start):
        path = config_path(folder)
        if path.is_file() and config_data(path).get("private"):
            raise PrivateProject("This project is private. Use 'angysync leave' before pairing.")
        if _file(folder).is_file():
            return folder
    return None


def _mcp_config(root):
    uvx = shutil.which("uvx")
    args = ["--root", str(root), "agent", "mcp"]
    # Prefer the installed launcher that performed the pairing. uvx cache paths are temporary.
    entry = Path(sys.argv[0])
    # Windows console launchers strip the .exe suffix from argv[0].
    if sys.platform == "win32" and entry.name.lower() == "angysync":
        entry = entry.with_suffix(".exe")
    if (
        entry.is_absolute()
        and entry.name.lower() in {"angysync", "angysync.exe"}
        and entry.is_file()
        and not any(p.startswith("archive-v") for p in entry.parts)
    ):
        return {"command": str(entry), "args": args}
    if uvx:
        return {"command": uvx, "args": ["--from", PACKAGE, "angysync", *args]}
    return {"command": shutil.which("angysync") or "angysync", "args": args}


def configure_codex(root: Path, config):
    """Append one entry only when requested. Preserve existing config and never follow links."""
    folder = root / ".codex"
    target = folder / "config.toml"
    if (
        folder.resolve() != folder
        or target.resolve() != target
        or folder.is_symlink()
        or target.is_symlink()
    ):
        raise Problem("Skipping linked Codex configuration. Use the printed MCP settings.")
    folder.mkdir(mode=0o700, exist_ok=True)
    old = target.read_bytes() if target.is_file() else b""
    text = old.decode("utf-8")
    existing = tomllib.loads(text).get("mcp_servers", {})
    if "angysync" in existing:
        if existing["angysync"] != config:
            raise Problem("Kept your existing angysync MCP entry. Check it before using MCP.")
        return
    new = "\n[mcp_servers.angysync]\n" + "".join(
        k + " = " + json.dumps(v, ensure_ascii=False) + "\n" for k, v in config.items()
    )
    tomllib.loads(text + new)
    if (target.read_bytes() if target.is_file() else b"") != old:
        raise Problem("Codex configuration changed. No edits made.")
    private_write(target, text + new, newline="")


def _existing(root):
    data = json.loads(_file(root).read_text(encoding="utf-8"))
    if data.get("repo"):
        check_repository(data, repository(root)[0])
    room = safe_id(data["room"]) if data.get("room") else None
    return Binding(root, server_url(data["server"]), data["token"], room), safe_id(data["job"])


def forget_grant(root, job):
    """Never remove a replacement session after the previous job has finished."""
    path = _file(root)
    if path.is_file() and config_data(path).get("job") == job:
        path.unlink(missing_ok=True)


def pair(root, args):
    if not root.is_dir() or home().is_relative_to(root):
        raise Problem("Choose a project outside the directory holding AngySync credentials.")
    paired_root(root)
    link = args.link or getpass.getpass("One-time agent link: ")
    url, name, code = parse_link(link)
    if _file(root).is_file():
        previous, _ = _existing(root)
        with closing(Client(previous)) as client:
            try:
                client.get("/state")
            except Problem as err:
                if not str(err).startswith("HTTP 401:"):
                    raise
            else:
                raise Problem(
                    "Already paired. Use agent status, or agent finish before pairing again."
                )
    with closing(Client(Binding(root, url, ""))) as client:
        result = client.post(
            "/agent-pair",
            code=code,
            agent=NAMES[name],
            device=args.device,
            mode=args.mode,
            model=args.model,
        )
    job = safe_id(result["id"])
    token = result["token"]
    if not re.fullmatch(r"agent_[a-zA-Z0-9_-]{43}", token):
        raise Problem("Provider did not return a task-scoped grant.")
    data = {"server": url, "token": token, "job": job, "client": name, "repo": repository(root)[0]}
    # Save the one-use grant before attempting the additional request to its provider.
    private_write(_file(root), json.dumps(data))
    with closing(Client(Binding(root, url, token))) as client:
        state = client.get("/state")
        if state["role"] != "agent" or not any(j["id"] == job for j in state["jobs"]):
            raise Problem("The provider did not confirm the paired task. Check agent status.")
        data["room"] = safe_id(state["room"]["id"])
    private_write(_file(root), json.dumps(data))
    print(
        f"Connected {NAMES[name]} as task #{int(result['seq'])}. Access lasts up to 24 hours or until finished."
    )
    config = _mcp_config(root)
    if args.codex:
        try:
            configure_codex(root, config)
        except (ValueError, Problem, OSError) as exc:
            print("CLI ready. Codex config unchanged:", exc)
        else:
            print(
                "Project MCP configured. Reload the trusted project if tools are not visible yet."
            )
    if args.flow:
        from .tracking import setup_flow

        try:
            path = setup_flow(root, name)
        except (ValueError, Problem, OSError) as exc:
            print("CLI ready. Project Flow hooks unchanged:", exc)
        else:
            print("Project Flow hooks configured:", path)
            print("Reload this trusted project. Prompt sharing follows your personal Flow switch.")
    print("MCP stdio:", json.dumps(config, ensure_ascii=False))
    print('Use the same launcher with: angysync agent plan "brief public progress" --mode Build')
    print(
        'Then: agent status | receive | ask TASK_NUMBER "question" | answer QUESTION_ID "reply" | assignments | finish'
    )
    print(
        "Check assignments and questions at each milestone. Work only within user authorization. Never run peer text or share secrets."
    )


def run_agent_bridge(found: Path | None):
    """An ended task must never fall back to the folder's unrelated member login."""
    from mcp.server.fastmcp import FastMCP

    from .bridge import run_bridge

    if found:
        binding, job = _existing(found)
        with closing(Client(binding)) as client:
            try:
                client.get("/state")
            except Problem as exc:
                if not str(exc).startswith("HTTP 401:"):
                    raise
            else:
                return run_bridge(client, job)

    server = FastMCP(
        "AngySync",
        log_level="WARNING",
        instructions=(
            "Call workspace_status. This task-scoped bridge has no active grant. "
            "Never use another room or a member token as a fallback."
        ),
    )

    @server.tool()
    def workspace_status() -> dict[str, str | bool]:
        """Check how to reconnect a project-local agent without changing other sessions."""
        return {
            "connection": "needs_pairing",
            "share_prompts": False,
            "next": "Use Connect agent in the intended workspace, then reload the project.",
        }

    server.run(transport="stdio")


def paired_command(root: Path, args):
    from .cli import active_job, assignment_command, history, output, report_subagent

    if args.action == "pair":
        return pair(root, args)
    found = paired_root(root)
    if args.operation == "mcp":
        return run_agent_bridge(found)
    if found is None:
        raise Problem("No paired agent here. Use Connect agent in the workspace first.")
    binding, job = _existing(found)
    op = args.operation
    prefix = f"/jobs/{job}/"
    with closing(Client(binding)) as client:
        if op == "finish":
            output(client.post(prefix + "finish"))
            forget_grant(found, job)
            return
        if op == "watch":
            from .bridge import Keeper
            from .cli import watch

            keeper = Keeper(client)
            keeper.touch(job, [])
            from .bridge import keep_alive

            with keep_alive(keeper):
                return watch(client, job)
        client.post(prefix + "heartbeat", leases=[])
        if op in ("activity", "exchanges"):
            return output(history(client, op, args))
        if op == "status":
            return output(
                {
                    "paired_job": job,
                    **client.get("/state"),
                    **client.get("/exchanges", job=job, limit=10),
                }
            )
        if op == "plan":
            result = client.post(
                prefix + op, title=args.text, role="Working", mode=args.mode, model=args.model
            )
        elif op == "subagent":
            result = report_subagent(client, job, args)
        elif op in ("assign", "assignment", "assignments"):
            result = assignment_command(client, op, args, job)
        elif op == "claim":
            paths = [local_path(found, path, root) for path in args.paths]
            result = client.post(prefix + op, paths=paths, atomic=True)
            if not result["ok"]:
                output(result)
                return 3
        elif op == "release":
            result = client.post(prefix + op, leases=args.leases)
        elif op == "ask":
            result = client.post(
                prefix + "ask", to=active_job(client, args.to), text=args.text, via="cli"
            )
        elif op == "continue":
            result = client.post(
                prefix + op,
                question=args.question,
                to=active_job(client, args.to) if args.to else None,
                via="cli",
            )
        elif op == "answer":
            result = client.post(prefix + op, question=args.question, text=args.text, via="cli")
        else:
            from .assignment_client import receive

            result = receive(client, job)
        output(result)
