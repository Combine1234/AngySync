"""One persistent, invite-only workspace on the owner's computer."""

import json
import os
import re
import shutil
import socket
import subprocess
import threading
from contextlib import closing, contextmanager
from pathlib import Path

import httpx

from .client import Binding, Problem, home, private_write, server_url
from .paths import clean_text


def _folder():
    return home() / "host"


@contextmanager
def _exclusive(root: Path):
    """Release on process exit, including an unclean shutdown."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "host.lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"1")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Problem("A local host is already running. Use angysync --local map.") from exc
        yield


def _owner(store, root: Path, name: str, display: str) -> str:
    from .room import Workspace, add_member
    from .store import digest, new_id

    key = root / "owner.key"
    with store.db(write=True) as db:
        room = db.execute("SELECT id,name FROM rooms LIMIT 1").fetchone()
        if room:
            if (
                not key.is_file()
                or not db.execute(
                    "SELECT 1 FROM members WHERE room=? AND digest=? AND role='owner' AND revoked IS NULL",
                    (room["id"], digest(key.read_text(encoding="ascii").strip())),
                ).fetchone()
            ):
                raise Problem("Restore the matching owner.key and host data from your backup.")
            return room["name"]
        if key.exists():
            raise Problem("An owner key already exists. Restore the matching host database.")
        setup = Workspace(name=name, display=display)
        room_id = new_id()
        db.execute(
            "INSERT INTO rooms(id,name,created) VALUES(?,?,?)", (room_id, setup.name, store.clock())
        )
        owner = add_member(db, room_id, setup.display, "owner")
        private_write(key, owner["token"])
        return setup.name


def _session():
    try:
        info = json.loads((_folder() / "running.json").read_text(encoding="utf-8"))
        port = int(info["port"])
        instance = info["instance"]
        if not 1 <= port <= 65535 or not re.fullmatch("[a-f0-9]{24}", instance):
            raise ValueError
        url = f"http://127.0.0.1:{port}"
        # A stale port must not receive the owner token.
        with httpx.Client(timeout=3, trust_env=False) as http:
            check = http.get(url + "/health")
            if check.status_code != 200 or check.json().get("instance") != instance:
                raise ValueError
        return url, instance
    except (OSError, TypeError, KeyError, ValueError, httpx.HTTPError) as exc:
        raise Problem("No matching local host. Start it with angysync host.") from exc


def local_binding(root: Path) -> Binding:
    url, _ = _session()
    return Binding(root, url, (_folder() / "owner.key").read_text(encoding="ascii").strip())


def _read_tunnel(store, process, origin):
    """Only expose the generated HTTPS origin. Never echo provider logs or credentials."""
    try:
        for line in process.stdout:
            if not origin:
                link = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com(?=[\s]|$)", line)
                if link:
                    origin = server_url(link[0])
            if origin and store.public_url is None and "Registered tunnel connection" in line:
                store.public_url = origin
                print("Shared workspace:", store.public_url, flush=True)
                print("Create a private invite with angysync --local invite --link", flush=True)
    finally:
        store.public_url = None
        print("Public sharing stopped. Local data is preserved.", flush=True)


@contextmanager
def _share(store, url, args):
    if not args.share and not args.tunnel:
        yield
        return
    binary = shutil.which("cloudflared")
    if not binary:
        raise Problem("Install cloudflared for sharing, or run angysync host for local access.")
    command = [binary, "tunnel", "--no-autoupdate"]
    origin = None
    if args.tunnel:
        origin = server_url(args.tunnel)
        token_file = Path(os.getenv("ANGYSYNC_TUNNEL_TOKEN_FILE") or _folder() / "tunnel.token")
        if not origin.startswith("https://") or not token_file.is_file():
            raise Problem(
                "A named tunnel requires an HTTPS origin and a private host/tunnel.token file."
            )
        command.extend(["run", "--token-file", str(token_file)])
    else:
        command.extend(["--url", url])
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("TUNNEL_", "ANGYSYNC_", "CLOUDFLARE_"))
    }
    with subprocess.Popen(
        command,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as process:
        worker = threading.Thread(target=_read_tunnel, args=(store, process, origin), daemon=True)
        worker.start()
        try:
            yield
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    process.kill()
            worker.join(timeout=3)


def run_host(args):
    root = _folder()
    if args.stop:
        _, instance = _session()
        private_write(root / "stop", instance)
        print("Requested local host shutdown. Stored work will be kept.")
        return

    import uvicorn

    from .server import create_app
    from .store import issue, new_id

    if not 1 <= args.port <= 65535 or not 0 <= args.quota_gib <= 1000000:
        raise Problem("Choose port 1 to 65535 and a non-negative quota in GiB.")
    with _exclusive(root), closing(socket.socket()) as listener:
        listener.bind(("127.0.0.1", args.port))
        url = f"http://127.0.0.1:{args.port}"
        instance = new_id()
        app = create_app(root / "data", issue("internal"), quota=args.quota_gib * 1024**3)
        app.state.instance = instance
        store = app.state.store
        name = _owner(store, root, clean_text(args.name), clean_text(args.display))
        server = uvicorn.Server(
            uvicorn.Config(
                app, host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False
            )
        )
        ended = threading.Event()
        runtime = root / "running.json"
        stop = root / "stop"

        def control():
            while not ended.wait(0.4):
                if stop.is_file() and stop.read_text(encoding="utf-8") == instance:
                    server.should_exit = True
                    return

        with _share(store, url, args):
            private_write(runtime, json.dumps({"instance": instance, "port": args.port}))
            worker = threading.Thread(target=control, daemon=True)
            worker.start()
            print(f"AngySync · {name} · {url} · {args.quota_gib} GiB", flush=True)
            print("Owner dashboard: angysync --local open", flush=True)
            print("Live terminal: angysync --local map --watch", flush=True)
            print("Stop: Ctrl+C or angysync host --stop", flush=True)
            try:
                server.run(sockets=[listener])
            finally:
                ended.set()
                worker.join(timeout=2)
                runtime.unlink(missing_ok=True)
                stop.unlink(missing_ok=True)
