"""Run from the checkout with uv run --with tiktoken==0.14.0 python scripts/benchmark_coordination.py.

Uses temporary synthetic rooms only. Counts text blocks separately from structured JSON.
"""

import asyncio
import csv
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

# ruff: noqa: E402
import tiktoken
from conftest import ADMIN, auth, invite, join, start, workspace
from fastapi.testclient import TestClient

from angysync.bridge import make_bridge
from angysync.client import Binding, Client
from angysync.server import create_app

enc = tiktoken.get_encoding("o200k_base")


def size(value):
    return len(enc.encode_ordinary(json.dumps(value, ensure_ascii=False, separators=(",", ":"))))


async def measure_delivery(api, bridge, target, peer, sender, schema):
    """Measure synthetic ask to MCP delivery, excluding any model thinking or reply."""
    store = api.app.state.store
    times, counts, structured = [], [], []
    after = (
        api.get("/v1/exchanges", headers=auth(peer["token"]), params={"job": target, "limit": 1})
        .raise_for_status()
        .json()["exchanges"][0]["id"]
    )
    for _ in range(30):
        waiting = asyncio.create_task(
            bridge.call_tool("agent_inbox", {"job": target, "wait": 5, "after": after})
        )
        async with asyncio.timeout(4):
            while True:
                with store._wait_lock:
                    if store._waiters.get(target):
                        break
                await asyncio.sleep(0.002)
        begin = time.perf_counter()
        response = await asyncio.to_thread(
            api.post,
            f"/v1/jobs/{sender}/ask",
            headers=auth(peer["token"]),
            json={"to": target, "text": "Is the release ready for review?"},
        )
        after = response.raise_for_status().json()["id"]
        blocks, data = await waiting
        times.append(1000 * (time.perf_counter() - begin))
        if [q["id"] for q in data["questions"]] != [after]:
            raise RuntimeError("Question delivery skipped or repeated an ID")
        counts.append(len(enc.encode_ordinary(blocks[0].text)))
        structured.append(size(data))
        await bridge.call_tool("answer_agent", {"job": target, "question": after, "text": "Ready"})
    return (
        statistics.median(counts),
        statistics.median(structured),
        statistics.median(times),
        sorted(times)[28],
        schema,
    )


async def run(root, api):
    owner = workspace(api)
    code = (
        api.post("/v1/agent-links", headers=auth(owner["token"])).raise_for_status().json()["code"]
    )
    agent = (
        api.post("/v1/agent-pair", json={"code": code, "agent": "Codex"}).raise_for_status().json()
    )
    client = Client(Binding(root, "http://127.0.0.1", agent["token"]), api)
    bridge = make_bridge(client, paired_job=agent["id"])
    tools = await bridge.list_tools()
    schema = size([t.model_dump(exclude_none=True, by_alias=True) for t in tools])
    rows = {}
    for i in range(11):
        if i:
            peer = join(api, invite(api, owner), f"Peer {i}")
            job = start(api, peer, f"Review module {i} and verify the release candidate")
            api.post(
                f"/v1/jobs/{job}/ask",
                headers=auth(peer["token"]),
                json={
                    "to": agent["id"],
                    "text": f"Is module {i} ready for integration testing? Please confirm the expected release date.",
                },
            ).raise_for_status()
        if i not in [0, 1, 5, 10]:
            continue
        calls = [
            ("workspace_status", {}),
            ("agent_inbox", {"job": agent["id"]}),
            ("work_history", {}),
            ("exchange_history", {}),
            ("workspace_status", {"overview": True}),
            ("check_updates", {}),
            ("check_updates", {"cursor": None}),
        ]
        status = next(tool for tool in tools if tool.name == "workspace_status")
        if "brief_only" in status.inputSchema["properties"]:
            calls.append(("workspace_status", {"brief_only": True}))
        for name, args in calls:
            label = name
            if "cursor" in args:
                label = "unchanged"
                args["cursor"] = (await bridge.call_tool(name, {}))[1]["cursor"]
            if args.get("overview"):
                label = "overview"
            if args.get("brief_only"):
                label = "brief_only"
            await bridge.call_tool(name, args)
            times, counts, structured = [], [], []
            for _ in range(30):
                begin = time.perf_counter()
                blocks, data = await bridge.call_tool(name, args)
                times.append(1000 * (time.perf_counter() - begin))
                counts.append(sum(len(enc.encode_ordinary(b.text)) for b in blocks))
                structured.append(size(data))
                if label == "unchanged" and data["changed"]:
                    raise RuntimeError("Idle poll unexpectedly changed")
                if json.loads(blocks[0].text) != data:
                    raise RuntimeError("MCP text and structured output diverged")
            rows[i, label] = (
                statistics.median(counts),
                statistics.median(structured),
                statistics.median(times),
                sorted(times)[28],
                schema,
            )
    rows[10, "question_delivery"] = await measure_delivery(
        api, bridge, agent["id"], peer, job, schema
    )
    return rows


def main():
    runs = []
    for _ in range(3):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with TestClient(create_app(root / "data", ADMIN)) as api:
                runs.append(asyncio.run(run(root, api)))
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        ["peers", "tool", "text_tokens", "compact_tokens", "median_ms", "p95_ms", "schema_tokens"]
    )
    for key in runs[0]:
        columns = zip(*(r[key] for r in runs), strict=True)
        values = [round(statistics.median(c), 2) for c in columns]
        writer.writerow([*key, *values])
        if key[1] == "unchanged" and values[0] >= 100:
            raise RuntimeError("Unchanged poll exceeded the 100-token budget")
        if key[1] == "overview" and values[0] >= 1000:
            raise RuntimeError("Roster exceeded the 1000-token budget")


if __name__ == "__main__":
    main()
