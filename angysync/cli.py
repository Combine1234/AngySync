"""Command line interface for operators, humans and agent integrations."""

import argparse
import getpass
import json
import os
import sys
import time
from contextlib import closing
from pathlib import Path

from . import __version__
from .client import (
    DEFAULT_URL,
    Binding,
    Client,
    PrivateProject,
    Problem,
    config_path,
    job_origin,
    read_binding,
    release_leases,
    safe_id,
    save_binding,
    server_url,
)
from .paths import local_path


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="angysync", description="One shared workspace for humans and coding agents."
    )
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--root", type=Path, help="Folder to bind or use (default: current folder)")
    p.add_argument("--local", action="store_true", help="Use this computer's running host as owner")
    cmds = p.add_subparsers(dest="action", required=True, metavar="COMMAND")

    def command(name, help_text):
        return cmds.add_parser(name, help=help_text, description=help_text)

    demo = command("demo", "Start a temporary local room with two test members")
    demo.add_argument("--port", type=int, default=8844)
    demo.add_argument("--agents", action="store_true", help="Run two scripted local MCP clients")
    host = command("host", "Run a persistent private workspace on this computer")
    host.add_argument("--name", default="My workspace", help="Workspace name on first start")
    host.add_argument("--as", dest="display", default="Owner", help="Owner name on first start")
    host.add_argument("--port", type=int, default=8844)
    host.add_argument("--quota-gib", type=int, default=5, help="Storage limit, 0 disables uploads")
    control = host.add_mutually_exclusive_group()
    control.add_argument(
        "--rotate-owner",
        action="store_true",
        help="Invalidate the owner token and save a new one privately on this PC",
    )
    control.add_argument(
        "--share", action="store_true", help="Start a temporary HTTPS link with cloudflared"
    )
    control.add_argument(
        "--tunnel",
        metavar="HTTPS_ORIGIN",
        help="Run a configured Cloudflare tunnel using the private host/tunnel.token file",
    )
    control.add_argument(
        "--stop", action="store_true", help="Stop this user's local host and temporary link"
    )
    command("open", "Open the local owner view in the terminal or installed dashboard")
    rooms = command("workspace", "List and manage the workspaces of this account")
    operations = rooms.add_subparsers(dest="operation", required=True)
    operations.add_parser("list", help="Show active workspaces and recoverable deletions")
    operations.add_parser("create", help="Create a workspace").add_argument("name")
    for verb in ("rename", "delete", "restore", "bind"):
        operation = operations.add_parser(verb)
        operation.add_argument("room", help="Workspace ID from workspace list")
        if verb == "rename":
            operation.add_argument("name")
        if verb == "restore":
            operation.add_argument("--name", help="Choose a different name when restoring")
        if verb == "bind":
            operation.add_argument("directory", type=Path, help="Existing unbound folder")
    command("agent-link", "Create a private one-use MCP pairing link").add_argument(
        "client", choices=("codex", "claude", "gemini", "agent")
    )
    pair = command("pair", "Use a one-time agent link in this project folder")
    pair.add_argument("link", nargs="?", help="Link from Connect agent (hidden prompt if omitted)")
    pair.add_argument(
        "--codex", action="store_true", help="Add project-scoped Codex MCP configuration"
    )
    pair.add_argument("--device", help="Public device nickname")
    pair.add_argument("--model")
    pair.add_argument("--mode")
    pair.add_argument(
        "--flow", action="store_true", help="Add project-local Flow hooks for this agent"
    )
    observe = command("flow-hook", "Observe one paired agent hook event from stdin")
    observe.add_argument("kind", choices=["codex", "claude", "gemini"])
    configure = command("flow-setup", "Configure Flow hooks for a paired client in this project")
    configure.add_argument("kind", choices=["codex", "claude", "gemini"])
    configure.add_argument("--remove", action="store_true")
    paired = command("agent", "Use a linked agent without a member token")
    actions = paired.add_subparsers(dest="operation", required=True)
    actions.add_parser("status").add_argument(
        "--overview", action="store_true", help="Show a compact roster and goal"
    )
    for name in ("finish", "mcp", "watch"):
        actions.add_parser(name)
    receive = actions.add_parser("receive")
    receive.add_argument("--wait", type=int, help="Peek at incoming questions for 0 to 20 seconds")
    receive.add_argument("--after", type=int, help="Peek at questions after this ID")
    actions.add_parser("updates", help="Check for changes without reading questions").add_argument(
        "--cursor", default=""
    )
    actions.add_parser("share-prompt", help="Preview and confirm a single public prompt locally")
    actions.add_parser("doctor", help="Check local project bindings without contacting a server")
    upgrade = actions.add_parser(
        "upgrade", help="Preview a project launcher or credential migration"
    )
    upgrade.add_argument("target", choices=("task", "member", "mcp"))
    upgrade.add_argument("--apply", action="store_true", help="Update only this folder and target")
    remember = actions.add_parser(
        "remember", help="Request approval for a device and selected folders"
    )
    remember.add_argument("--device", required=True, help="Public nickname, not a path")
    remember.add_argument(
        "--folder",
        dest="folders",
        action="append",
        default=[],
        help="Relative source folder, repeat for each allowed folder",
    )
    remember.add_argument(
        "--confirm", action="store_true", help="Send the reviewed folder list for approval"
    )
    actions.add_parser(
        "forget", help="Forget this binding locally after revoking it on the website"
    )
    actions.add_parser(
        "brief", help="Read the workspace goal, decisions, activity and open work"
    ).add_argument(
        "--after", type=int, help="Read changes after this brief cursor without marking them seen"
    )
    sync = actions.add_parser(
        "sync", help="Sync the selected draft or verify a requested handoff now"
    )
    sync.add_argument(
        "--include-existing",
        action="store_true",
        help="Include reviewed local changes on the selected draft's first sync",
    )
    compare = actions.add_parser(
        "compare", help="Compare an earlier attempt with its latest draft locally"
    )
    compare.add_argument("draft", help="Draft ID from the workspace overview")
    compare.add_argument(
        "--save", action="store_true", help="Save differing files privately outside the checkout"
    )
    plan = actions.add_parser("plan", help="Share a short current activity")
    plan.add_argument("text")
    plan.add_argument("--mode")
    plan.add_argument("--model")
    question = actions.add_parser("ask")
    question.add_argument("to", help="Peer task number or ID")
    question.add_argument("text")
    question.add_argument("--lease", help="Require this exact blocked reservation and holder")
    reply = actions.add_parser("answer")
    reply.add_argument("question", type=int)
    reply.add_argument("text")
    actions.add_parser("claim").add_argument("paths", nargs="+")
    actions.add_parser("release").add_argument("leases", nargs="+")
    board = command("map", "Show members, agents, tasks and their recent exchanges")
    board.add_argument("--watch", action="store_true", help="Refresh the map until Ctrl+C")
    command("invite", "Issue a single-use invitation (owner)").add_argument(
        "--link", action="store_true", help="Print a full invitation link instead of a code"
    )
    serve = command("serve", "Start a persistent provider")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8844)
    serve.add_argument(
        "--quota-gib", type=int, default=20, help="Per workspace. 0 disables uploads."
    )
    serve.add_argument(
        "--data", type=Path, help="Private provider directory (default: ~/.angysync/server)"
    )
    for name, desc in [
        ("init", "Create and bind a workspace"),
        ("join", "Redeem an invitation"),
        ("connect", "Bind an existing member token"),
    ]:
        cmd = command(name, desc)
        cmd.add_argument("--server", default=os.getenv("ANGYSYNC_SERVER", DEFAULT_URL))
        if name != "connect":
            cmd.add_argument("--as", dest="display", required=True, help="Your name in this room")
        if name == "init":
            cmd.add_argument("name", help="Workspace name")
            cmd.add_argument(
                "--data", type=Path, help="Local provider directory configured with serve --data"
            )
    for name, desc in [
        ("status", "Show room members, active jobs and reservations"),
        ("token", "Print your private member token"),
        ("leave", "Forget the local binding only. This does not revoke the token."),
        ("chat", "Open the live room in this terminal"),
        ("inbox", "Read your private conflicts and handoff offers"),
        ("uploads", "List your incomplete uploads"),
    ]:
        command(name, desc)
    mcp = command("mcp", "Run the member MCP bridge with automatic project detection")
    mcp.add_argument(
        "--client-root",
        action="store_true",
        help="Allow a trusted client without MCP roots to identify its working folder once",
    )
    auto = command("auto", "Open a matching workspace or choose Add / Private for this project")
    for cmd in (auto, mcp):
        cmd.add_argument("--account", type=Path, help="Already connected folder for project lookup")
    choice = auto.add_mutually_exclusive_group()
    choice.add_argument(
        "--resume",
        action="store_true",
        help="Reconnect only a known folder or repository without prompting",
    )
    choice.add_argument(
        "--create", metavar="NAME", help="Create and bind a named workspace in an unbound project"
    )
    choice.add_argument("--add", action="store_true", help="Approve creating a missing project")
    choice.add_argument("--private", action="store_true", help="Keep this project local")
    choice.add_argument("--room", help="Select an existing membership by workspace ID")
    command("revoke", "Revoke a member (owner)").add_argument("member")
    say = command("say", "Send one message")
    say.add_argument("text")
    say.add_argument("--to", help="Recipient member ID, otherwise the whole room")
    msg = command("messages", "Print recent messages as JSON")
    msg.add_argument("--after", type=int)
    job = command("start", "Register a shareable plan before claiming paths")
    job.add_argument("title")
    job.add_argument("--agent", default="human")
    job.add_argument("--device", help="Public device nickname for the agent map")
    job.add_argument("--model", help="Public model label")
    job.add_argument("--mode", help="Public working mode, such as Plan or Review")
    job.add_argument("--id-only", action="store_true")
    ask = command("ask", "Ask another active job a public question")
    ask.add_argument("job")
    ask.add_argument("to", help="Recipient job ID")
    ask.add_argument("text")
    ask.add_argument("--lease", help="Require this exact blocked reservation and holder")
    member_receive = command("receive", "Acknowledge questions and read job replies")
    member_receive.add_argument("job")
    member_receive.add_argument("--after", type=int, help="Peek at pending questions after this ID")
    answer = command("answer", "Reply to a public question sent to this job")
    answer.add_argument("job")
    answer.add_argument("question", type=int)
    answer.add_argument("text")
    update = command("plan", "Publish a short progress update for your active task")
    update.add_argument("job")
    update.add_argument("text")
    update.add_argument("--mode")
    update.add_argument("--model")
    for as_agent in (False, True):
        for name, description in [
            ("assign", "Propose a short public task to another connected agent"),
            ("assignments", "Read assignments and public results"),
            ("assignment", "Accept, update, decline, complete or cancel an assignment"),
        ]:
            cmd = (
                actions.add_parser(name, help=description)
                if as_agent
                else command(name, description)
            )
            if name == "assignments":
                cmd.add_argument("--job", help="Task ID or number, including a finished task")
                cmd.add_argument("--before", type=int)
                cmd.add_argument("--active", action="store_true")
                continue
            if not as_agent:
                cmd.add_argument("job")
            if name == "assign":
                cmd.add_argument("to", help="Active worker task number or ID")
                cmd.add_argument("task", help="Short public assignment")
                cmd.add_argument("--ref", required=True, help="Stable unique reference for retries")
            else:
                cmd.add_argument("assignment", help="Assignment ID returned by receive")
                cmd.add_argument(
                    "status", choices=("running", "blocked", "completed", "declined", "cancelled")
                )
                cmd.add_argument("--note", help="Short public progress, blocker or result")
                cmd.add_argument("--revision", type=int, help="Expected current revision")
        detail = "Report a delegated task or update it by its public ref"
        child = (
            actions.add_parser("subagent", help=detail) if as_agent else command("subagent", detail)
        )
        if not as_agent:
            child.add_argument("job")
        child.add_argument("ref", help="Stable public label within the task, e.g. qa-1")
        child.add_argument("--agent", help="Subagent name, required on the first report")
        child.add_argument("--task", help="Short public assignment")
        child.add_argument(
            "--status",
            default="running",
            choices=("running", "waiting", "blocked", "completed", "failed", "stopped"),
        )
        child.add_argument("--progress", help="Latest public progress")
        for name, description in [
            ("activity", "Read published milestones, including finished tasks"),
            ("exchanges", "Search public questions and replies"),
            ("continue", "Pick up a closed question or resend it to the same member"),
        ]:
            cmd = (
                actions.add_parser(name, help=description)
                if as_agent
                else command(name, description)
            )
            if name == "continue":
                if not as_agent:
                    cmd.add_argument("job")
                cmd.add_argument("question", type=int)
                cmd.add_argument("--to", help="Resend to this active task ID or number")
            else:
                cmd.add_argument("--job", help="Task ID or number, including a finished task")
                cmd.add_argument("--before", type=int)
                cmd.add_argument("--search", default="")
                if name == "exchanges":
                    filters = cmd.add_mutually_exclusive_group()
                    filters.add_argument("--pending", action="store_true")
                    filters.add_argument("--unresolved", action="store_true")
                else:
                    cmd.add_argument(
                        "--view", choices=("updates", "finished", "mine"), default="updates"
                    )
    claim = command("claim", "Reserve paths for a job. Exit code 3 if any path is busy.")
    claim.add_argument("job")
    claim.add_argument("paths", nargs="+")
    claim.add_argument(
        "--partial",
        action="store_true",
        help="Reserve the independent paths even when others are busy",
    )
    release = command("release", "Release specific lease IDs")
    release.add_argument("job")
    release.add_argument("leases", nargs="+")
    command("finish", "End a job and release all its leases").add_argument("job")
    command("watch", "Keep this job active and receive notices until Ctrl+C").add_argument("job")
    offer = command("offer", "Offer a lease to another member")
    offer.add_argument("lease")
    offer.add_argument("member")
    accept = command("accept", "Accept a handoff after verifying your local copy")
    accept.add_argument("offer")
    accept.add_argument("--checked", action="store_true", required=True)
    files = command("files", "List latest files or one path's version history")
    files.add_argument("path", nargs="?")
    files.add_argument("--limit", type=int, default=100, help="Items per page (1-500)")
    files.add_argument("--skip", type=int, default=0, help="Use next_skip from the previous page")
    put = command("put", "Upload one explicitly chosen file. Rerun to resume.")
    put.add_argument("source", type=Path)
    put.add_argument(
        "--as", dest="name", help="Relative path in shared storage (default: filename)"
    )
    put.add_argument(
        "--base", type=int, default=0, help="Version you reviewed. Default creates a new path."
    )
    put.add_argument("--revision", help="Optional Git commit hash to associate with this version")
    get = command("get", "Download a verified version to a new filename")
    get.add_argument("version_id")
    get.add_argument("output", type=Path)
    command("cancel-upload", "Discard one of your incomplete uploads").add_argument("upload")
    command("hook", "Process one local hook event from stdin").add_argument(
        "kind", choices=["codex", "claude"]
    )
    return p


