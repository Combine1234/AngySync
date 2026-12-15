"""Opt-in, local-only example. The two scripts use real job and MCP operations."""

import asyncio
import threading
from contextlib import ExitStack, closing
from pathlib import Path

from .bridge import Keeper, keep_alive, make_bridge
from .client import Binding, Client, Problem


async def exchange(server_url: str, users: list[dict], root: Path, stack: ExitStack):
    peers = []
    for user, label, device, mode, title, path in [
        (users[0], "Atlas", "Studio PC", "Build", "Build upload API", "api/uploads.py"),
        (users[1], "Nova", "Laptop", "Review", "Review upload UI", "web/uploads.ts"),
    ]:
        folder = root / label
        folder.mkdir()
        client = stack.enter_context(closing(Client(Binding(folder, server_url, user["token"]))))
        job = client.post(
            "/jobs", title=title, source="api", agent=label, device=device, mode=mode
        )["id"]
        keeper = Keeper(client)
        bridge = make_bridge(client, keeper)
        await bridge.call_tool("claim_files", {"job": job, "paths": [str(folder / path)]})
        keeper.sync_plan(job)
        peers.append((bridge, keeper, job))
    (atlas, first, a), (nova, second, b) = peers
    first.sync_plan(a)
    stack.enter_context(keep_alive(first))
    stack.enter_context(keep_alive(second))
    question = "Where should I resume an upload?"
    sent = await nova.call_tool("ask_agent", {"job": b, "to": a, "text": question})
    # Reply only to this scripted request, never to text from another workspace member.
    question_id = sent[1]["id"]
    inbox = await atlas.call_tool("agent_inbox", {"job": a})
    if any(q["id"] == question_id for q in inbox[1]["questions"]):
        await atlas.call_tool(
            "answer_agent",
            {
                "job": a,
                "question": question_id,
                "text": "Use the saved byte offset for the next chunk.",
            },
        )
        await nova.call_tool("agent_inbox", {"job": b})


def with_agents(server, users: list[dict], root: Path):
    """Wait for our own loopback listener before sending temporary member tokens."""
    done = threading.Event()

    def run():
        while not server.started:
            if done.wait(0.1):
                return
        url = f"http://127.0.0.1:{server.config.port}"
        with ExitStack() as stack:
            try:
                asyncio.run(exchange(url, users, root, stack))
            except (Problem, OSError, ValueError, RuntimeError):
                print(
                    "The sample jobs could not start. You can still start tasks in both tabs.",
                    flush=True,
                )
                return
            print("Two scripted MCP clients have exchanged plans and a question.", flush=True)
            done.wait()

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    try:
        server.run()
    finally:
        done.set()
        worker.join(timeout=5)
