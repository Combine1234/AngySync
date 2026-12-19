"""Local onboarding for task-scoped agents. Secrets stay outside the user's checkout."""

import contextlib
import getpass
import itertools
import json
import re
import shutil
import sys
import tomllib
import warnings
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
from .credentials import protect, unlock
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
    for folder in project_folders(start, stop_at_login=False):
        path = config_path(folder)
        if path.is_file() and config_data(path).get("private"):
            raise PrivateProject("This project is private. Use 'angysync leave' before pairing.")
        if _file(folder).is_file():
            return folder
    return None


def _mcp_config(root):
    uvx = shutil.which("uvx")
    args = ["--root", str(root), "agent", "mcp"]
    # Windows console wrappers strip the suffix. Never pin a temporary uvx executable.
    if sys.platform == "win32":
        entry = Path(sys.argv[0])
        if entry.name.lower() == "angysync":
            entry = entry.with_suffix(".exe")
        if (
            entry.is_absolute()
            and entry.name.lower() == "angysync.exe"
            and entry.is_file()
            and not any(part.startswith("archive-v") for part in entry.parts)
        ):
            return {"command": str(entry), "args": args}
    if (
        sys.prefix != sys.base_prefix
        and "archive-v" not in sys.prefix
        and (
            Path(sys.executable)
            .with_name("angysync.exe" if sys.platform == "win32" else "angysync")
            .is_file()
        )
    ):
        return {"command": sys.executable, "args": ["-I", "-m", "angysync", *args]}
    if uvx:
        # Start the reviewed revision each time, not whatever main contains that day.
        from .tracking import _cached_package

        package = _cached_package(PACKAGE)
        if package != PACKAGE:
            return {"command": uvx, "args": ["--from", package, "angysync", *args]}
    # A wheel may have no VCS metadata. Reuse its interpreter instead of fetching HEAD.
    return {"command": sys.executable, "args": ["-I", "-m", "angysync", *args]}


def _codex_entry(config):
    return "\n[mcp_servers.angysync]\n" + "".join(
        k + " = " + json.dumps(v, ensure_ascii=False) + "\n" for k, v in config.items()
    )


def _other_revision(existing, config):
    """Our own uvx entry for this folder, differing only in the AngySync commit."""
    if not isinstance(existing, dict) or not isinstance(config, dict):
        return False
    old, new = existing.get("args"), config.get("args")
    return (
        existing.keys() == config.keys()
        and existing.get("command") == config.get("command")
        and isinstance(old, list)
        and isinstance(new, list)
        and len(old) == len(new) > 1
        and all(a == b for i, (a, b) in enumerate(zip(old, new, strict=True)) if i != 1)
        and all(
            re.fullmatch(re.escape(PACKAGE) + "(?:@[a-f0-9]{40})?", str(x[1])) for x in (old, new)
        )
    )


def _launcher(entry):
    if not isinstance(entry, dict):
        return "invalid"
    command, args = entry.get("command"), entry.get("args", [])
    if (
        not isinstance(command, str)
        or not command.strip()
        or "\0" in command
        or "url" in entry
        or not isinstance(entry.get("env", {}), dict)
        or not all(isinstance(value, str) for value in entry.get("env", {}).values())
        or not isinstance(args, list)
        or not all(isinstance(arg, str) and "\0" not in arg for arg in args)
        or not isinstance(entry.get("enabled", True), bool)
    ):
        return "invalid"
    return "valid" if entry.get("enabled", True) else "disabled"


def _codex_servers(text):
    try:
        servers = tomllib.loads(text).get("mcp_servers", {})
    except ValueError:
        raise Problem("Invalid Codex configuration. Existing settings kept.") from None
    if not isinstance(servers, dict):
        raise Problem("Invalid MCP server table. Existing settings kept.")
    return servers


def _project_mcp(root):
    target = root / ".codex" / "config.toml"
    try:
        if target.is_symlink() or target.parent.is_symlink() or target.resolve() != target:
            return "invalid", None
        if not target.exists():
            return "absent", None
        servers = _codex_servers(target.read_text("utf-8-sig"))
    except (Problem, OSError, ValueError, RuntimeError):
        return "invalid", None
    if "angysync" not in servers:
        return "absent", None
    entry = servers["angysync"]
    state = _launcher(entry)
    if state == "invalid":
        return state, None
    args = entry.get("args", [])
    revision = None
    if len(args) > 1 and args[0] == "--from":
        match = re.fullmatch(re.escape(PACKAGE) + r"@([a-f0-9]{40})", args[1])
        if match:
            revision = match[1]
        elif args[1] == PACKAGE:
            revision = "unpinned"
    return state, revision