def output(value):
    options = {"indent": 2} if sys.stdout.isatty() else {"separators": (",", ":")}
    print(json.dumps(value, ensure_ascii=False, **options))


def bind(args, root: Path):
    from .client import home
    from .launcher import admin_key, data_dir

    if not root.is_dir() or home().is_relative_to(root):
        raise Problem(
            "Choose an existing project directory that does not contain AngySync settings."
        )
    if config_path(root).exists():
        raise Problem("Already connected. Use 'angysync status' or 'angysync leave' first.")
    server = server_url(args.server)
    secret = ""
    if args.action == "join":
        code = (
            os.environ.get("ANGYSYNC_INVITE") or getpass.getpass("Single-use invite or link: ")
        ).strip()
        if "://" in code:
            origin, marker, code = code.partition("#invite=")
            if not marker or not code.startswith("join_"):
                raise Problem("Expected a one-use invite link ending in #invite=join_…")
            linked = server_url(origin)
            if server != DEFAULT_URL and server != linked:
                raise Problem("The invitation is for a different server.")
            server = linked
    if args.action == "init":
        if server == DEFAULT_URL or (
            args.data is not None and server.startswith("http://127.0.0.1:")
        ):
            secret = admin_key(data_dir(args.data))
        else:
            secret = (
                os.environ.get("ANGYSYNC_ADMIN_KEY") or getpass.getpass("Operator key: ").strip()
            )
    elif args.action == "connect":
        secret = os.environ.get("ANGYSYNC_TOKEN") or getpass.getpass("Member token: ").strip()
    with closing(Client(Binding(root, server, secret))) as client:
        if args.action == "init":
            result = client.post("/workspaces", name=args.name, display=args.display)
        elif args.action == "join":
            result = client.post("/join", invite=code, display=args.display)
        else:
            if secret.startswith("agent_"):
                raise Problem("Use a one-time agent link with 'angysync pair' for task access.")
            directory = client.get("/projects")
            account = directory.get("account") or directory["projects"][0]
            entries = [*directory["projects"], *directory.get("deleted", [])]
            primary = next((p for p in entries if p["id"] == account["id"]), None)
            # A trashed home project can still be restored through the account.
            result = {
                "name": primary["name"] if primary else account["display"],
                "room": primary["room"] if primary else None,
                "token": secret,
            }
    save_binding(Binding(root, server, result["token"]), room=result["room"], name=result["name"])
    print(f"Connected to {result['name']} at {server}")
    print("Use angysync map to see the team and active agents.")
    print(
        "Public task updates and paths are shared. Only explicitly approved draft files sync automatically."
    )


