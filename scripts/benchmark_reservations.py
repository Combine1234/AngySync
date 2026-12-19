"""Measure cooperative claims or compact reads against disposable, in-process rooms."""

import argparse
import asyncio
import csv
import json
import statistics
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

# ruff: noqa: E402
from conftest import ADMIN, auth, claim, invite, join, start, workspace
from fastapi.testclient import TestClient
from test_pairing import link, redeem

from angysync.bridge import make_bridge
from angysync.client import Binding, Client
from angysync.server import create_app
from angysync.store import LEASE_SECONDS


def milliseconds(seconds):
    return round(1000 * seconds, 3)


def claims(api, count, shared):
    """All writers reach the gate before any request. Keep the winners until everyone returns."""
    owner = workspace(api)
    members = [owner] + [join(api, invite(api, owner), f"Writer {i}") for i in range(1, count)]
    jobs = [redeem(api, link(api, m)).raise_for_status().json() for m in members]
    paths = ["src/shared.py" if shared else f"src/{i}.py" for i in range(count)]
    gate = threading.Barrier(count, timeout=20)
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now

    def attempt(i):
        return claim(api, jobs[i], jobs[i]["id"], [paths[i]])

    def contend(i):
        gate.wait()
        begin = time.perf_counter()
        result = attempt(i)
        return begin, time.perf_counter(), result

    def send(i, op, **data):
        job = jobs[i]
        return (
            api.post(f"/v1/jobs/{job['id']}/{op}", headers=auth(job["token"]), json=data)
            .raise_for_status()
            .json()
        )

    with ThreadPoolExecutor(max_workers=count) as pool:
        results = list(pool.map(contend, range(count)))
    winners = [i for i, (_, _, result) in enumerate(results) if result["ok"]]
    waiting = [i for i in range(count) if i not in winners]
    if len(winners) != (1 if shared else count):
        raise RuntimeError("Unexpected number of initial reservations")
    first = winners[0]
    renewed_blocks = retries = 0
    if shared:
        lease = results[first][2]["acquired"][0]["id"]
        now += LEASE_SECONDS * 0.75
        if send(first, "heartbeat", leases=[lease])["renewed"] != [lease]:
            raise RuntimeError("The original reservation could not be renewed")
        # Move past the initial expiry but stay inside the renewed lease.
        now += LEASE_SECONDS * 0.5
        for i in waiting:
            result = attempt(i)
            if (
                result["ok"]
                or result["acquired"]
                or result["blocked"][0]["job"] != jobs[first]["id"]
            ):
                raise RuntimeError("A renewed claim stopped protecting its path")
            renewed_blocks += 1
    for i in winners:
        send(i, "finish")
    # Deliberately serialize retries. They are correctness checks, outside the timed phase.
    for i in waiting:
        if not attempt(i)["ok"]:
            raise RuntimeError("A released path could not be claimed again")
        retries += 1
        send(i, "finish")
    end = api.get("/v1/state", headers=auth(owner["token"])).raise_for_status().json()
    if end["leases"] or end["jobs"]:
        raise RuntimeError("The synthetic room retained work")
    times = [stop - begin for begin, stop, _ in results]
    phase = max(stop for _, stop, _ in results) - min(begin for begin, _, _ in results)
    return {
        "jobs": count,
        "paths": "shared" if shared else "disjoint",
        "initial_acquired": len(winners),
        "initial_blocked": len(waiting),
        "blocked_after_renewal": renewed_blocks,
        "successful_retries": retries,
        "median_claim_ms": milliseconds(statistics.median(times)),
        "max_claim_ms": milliseconds(max(times)),
        "initial_phase_ms": milliseconds(phase),
    }


def size(data):
    return len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


async def reads(api, root):
    """Count decoded JSON bytes before compression, separate from the MCP result."""
    owner = workspace(api)
    peer = join(api, invite(api, owner), "Holder")
    job = start(api, peer)
    agent = redeem(api, link(api, owner)).raise_for_status().json()
    store = api.app.state.store
    now = store.clock()
    store.clock = lambda: now

    class Meter(Client):
        sizes = None

        def request(self, method, path, **kwargs):
            data = super().request(method, path, **kwargs)
            if self.sizes is not None:
                # The bridge can add paired_job to this very dict before returning it.
                self.sizes.append(size(data))
            return data

    client = Meter(Binding(root, "http://127.0.0.1", agent["token"]), api)
    bridge = make_bridge(client, paired_job=agent["id"])
    rows = []
    held = 0
    for total in (0, 500, 2000):
        while held < total:
            names = [f"src/sample{i}.py" for i in range(held, min(held + 100, total))]
            if not claim(api, peer, job, names)["ok"]:
                raise RuntimeError("Incomplete lease fixture")
            held += len(names)
        cursor = (await bridge.call_tool("check_updates", {}))[1]["cursor"]
        for name, args in (
            ("workspace_status", {"overview": True}),
            ("check_updates", {"cursor": cursor}),
        ):
            # Meter one warm-up outside the clock to avoid timing extra JSON encoding.
            client.sizes = []
            _, warmup = await bridge.call_tool(name, args)
            sizes, client.sizes = client.sizes, None
            if not sizes or (name == "workspace_status" and warmup["paired_job"] != agent["id"]):
                raise RuntimeError("Missing provider read or wrong task")
            timings = []
            for _ in range(12):
                begin = time.perf_counter()
                _, data = await bridge.call_tool(name, args)
                timings.append(time.perf_counter() - begin)
                if (name == "workspace_status" and data["leases"] != total) or data.get("changed"):
                    raise RuntimeError("Stale overview or unstable cursor")
            rows.append(
                {
                    "leases": total,
                    "read": "overview" if name == "workspace_status" else "unchanged",
                    "requests": len(sizes),
                    "provider_json_bytes": sum(sizes),
                    "mcp_json_bytes": size(warmup),
                    "median_ms": milliseconds(statistics.median(timings)),
                }
            )
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--jobs", type=int, nargs="+", choices=range(2, 6), default=range(2, 6))
    parser.add_argument(
        "--reads", action="store_true", help="Profile status at 0, 500 and 2000 leases"
    )
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("Use at least one round")
    writer = None
    for trial in range(1, args.rounds + 1):
        cases = (
            [None] if args.reads else [(n, shared) for n in args.jobs for shared in (False, True)]
        )
        if trial % 2 == 0:
            cases.reverse()
        for case in cases:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                with TestClient(create_app(root / "data", ADMIN)) as api:
                    rows = asyncio.run(reads(api, root)) if case is None else [claims(api, *case)]
            for row in rows:
                if writer is None:
                    writer = csv.DictWriter(
                        sys.stdout, fieldnames=["round", *row], lineterminator="\n"
                    )
                    writer.writeheader()
                writer.writerow({"round": trial, **row})


if __name__ == "__main__":
    main()