def configure_codex(root: Path, config):
    """Add or update one entry when requested. Preserve other config and never follow links."""
    if _launcher(config) != "valid":
        raise Problem("Invalid project launcher. Existing settings kept.")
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
    text = old.decode("utf-8-sig")
    existing = _codex_servers(text)
    if "angysync" in existing:
        current = existing["angysync"]
        if _launcher(current) != "valid":
            raise Problem("Kept your invalid or disabled angysync MCP entry. Review it first.")
        if current == config:
            return
        if not _other_revision(current, config) or text.count(_codex_entry(current)) != 1:
            raise Problem("Kept your existing angysync MCP entry. Check it before using MCP.")
        updated = text.replace(_codex_entry(current), _codex_entry(config))
    else:
        updated = text + _codex_entry(config)
    if _codex_servers(updated).get("angysync") != config:
        raise Problem("Could not verify Codex settings. Existing configuration kept.")
    if old.startswith(b"\xef\xbb\xbf"):
        updated = "\ufeff" + updated
    if (target.read_bytes() if target.is_file() else b"") != old:
        raise Problem("Codex configuration changed. No edits made.")
    private_write(target, updated, newline="")


def _existing(root, *, offline_start=False):
    data = unlock(json.loads(_file(root).read_text(encoding="utf-8")))
    if data.get("repo"):
        check_repository(data, repository(root)[0])
    if data.get("device_grant"):
        from .device_client import resolve_device

        return resolve_device(root, offline_start=offline_start)
    room = safe_id(data["room"]) if data.get("room") else None
    return Binding(root, server_url(data["server"]), data["token"], room), safe_id(data["job"])


def _paired_root(root):
    return next((p for p in project_folders(root, stop_at_login=False) if _file(p).is_file()), None)


def paired_client(root):
    """Open the nearest verified task grant, including in a member checkout."""
    from .device_client import check_member_binding, verify_client

    root = root.resolve(strict=True)
    found = paired_root(root)
    if found is None:
        return None
    check_member_binding(found, cwd=root)
    binding, job = _existing(found)
    client = Client(binding)
    try:
        verify_client(client, job, cwd=root)
    except BaseException:
        client.close()
        raise
    return client, job


def track_reservations(client, job, keeper):
    """Renew files claimed by separate commands while this watcher runs."""
    leases = client.get("/state")["leases"]
    keeper.touch(job, [lease["id"] for lease in leases if lease["job"] == job])