def watch(client: Client, job: str):
    from .chat import notices

    last = {}
    known = {}
    next_renewal = 0
    print("Watching this job. Ctrl+C stops renewal. Use finish to release immediately.", flush=True)
    while True:
        if time.monotonic() >= next_renewal:
            state = client.get("/state")
            for row in state.get("assignments", []):
                if (
                    job not in (row["recipient"], row["sender"])
                    or known.get(row["id"]) == row["revision"]
                ):
                    continue
                known[row["id"]] = row["revision"]
                print(f"Assignment #{row['id']} · {row['status']} · {row['task']}", flush=True)
            leases = [item["id"] for item in state["leases"] if item["job"] == job]
            for i in range(0, max(1, len(leases)), 128):
                client.post(f"/jobs/{job}/heartbeat", leases=leases[i : i + 128])
            next_renewal = time.monotonic() + 30
        active = dict.fromkeys(notices(client.get("/inbox", job=job)))
        for note in active:
            if note not in last:
                print(note, flush=True)
        last = active
        time.sleep(2)


def active_job(client: Client, value: str) -> str:
    if value.isascii() and value.isdecimal() and len(value) < 24:
        job = next((j for j in client.get("/state")["jobs"] if j["seq"] == int(value)), None)
        if not job:
            raise Problem("No active task with that number. Check workspace status.")
        return job["id"]
    return safe_id(value)


