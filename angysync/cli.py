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
    Problem,
    config_path,
    read_binding,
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
    cmds = p.add_subparsers(dest="action", required=True, metavar="COMMAND")

    def command(name, help_text):
        return cmds.add_parser(name, help=help_text, description=help_text)

    demo = command("demo", "Start a temporary local room with two browser logins")
    demo.add_argument("--port", type=int, default=8844)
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
        ("invite", "Issue a single-use invitation (owner)"),
        ("token", "Print your private member token for the dashboard"),
        ("leave", "Forget the local binding only. This does not revoke the token."),
        ("chat", "Open the live room in this terminal"),
        ("inbox", "Read your private conflicts and handoff offers"),
        ("uploads", "List your incomplete uploads"),
        ("mcp", "Run the MCP server over stdio"),
    ]:
        command(name, desc)
    command("revoke", "Revoke a member (owner)").add_argument("member")
    say = command("say", "Send one message")
    say.add_argument("text")
    say.add_argument("--to", help="Recipient member ID, otherwise the whole room")
    msg = command("messages", "Print recent messages as JSON")
    msg.add_argument("--after", type=int)
    job = command("start", "Register a shareable plan before claiming paths")
    job.add_argument("title")
    job.add_argument("--agent", default="human")
    job.add_argument("--id-only", action="store_true")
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
    command("files", "List latest files or one path's version history").add_argument(
        "path", nargs="?"
    )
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
    print(json.dumps(value, indent=2, ensure_ascii=False))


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
    if args.action == "init":
        if (
            server == DEFAULT_URL
            or (args.data is not None
            and server.startswith("http://127.0.0.1:"))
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
            code = (
                os.environ.get("ANGYSYNC_INVITE") or getpass.getpass("Single-use invite: ").strip()
            )
            result = client.post("/join", invite=code, display=args.display)
        else:
            state = client.get("/state")
            result = {"name": state["room"]["name"], "token": secret}
    save_binding(Binding(root, server, result["token"]))
    print(f"Connected to {result['name']} at {server}")
    print("Run angysync chat to talk, or angysync token to sign into the browser.")
    print(
        "Only summaries, messages and paths you provide are shared. File transfer requires 'put'."
    )


def watch(client: Client, job: str):
    from .chat import notices

    last = set()
    next_renewal = 0
    print("Watching this job. Ctrl+C stops renewal. Use finish to release immediately.", flush=True)
    while True:
        if time.monotonic() >= next_renewal:
            leases = [item["id"] for item in client.get("/state")["leases"] if item["job"] == job]
            for i in range(0, max(1, len(leases)), 128):
                client.post(f"/jobs/{job}/heartbeat", leases=leases[i : i + 128])
            next_renewal = time.monotonic() + 30
        active = set(notices(client.get("/inbox", job=job)))
        for note in active - last:
            print(note, flush=True)
        last = active
        time.sleep(2)


def run(args, client: Client, root: Path):
    from .chat import chat, state_lines

    action = args.action
    if action == "status":
        print(
            "Git working tree" if (client.binding.root / ".git").exists() else "Folder",
            client.binding.root,
        )
        print(client.binding.server)
        print("\n".join(state_lines(client.get("/state"))))
    elif action == "invite":
        print(client.post("/invites")["invite"])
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
        row = client.post("/jobs", title=args.title, agent=args.agent)
        if args.id_only:
            print(row["id"])
        else:
            output(row)
    elif action == "claim":
        paths = [local_path(client.binding.root, name, root) for name in args.paths]
        result = client.post(
            f"/jobs/{safe_id(args.job)}/claim", paths=paths, atomic=not args.partial
        )
        output(result)
        if not result["ok"]:
            return 3
    elif action == "release":
        output(client.post(f"/jobs/{safe_id(args.job)}/release", leases=args.leases))
    elif action == "finish":
        output(client.post(f"/jobs/{safe_id(args.job)}/finish"))
    elif action == "watch":
        watch(client, safe_id(args.job))
    elif action == "offer":
        output(client.post("/handoffs", lease=args.lease, to=args.member))
    elif action == "accept":
        output(client.post(f"/handoffs/{safe_id(args.offer)}/accept", checked=args.checked))
    elif action == "files":
        output(client.get("/files", path=args.path))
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
        with closing(Client(read_binding(root))) as client:
            result = handle(client, args.kind, event)
    except (KeyError, ValueError, Problem, OSError, TypeError, RuntimeError):
        if isinstance(event, dict) and event.get("hook_event_name") == "PreToolUse":
            result = decision(
                "Unable to check this operation. Confirm folder binding and provider availability."
            )
        else:
            print("AngySync could not register or close this turn.", file=sys.stderr)
            return 2
    print(json.dumps(result))
    return 0


def main(argv=None):
    args = parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure") and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.action in ("serve", "demo"):
            from .launcher import run_server

            run_server(args)
            return 0
        if args.action == "hook":
            return hook_command(args)
        root = (args.root or Path.cwd()).resolve(strict=True)
        if args.action in ("init", "join", "connect"):
            bind(args, root)
            return 0
        binding = read_binding(root)
        if args.action == "leave":
            if root != binding.root:
                raise Problem("Run leave at the root of the bound project")
            config_path(root).unlink()
            print("Local login removed. The token is still valid until revoked by the owner.")
            return 0
        with closing(Client(binding)) as client:
            return run(args, client, root)
    except (Problem, ValueError, OSError, EOFError) as exc:
        print(f"AngySync: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
