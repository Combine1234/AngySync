"""A conversation in a terminal. Never evaluate a message as a command."""

import sys
import threading
from contextlib import nullcontext
from datetime import datetime

from .client import Client, Problem, safe_id
from .paths import clean_text

HELP = "/who   /jobs   /dm MEMBER_ID text   /inbox   /files   /help   /quit"


def state_lines(state: dict) -> list[str]:
    names = {m["id"]: m["display"] for m in state["members"]}
    lines = [
        f"{state['room']['name']}  ·  {len(names)} members  ·  {len(state['leases'])} reserved"
    ]
    for member in state["members"]:
        me = " (you)" if member["id"] == state["me"] else ""
        lines.append(f"  {member['id']}  {member['display']}{me}  ·  {member['role']}")
    for job in state["jobs"]:
        labels = " · ".join(
            job[key] for key in ("source", "device", "model", "mode") if job.get(key)
        )
        lines.append(
            f"  #{job['seq']}  {names[job['member']]} / {job['agent']}  ·  {job['title']}  [{job['id']}]"
        )
        if labels:
            lines.append(f"    {labels}")
        for lease in state["leases"]:
            if lease["job"] == job["id"]:
                lines.append(f"    {lease['path']}  [{lease['id']}]")
    return lines


def notices(data: dict):
    waiting = {(c["job"], c["other_job"]) for c in data["conflicts"] if not c["holding"]}
    for conflict in data["conflicts"]:
        other = conflict["other"]
        paths = ", ".join(conflict["paths"])
        if conflict["holding"]:
            yield f"! You hold {paths} · {other} is waiting"
            if (conflict["job"], conflict["other_job"]) in waiting:
                yield f"! Mutual wait · Agree with {other} which file to release first."
        else:
            yield f"! Waiting for {other} to release {paths}"
    for item in data["offers"]:
        yield f"→ Handoff from {item['sender']} · {item['path']} · {item['id']}"
    for item in data["available"]:
        yield f"→ Prior lease ended · {item['path']} · Verify your copy and claim again."


def show(text: str):
    print(clean_text(text), flush=True)


def chat(client: Client):
    state = client.get("/state")
    names = {m["id"]: m["display"] for m in state["members"]}
    show(f"AngySync  /  {state['room']['name']}  ·  signed in as {names[state['me']]}")
    show(HELP)
    done = threading.Event()
    cursor = None
    previous: dict[str, None] = {}
    failed = False

    def poll():
        nonlocal cursor, previous, failed
        try:
            page = client.get("/messages", after=cursor)
            for msg in page["messages"]:
                timestamp = datetime.fromtimestamp(msg["created"]).strftime("%H:%M")
                tag = ""
                if msg["to"]:
                    tag = " [private → " + names.get(msg["to"], msg["to"]) + "]"
                show(f"{timestamp}  {msg['display']}{tag} > {msg['text']}")
                cursor = msg["id"]
            cursor = page["cursor"]
            active = dict.fromkeys(notices(client.get("/inbox")))
            for note in active:
                if note not in previous:
                    show(note)
            previous = active
            failed = False
        except (Problem, ValueError) as exc:
            if not failed:
                print(f"Connection paused: {exc}. Retrying…", file=sys.stderr)
                failed = True

    def loop():
        while not done.wait(2):
            poll()

    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if interactive:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.patch_stdout import patch_stdout

        session = PromptSession()
    with patch_stdout() if interactive else nullcontext():
        poll()
        worker = threading.Thread(target=loop, daemon=True)
        worker.start()
        try:
            while True:
                try:
                    line = (session.prompt("you > ") if interactive else input()).strip()
                    if not line:
                        continue
                    if line in ("/quit", "/exit"):
                        return
                    if line in ("/who", "/jobs"):
                        state = client.get("/state")
                        names.update({m["id"]: m["display"] for m in state["members"]})
                        for item in state_lines(state):
                            show(item)
                    elif line == "/inbox":
                        for item in list(notices(client.get("/inbox"))) or [
                            "No pending conflicts."
                        ]:
                            show(item)
                    elif line == "/files":
                        files = client.get("/files")["files"]
                        for f in files:
                            show(f"{f['path']} · v{f['version']} · {f['size']} bytes · {f['id']}")
                        if not files:
                            show("No files shared yet.")
                    elif line.startswith("/dm "):
                        _, target, text = line.split(" ", 2)
                        client.post("/messages", text=text, to=safe_id(target))
                    elif line.startswith("/"):
                        show(HELP)
                    else:
                        client.post("/messages", text=line)
                except (EOFError, KeyboardInterrupt):
                    return
                except (Problem, ValueError) as exc:
                    print(f"Message not sent: {exc}", file=sys.stderr)
        finally:
            done.set()
            worker.join(timeout=2)