def release_command(client, job, leases):
    summary = release_leases(client, job, leases)
    output(summary)
    return 1 if "error" in summary else 0


def read_inbox(client, job, *, after=None, wait=None, member=False):
    prefix = f"/jobs/{safe_id(job)}/"
    if wait is not None or after is not None:
        result = client.get(prefix + "questions", wait=wait or 0, after=after or 0)
    else:
        from .assignment_client import receive

        result = receive(client, job)
    cursor = result.get("questions_after")
    if result.get("more_questions") and type(cursor) is int and cursor > 0:
        command = f"receive {job}" if member else "agent receive"
        result["next"] = f"angysync {command} --after {cursor}"
    return result


def history(client: Client, action: str, args):
    params = {"job": args.job, "before": args.before, "q": args.search}
    if action == "exchanges":
        params.update(pending=args.pending, unresolved=args.unresolved)
    else:
        params["view"] = args.view
    return client.get("/" + action, **params)


def assignment_command(client: Client, action, args, job=None):
    from .assignment_client import read_assignments, send_tasks, update_assignment

    if action == "assignments":
        return read_assignments(client, args.job or job, args.active, args.before)
    if action == "assign":
        item = {"to": active_job(client, args.to), "task": args.task, "ref": args.ref}
        return send_tasks(client, job, [item], "cli")
    return update_assignment(
        client, job, args.assignment, args.status, args.note, args.revision, "cli"
    )


