"""Loopback integrity test against an isolated service. No real user data or aliases."""

import argparse
import hashlib
import secrets
import shutil
import socket
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

import uvicorn

from angysync.client import Binding, Client
from angysync.server import create_app
from angysync.transfer import put


def run(size: int):
    with tempfile.TemporaryDirectory(prefix="angysync-transfer-") as directory:
        root = Path(directory)
        if shutil.disk_usage(root).free < 2 * size + 1024**3:
            raise SystemExit("Insufficient disk space for the isolated test")
        admin = secrets.token_urlsafe(32)
        app = create_app(root / "provider", admin, quota=size + 1)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{sock.getsockname()[1]}"
            service = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
            thread = threading.Thread(target=service.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 10
                while not service.started:
                    if time.monotonic() > deadline:
                        raise RuntimeError("Provider did not start")
                    time.sleep(0.02)

                def connected(token):
                    return closing(Client(Binding(root, url, token)))

                with connected(admin) as operator:
                    a = operator.post("/workspaces", name="Transfer trial", display="Owner")
                with connected(a["token"]) as alice:
                    invite = alice.post("/invites")["invite"]
                    with connected("") as new:
                        bob = new.post("/join", invite=invite, display="Reader")
                    source = root / "fixture.bin"
                    with source.open("wb") as f:
                        f.write(secrets.token_bytes(min(128, size)))
                        f.seek(size - 1)
                        f.write(b"x")

                    def interrupt(done, total):
                        if done < total:
                            raise InterruptedError

                    started = time.monotonic()
                    try:
                        put(alice, source, "assets/scene.bin", 0, progress=interrupt)
                    except InterruptedError:
                        pass
                    else:
                        raise AssertionError("Use a fixture larger than one chunk")
                    offset = alice.get("/uploads")["uploads"][0]["offset"]
                    assert offset == 8 * 1024**2
                    print(f"Interrupted at {offset:,}. Resuming.", flush=True)
                    info = put(alice, source, "assets/scene.bin", 0)
                    assert info["size"] == size
                    print(f"Published {size:,} bytes. Verifying as a different member.", flush=True)
                    with connected(bob["token"]) as reader:
                        sha = hashlib.sha256()
                        count = 0
                        with reader.http.stream(
                            "GET", "/v1/files/" + info["id"], headers=reader.headers
                        ) as data:
                            data.raise_for_status()
                            for chunk in data.iter_bytes(1024 * 1024):
                                sha.update(chunk)
                                count += len(chunk)
                        assert count == size and sha.hexdigest() == info["sha256"]
                        assert not alice.get("/uploads")["uploads"]
                        print(
                            f"Verified {count:,} bytes and SHA-256 in {time.monotonic() - started:.1f}s"
                        )
            finally:
                service.should_exit = True
                thread.join(timeout=10)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--mib", type=int, default=129)
    args = p.parse_args()
    if args.mib < 9:
        p.error("Provide at least 9 MiB")
    run(args.mib * 1024**2)
