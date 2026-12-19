"""Measure synthetic HTTP work on loopback and the local public-text filter."""

import argparse
import csv
import math
import os
import secrets
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from angysync.flow_text import WITHHELD, shared_text  # noqa: E402


@contextmanager
def provider():
    with tempfile.TemporaryDirectory() as data:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("ANGYSYNC_") and key != "PYTHONPATH"
        }
        admin = secrets.token_urlsafe(32)
        env.update(ANGYSYNC_ADMIN_KEY=admin, ANGYSYNC_HOME=data, PYTHONUTF8="1")
        process = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-m",
                "angysync",
                "serve",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=30
            ) as http:
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError("Loopback provider exited during startup")
                    try:
                        if http.get("/health", timeout=1).is_success:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Loopback provider did not start")
                account = (
                    http.post(
                        "/v1/workspaces",
                        headers={"Authorization": "Bearer " + admin},
                        json={"name": "Bench", "display": "Writer"},
                    )
                    .raise_for_status()
                    .json()
                )
                http.headers["Authorization"] = "Bearer " + account["token"]
                yield http
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=20)


def measure(operation, leases, files, samples, fn):
    fn(-1)
    times = []
    for i in range(samples):
        start = time.perf_counter()
        fn(i)
        times.append(1000 * (time.perf_counter() - start))
    times.sort()
    return (
        operation,
        leases,
        files,
        samples,
        round(statistics.median(times), 3),
        round(times[math.ceil(0.95 * samples) - 1], 3),
    )


def network(http, quick):
    def post(path, **body):
        return http.post("/v1" + path, json=body).raise_for_status().json()

    def state():
        return http.get("/v1/state").raise_for_status()

    writer = post("/jobs", title="Writer")["id"]
    held = 0

    def acquire(job, paths):
        result = post(f"/jobs/{job}/claim", paths=paths)
        if not result["ok"] or len(result["acquired"]) != len(paths):
            raise RuntimeError("Reservation was incomplete")
        return [row["id"] for row in result["acquired"]]

    def cycle(i, count):
        leases = acquire(writer, [f"app/b{i}/{n}.py" for n in range(count)])
        if post(f"/jobs/{writer}/release", leases=leases)["released"] != count:
            raise RuntimeError("Release was incomplete")

    for target in (0, 500, 2000):
        while held < target:
            job = post("/jobs", title="Holder")["id"]
            count = min(100, target - held)
            acquire(job, [f"pkg{held}/d/f{i}.py" for i in range(count)])
            held += count
        for count in (1, 128):
            yield measure(
                "claim_release", held, count, 2 if quick else 60, lambda i, n=count: cycle(i, n)
            )
        if len(state().json()["leases"]) != held:
            raise RuntimeError("Background reservations changed")
    yield measure("state", held, 0, 2 if quick else 30, lambda _: state())
    yield measure("sync", held, 0, 2 if quick else 60, lambda _: post(f"/jobs/{writer}/sync"))
    if len(state().json()["leases"]) != held:
        raise RuntimeError("Background reservations expired")


def filters(quick):
    prompt = "Please review the upload flow and explain the retry logic in plain words. " * 12
    source = (
        "def handler(request, name):\n    value = request.get(name)\n    return value or None\n\n"
        * 2400
    )

    def check(text):
        if shared_text(text, len(text) + 1) == WITHHELD:
            raise RuntimeError("The public-text fixture was unexpectedly withheld")

    for name, data, runs in [("prompt", prompt, 300), ("source", source, 20)]:
        yield measure(name, 0, 0, 2 if quick else runs, lambda _, text=data: check(text))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--quick", action="store_true", help="Smoke test with two samples per case")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("Use at least one round")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["round", "operation", "leases", "files", "samples", "median_ms", "p95_ms"])
    for trial in range(1, args.rounds + 1):
        with provider() as http:
            for row in network(http, args.quick):
                writer.writerow([trial, *row])
        for row in filters(args.quick):
            writer.writerow([trial, *row])


if __name__ == "__main__":
    main()