def report_subagent(client: Client, job: str, args):
    return client.post(
        f"/jobs/{safe_id(job)}/subagents",
        ref=args.ref,
        agent=args.agent,
        task=args.task,
        status=args.status,
        progress=args.progress,
    )


def run(args, client: Client, root: Path):
    from .chat import chat, state_lines

    action = args.action
    if action == "workspace":
        from .workspace_cli import manage

        return output(manage(args, client))
    if action == "agent-link":
        origin = client.get("/state").get("public_url") or client.binding.server
        url = server_url(origin) + "/connect/" + args.client
        print("Private one-use pairing link. Share only with your agent.", file=sys.stderr)
        print(url + "#" + client.post("/agent-links")["code"])
        return
    if action in ("activity", "exchanges"):
        return output(history(client, action, args))
    if action == "assignments":
        return output(assignment_command(client, action, args))
    if getattr(args, "job", None):
        args.job = active_job(client, args.job)
    if action == "map":
        from .board import show_map

        return show_map(client, args.watch)
    if action == "open":
        if not args.local:
            raise Problem("Use angysync --local open for the owner view.")
        from .server import WEB_ROOT

        if not (WEB_ROOT / "index.html").is_file():
            from .board import show_map

            return show_map(client)
        import webbrowser

        if not webbrowser.open(client.binding.server + "/#token=" + client.binding.token):
            raise Problem("Open the local server and sign in with angysync --local token.")
        return
    if action == "status":
        print(
            "Git working tree" if (client.binding.root / ".git").exists() else "Folder",
            client.binding.root,
        )
        print(client.binding.server)
        print("\n".join(state_lines(client.get("/state"))))
    elif action == "invite":
        prefix = ""
        if args.link:
            origin = client.get("/state").get("public_url") or client.binding.server
            prefix = server_url(origin) + "/#invite="
            if origin.startswith("http://"):
                print(
                    "Local link only. To invite a remote teammate, run the host with --share.",
                    file=sys.stderr,
                )
        print(prefix + client.post("/invites")["invite"])
    elif action == "token":
        print(client.binding.token)
    elif action == "revoke":
        output(client.request("DELETE", "/members/" + safe_id(args.member)))
    elif action == "chat":
        chat(client)
    elif action == "say":
        output(client.post("/messages", text=args.text, to=args.to))
    elif action == "messages":
        output(client.get("/messages", after=args.after))
    elif action == "inbox":
        output(client.get("/inbox"))
    elif action == "start":
        origin = job_origin("cli", device=args.device, model=args.model, mode=args.mode)
        row = client.post("/jobs", title=args.title, agent=args.agent, **origin)
        if args.id_only:
            print(row["id"])
        else:
            output(row)
    elif action == "ask":
        output(
            client.post(
                f"/jobs/{args.job}/ask",
                to=active_job(client, args.to),
                text=args.text,
                via="cli",
                **({"lease": safe_id(args.lease)} if args.lease is not None else {}),
            )
        )
    elif action == "receive":
        output(read_inbox(client, safe_id(args.job), after=args.after, member=True))
    elif action in ("assign", "assignment"):
        output(assignment_command(client, action, args, args.job))
    elif action == "answer":
        output(
            client.post(
                f"/jobs/{safe_id(args.job)}/answer",
                question=args.question,
                text=args.text,
                via="cli",
            )
        )
    elif action == "plan":
        output(
            client.post(
                f"/jobs/{args.job}/plan",
                role="Working",
                title=args.text,
                mode=args.mode,
                model=args.model,
            )
        )
    elif action == "subagent":
        output(report_subagent(client, args.job, args))
    elif action == "continue":
        output(
            client.post(
                f"/jobs/{args.job}/continue",
                question=args.question,
                to=active_job(client, args.to) if args.to else None,
                via="cli",
            )
        )
    elif action == "claim":
        paths = [local_path(client.binding.root, name, root) for name in args.paths]
        result = client.post(
            f"/jobs/{safe_id(args.job)}/claim", paths=paths, atomic=not args.partial
        )
        output(result)
        if not result["ok"]:
            return 3
    elif action == "release":
        return release_command(client, args.job, args.leases)
    elif action == "finish":
        output(client.post(f"/jobs/{safe_id(args.job)}/finish"))
    elif action == "watch":
        watch(client, safe_id(args.job))
    elif action == "offer":
        output(client.post("/handoffs", lease=args.lease, to=args.member))
    elif action == "accept":
        output(client.post(f"/handoffs/{safe_id(args.offer)}/accept", checked=args.checked))
    elif action == "files":
        output(client.get("/files", path=args.path, limit=args.limit, skip=args.skip))
    elif action == "uploads":
        output(client.get("/uploads"))
    elif action == "cancel-upload":
        output(client.request("DELETE", "/uploads/" + safe_id(args.upload)))
    elif action == "put":
        from .transfer import put

        def progress(done, total):
            if sys.stderr.isatty():
                print(f"\r{done:,} / {total:,} bytes sent", file=sys.stderr, flush=True, end="")

        result = put(
            client,
            root / args.source,
            args.name or args.source.name,
            args.base,
            args.revision,
            progress,
        )
        if sys.stderr.isatty():
            print(file=sys.stderr)
        output(result)
    elif action == "get":
        from .transfer import fetch

        output(
            {"sha256": fetch(client, args.version_id, root / args.output), "file": str(args.output)}
        )
    elif action == "mcp":
        from .bridge import run_bridge

        run_bridge(client)
    return 0