def _hidden(label):
    if not sys.stdin.isatty():
        raise Problem("Hidden input requires an interactive terminal.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(label)
        except (getpass.GetPassWarning, EOFError) as exc:
            raise Problem(
                "Hidden input is unavailable. Run this command in a local terminal."
            ) from exc


def pair(root, args):
    if not root.is_dir() or home().is_relative_to(root) or root.is_relative_to(home()):
        raise Problem("Choose a project outside the directory holding AngySync credentials.")
    paired_root(root)
    repo = repository(root)[0]
    link = args.link or _hidden("One-time agent link: ")
    url, name, code = parse_link(link)
    path = _file(root)
    before = path.read_bytes() if path.is_file() else None
    if before is not None:
        if json.loads(before).get("device_grant"):
            raise Problem(
                "This folder has a remembered device. Review or forget it before pairing again."
            )
        previous, _ = _existing(root)
        with closing(Client(previous)) as client:
            try:
                client.get("/state")
            except Problem as err:
                if not str(err).startswith("HTTP 401:"):
                    raise
            else:
                raise Problem(
                    "Already paired. Use agent status, or agent finish before pairing again. "
                    "If finish reports a mismatch, use agent forget and end the task on the website."
                )
    from .device_client import _locked, check_member_binding, expected_room

    expected = expected_room(root, url)
    request = {
        "code": code,
        "agent": NAMES[name],
        "device": args.device,
        "mode": args.mode,
        "model": args.model,
    }
    with closing(Client(Binding(root, url, ""))) as client:
        try:
            result = client.post(
                "/agent-pair", **request, **({"room": expected} if expected else {})
            )
        except Problem as err:
            # A host from before this check rejects the field without using the link.
            if not expected or not str(err).startswith("HTTP 422: body.room:"):
                raise
            result = client.post("/agent-pair", **request)
    job = safe_id(result["id"])
    token = result["token"]
    if not re.fullmatch(r"agent_[a-zA-Z0-9_-]{43}", token):
        raise Problem("Provider did not return a task-scoped grant.")
    binding = {"server": url, "token": token, "job": job, "client": name}
    binding["repo"] = repo
    if result.get("room"):
        binding.update(room=safe_id(result["room"]), room_name=result.get("room_name"))
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _locked(path):
            # A second client can pair or finish while the provider redeems the link.
            if (path.read_bytes() if path.is_file() else None) != before:
                raise Problem("This folder's pairing changed. Check agent status before retrying.")
            check_member_binding(root, binding)
            private_write(path, json.dumps(protect(binding)))
    except (Problem, OSError, ValueError):
        # The link is spent, so end its task instead of leaving one nobody can reach.
        with (
            contextlib.suppress(Problem),
            closing(Client(Binding(root, url, token))) as client,
        ):
            client.post(f"/jobs/{job}/finish")
        raise
    print(
        f"Paired {NAMES[name]} as task #{int(result['seq'])}. Access lasts up to 24 hours or until finished."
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


def doctor(root):
    """Report local metadata only. Never reveal addresses, identifiers, paths or tokens."""
    from . import __version__
    from .credentials import binding_format
    from .device_client import check_member_binding
    from .tracking import _cached_package

    root = root.resolve(strict=True)
    member_root = next((p for p in project_folders(root) if config_path(p).is_file()), None)
    member = _metadata(config_path(member_root)) if member_root else None
    found = _paired_root(root)
    path = _file(found) if found else None
    task = _metadata(path) if path else None
    if member is not None and (not member.get("room") or not member.get("server")):
        state = "unverified_cli"
    elif task is None or binding_format(task) == "device_only":
        state = "no_task"
    elif binding_format(task) == "invalid" or not all(
        task.get(k) for k in ("job", "room", "server")
    ):
        state = "unverified_task"
    elif member is None:
        state = "task_only"
    else:
        try:
            # Match the guard, including any logins between this folder and the paired root.
            check_member_binding(found, task, cwd=root)
        except Problem:
            state = "workspace_mismatch"
        except (OSError, KeyError, ValueError, TypeError):
            state = "unverified_cli"
        else:
            state = "matching_metadata"
    config_state, revision = _project_mcp(found or member_root or root)
    return {
        "cli_version": __version__,
        "cli_revision": _cached_package(PACKAGE).partition("@")[2] or None,
        "local_check": state,
        "online_verified": False,
        "task_present": binding_format(task) in ("file", "windows_dpapi"),
        "member_storage": binding_format(member),
        "task_storage": binding_format(task),
        "project_mcp": config_state == "valid",
        "project_mcp_state": config_state,
        "mcp_revision": revision,
    }


def _metadata(path):
    try:
        data = json.loads(path.read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def upgrade(root, target, *, apply=False):
    """Explicit, offline and limited to the exact project root."""
    from .credentials import migrate

    if target == "mcp":
        state, previous = _project_mcp(root)
        if state != "valid" or not previous or not _file(root).is_file():
            raise Problem("Run at the paired root with an existing AngySync uvx configuration.")
        config = _mcp_config(root)
        args = config.get("args", [])
        if (
            len(args) < 2
            or args[0] != "--from"
            or not re.fullmatch(re.escape(PACKAGE) + r"@[a-f0-9]{40}", args[1])
        ):
            raise Problem("Use a pinned AngySync Git installation to update a uvx launcher.")
        if apply:
            configure_codex(root, config)
        return {
            "target": target,
            "previous": previous,
            "revision": args[1].split("@")[-1],
            "applied": apply,
        }
    if target not in {"member", "task"}:
        raise Problem("Choose the member or task credential for this folder.")
    path = _file(root) if target == "task" else config_path(root)
    return {"target": target, **migrate(path, apply=apply)}


def run_agent_bridge(found: Path | None, *, cwd=None):
    """An ended task must never fall back to the folder's unrelated member login."""
    from mcp.server.fastmcp import FastMCP

    from .bridge import run_bridge

    if found:
        from .device_client import check_member_binding, verify_client

        check_member_binding(found, cwd=cwd)
        binding, job = _existing(found, offline_start=True)
        with closing(Client(binding)) as client:
            verify_client(client, job, cwd=cwd)
            try:
                state = client.get("/state")
            except Problem as exc:
                if str(exc).startswith("Could not reach"):
                    return run_bridge(client, job)
                if not str(exc).startswith("HTTP 401:"):
                    raise
            else:
                if state.get("role") != "agent":
                    raise Problem("Expected a task-scoped agent credential.")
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
    from .cli import (
        active_job,
        assignment_command,
        history,
        output,
        read_inbox,
        release_command,
        report_subagent,
    )

    if args.action == "pair":
        return pair(root, args)
    if args.operation == "doctor":
        return output(doctor(root))
    if args.operation == "upgrade":
        return output(upgrade(root, args.target, apply=args.apply))
    found = paired_root(root)
    if args.operation == "mcp":
        return run_agent_bridge(found, cwd=root)
    if found is None:
        raise Problem("No paired agent here. Use Connect agent in the workspace first.")
    op = args.operation
    if op == "forget":
        if found != root:
            raise Problem("Run forget in the paired folder")
        _file(found).unlink()
        print("Local pairing removed. Revoke this device on the website to end remote access.")
        return
    from .device_client import check_member_binding

    check_member_binding(found, cwd=root)
    binding, job = _existing(found, offline_start=op in ("mcp", "watch"))
    prefix = f"/jobs/{job}/"
    with closing(Client(binding)) as client:
        from .device_client import finish_task, remember, verify_client, workspace_overview

        verify_client(client, job, cwd=root)
        if op == "receive" and (args.wait is not None or args.after is not None):
            return output(read_inbox(client, job, wait=args.wait, after=args.after))
        if op == "updates":
            return output(client.get(prefix + "updates", cursor=args.cursor))
        if op == "share-prompt":
            from .flow_text import WITHHELD, prompt_text
            from .tracking import prompt_if_enabled

            if not client.get("/state").get("share_prompts"):
                raise Problem("Prompt sharing is off. Nothing sent.")
            text = prompt_text(_hidden("Public prompt to review: "))
            if not text or text == WITHHELD:
                raise Problem("Empty or sensitive prompt. Nothing sent.")
            print("Everyone in this workspace will see the following text:")
            print(text)
            if input("Type SHARE to publish, or press Enter to cancel: ") != "SHARE":
                return output({"shared": False, "reason": "cancelled"})
            return output(prompt_if_enabled(client, job, text))
        if op == "remember":
            from .device_client import folder_id
            from .devices import normalize_folders

            if found != root:
                raise Problem("Run remember in the paired project root")
            folders = normalize_folders(args.folders)
            folder_id(found, folders)
            if not args.confirm:
                return output(
                    {
                        "room": client.get("/state")["room"],
                        "device": args.device,
                        "folders": folders,
                        "next": "Review these folders, then add --confirm. Only files selected for a draft will sync.",
                    }
                )
            return output(remember(client, job, args.device, folders))
        if op == "brief":
            from .device_client import read_brief

            return output(read_brief(client, args.after))
        if op == "compare":
            from .draft_client import compare_local

            return output(compare_local(client, job, args.draft, save=args.save))
        if op == "sync":
            from .draft_client import DraftWatcher

            return output(
                DraftWatcher(client, job).tick(force=True, include_existing=args.include_existing)
            )
        if op == "finish":
            return output(finish_task(client, job))
        if op == "watch":
            from .bridge import Keeper
            from .draft_client import watch_drafts

            keeper = Keeper(client, channel="watch")
            keeper.touch(job, [])
            from .bridge import keep_alive

            with keep_alive(keeper), watch_drafts(client, job, keeper):
                print(
                    "Watching the selected draft and connection. Ctrl+C stops this watcher.",
                    flush=True,
                )
                for tick in itertools.count():
                    current = keeper.running_job(job)
                    if not current:
                        raise Problem("Connection ended. Check agent status before resuming.")
                    if tick % 5 == 0:
                        with contextlib.suppress(Problem):
                            track_reservations(client, current, keeper)
                    if keeper.stop.wait(4):
                        break
        client.post(prefix + "heartbeat", leases=[])
        if op in ("activity", "exchanges"):
            return output(history(client, op, args))
        if op == "status":
            if args.overview:
                from .device_client import compact_overview

                return output({"paired_job": job, **compact_overview(client)})
            return output(
                {
                    "paired_job": job,
                    **workspace_overview(client),
                    **client.get("/exchanges", job=job, limit=10),
                }
            )
        if op in ("plan", "claim"):
            workspace_overview(client)
        if op == "plan":
            result = client.post(
                prefix + op, title=args.text, role="Working", mode=args.mode, model=args.model
            )
        elif op == "subagent":
            result = report_subagent(client, job, args)
        elif op in ("assign", "assignment", "assignments"):
            result = assignment_command(client, op, args, job)
        elif op == "claim":
            paths = [local_path(found, path, root, paired=True) for path in args.paths]
            result = client.post(prefix + op, paths=paths, atomic=True)
            if not result["ok"]:
                output(result)
                return 3
        elif op == "release":
            return release_command(client, job, args.leases)
        elif op == "ask":
            result = client.post(
                prefix + "ask",
                to=active_job(client, args.to),
                text=args.text,
                via="cli",
                **({"lease": safe_id(args.lease)} if args.lease is not None else {}),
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
            result = read_inbox(client, job)
        output(result)
