"""Provider setup. The administrator secret never doubles as a workspace identity."""

import os
import tempfile
from pathlib import Path

from .client import Problem, home


def data_dir(value: Path | None = None) -> Path:
    return (value or home() / "server").expanduser().resolve()


def admin_key(root: Path, create: bool = False) -> str:
    supplied = os.environ.get("ANGYSYNC_ADMIN_KEY")
    if supplied is not None:
        supplied = supplied.strip()
        if len(supplied) < 24 or not supplied.isascii():
            raise Problem("ANGYSYNC_ADMIN_KEY must be at least 24 ASCII characters")
        return supplied
    file = root / "operator.key"
    if create:
        import secrets

        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(secrets.token_urlsafe(32))
    if not file.is_file():
        raise Problem("Start the server first or provide ANGYSYNC_ADMIN_KEY.")
    return file.read_text(encoding="ascii").strip()


def run_server(args):
    import uvicorn

    from .server import create_app
    from .store import issue, new_id

    if not 1 <= args.port <= 65535:
        raise Problem("Choose a port from 1 to 65535")
    if args.action == "demo":
        from .room import add_member

        with tempfile.TemporaryDirectory(prefix="angysync-demo-") as tmp:
            app = create_app(Path(tmp), issue("temporary"), quota=512 * 1024**2)
            store = app.state.store
            users = []
            store.demo_agents = args.agents
            print("Temporary demo · localhost only · 512 MiB · deleted on exit")
            with store.db(write=True) as db:
                room = new_id()
                db.execute(
                    "INSERT INTO rooms(id,name,created) VALUES(?,?,?)",
                    (room, "Studio Orbit", store.clock()),
                )
                for name, role in (("Mai", "owner"), ("Beam", "member")):
                    user = add_member(db, room, name, role)
                    users.append(user)
                    if app.state.dashboard:
                        print(
                            f"Open a separate tab for {name}: http://127.0.0.1:{args.port}/#token={user['token']}",
                            flush=True,
                        )
                    else:
                        print(f"{name} · angysync connect --server http://127.0.0.1:{args.port}")
                        print("Private demo token:", user["token"], flush=True)
            server = uvicorn.Server(
                uvicorn.Config(
                    app, host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False
                )
            )
            if args.agents:
                from .demo import with_agents

                with_agents(server, users, Path(tmp), dashboard=app.state.dashboard)
            else:
                server.run()
        return
    if not 0 <= args.quota_gib <= 1000000:
        raise Problem("Choose a non-negative workspace quota in GiB")
    root = data_dir(args.data)
    key = admin_key(root, create=True)
    app = create_app(root, key, quota=args.quota_gib * 1024**3)
    print(f"AngySync · {root} · {args.quota_gib} GiB per workspace", flush=True)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("Non-loopback bind. Keep this port private behind a TLS reverse proxy.", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, access_log=False, proxy_headers=False)