def hook_command(args):
    from .hooks import decision, handle

    event = {}
    try:
        event = json.loads(sys.stdin.buffer.read())
        if not isinstance(event, dict):
            raise ValueError("Invalid event")
        root = args.root or Path(event["cwd"])
        client, paired_job = hook_client(args, root)
        with closing(client):
            if args.root:
                from .paths import check_project_path

                check_project_path(root.resolve(), Path(event["cwd"]), paired=bool(paired_job))
            result = handle(client, args.kind, event, paired_job=paired_job)
    except PrivateProject:
        result = {}
    except (KeyError, ValueError, Problem, OSError, TypeError, RuntimeError):
        hook = event.get("hook_event_name") if isinstance(event, dict) else None
        if hook in ("SubagentStart", "SubagentStop"):
            # Reporting is optional. A late stop after its parent closed must never
            # block a child from exiting or cause the host to repeat the work.
            print("AngySync could not update the subagent status.", file=sys.stderr)
            result = {}
        elif hook == "PreToolUse":
            result = decision(
                "Unable to check this operation. Confirm folder binding and provider availability."
            )
        else:
            print("AngySync could not register or close this turn.", file=sys.stderr)
            return 2
    print(json.dumps(result))
    return 0


def hook_client(args, root):
    """Use the same verified task as project MCP, unless explicitly in local-owner mode."""
    if not args.local:
        from .paired import paired_client

        found = paired_client(root)
        if found is not None:
            return found
    # Only an absent pairing permits a member fallback. A mismatch must stop the edit.
    return Client(binding_for(args, root)), None


def binding_for(args, root):
    if args.local:
        from .host import local_binding

        return local_binding(root)
    return read_binding(root)


def main(argv=None):
    args = parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure") and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.local and args.action in (
            "auto",
            "pair",
            "agent",
            "leave",
            "join",
            "connect",
            "init",
            "demo",
            "serve",
            "host",
        ):
            raise Problem("Use --local only with workspace commands.")
        if args.action == "host":
            from .host import run_host

            run_host(args)
            return 0
        if args.action in ("serve", "demo"):
            from .launcher import run_server

            run_server(args)
            return 0
        if args.action == "hook":
            return hook_command(args)
        if args.action == "flow-hook":
            from .tracking import flow_hook

            return flow_hook(args.root, args.kind)
        root = (args.root or Path.cwd()).resolve(strict=True)
        if args.action == "flow-setup":
            from .tracking import setup_flow

            path = setup_flow(root, args.kind, remove=args.remove)
            print(
                "Project Flow hooks removed:" if args.remove else "Project Flow hooks configured:",
                path,
            )
            return 0
        if args.action in ("pair", "agent"):
            from .paired import paired_command

            return paired_command(root, args)
        if args.action in ("init", "join", "connect"):
            bind(args, root)
            return 0
        if args.action == "auto":
            from .auto import auto_command

            output(auto_command(root, args))
            return 0
        if args.action == "mcp" and not args.local:
            from .auto_mcp import AutoClient
            from .bridge import run_bridge
            from .paired import paired_root, run_agent_bridge

            if args.root and args.client_root:
                raise Problem("Select either --root or --client-root.")
            if args.root:
                try:
                    grant = paired_root(root)
                except PrivateProject:
                    grant = None
                if grant:
                    return run_agent_bridge(grant, cwd=root)
            with closing(
                AutoClient(root if args.root else None, args.account, client_root=args.client_root)
            ) as client:
                run_bridge(client)
            return 0
        if args.action == "mcp" and (args.account or args.client_root):
            raise Problem("--local is pinned and cannot use --account or --client-root.")
        if args.action == "leave":
            if not config_path(root).is_file():
                raise Problem("Run leave at the root of the bound project")
            config_path(root).unlink()
            print("Folder setting removed. Any server credentials remain valid until revoked.")
            return 0
        binding = binding_for(args, root)
        with closing(Client(binding)) as client:
            from .device_client import guard_member_client

            if args.local and args.action == "mcp":
                from .host import LocalOwnerAuth

                client.http.auth = LocalOwnerAuth(binding)
            guard_member_client(client, root)
            return run(args, client, root)
    except (Problem, ValueError, OSError, EOFError) as exc:
        print(f"AngySync: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
