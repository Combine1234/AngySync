"""A read-only agent map for terminals, including narrow and non-interactive ones."""

import os
import shutil
import sys
import time

from prompt_toolkit import print_formatted_text
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.output.defaults import create_output
from prompt_toolkit.utils import get_cwidth

from .client import Client, Problem
from .paths import clean_text


def _short(text, width):
    if get_cwidth(text) <= width:
        return text
    left = width - 1
    result = []
    for char in text:
        left -= get_cwidth(char)
        if left < 0:
            break
        result.append(char)
    return "".join(result) + "…"


def _signal(job, now):
    signals = job.get("signal", {})
    if job.get("paired_until") and job["paired_until"] <= now:
        return "access expired"
    labels = []
    for key, label in (("mcp", "MCP"), ("watch", "watcher"), ("legacy", "device")):
        status = signals.get(key, "unknown")
        if status != "unknown":
            labels.append(f"{label} {status}")
    if signals.get("working"):
        labels.append("activity reported")
    if not signals and job.get("bridge"):
        labels.append("device signal")
    if not labels and job.get("paired_until"):
        labels.append("paired, waiting for client")
    return " · ".join(labels)


def render(state, exchanges, files, width=100):
    rows = []
    heading = "bold #91b3ff"
    muted = "#acb0bd"
    light = "#f3f3f4"

    def line(text="", style=""):
        if text:
            clean_text(text)  # Do not render terminal control sequences from a peer.
        rows.append((style, _short(text, width)))

    members, jobs = state["members"], state["jobs"]
    line(f"<AngySync />  {state['room']['name']} / Agent map", heading)
    line(f"{len(members)} members · {len(jobs)} tasks · {len(state['leases'])} reserved", muted)
    if state.get("public_url"):
        line(state["public_url"], "underline #91b3ff")
    line("─" * min(78, width), muted)
    for user in members:
        mine = " · you" if user["id"] == state["me"] else ""
        tasks = [j for j in jobs if j["member"] == user["id"]]
        line(f"{user['display']}  {user['role']}{mine}", "bold")
        if not tasks:
            line("  └─ no active tasks", muted)
        for i, job in enumerate(tasks):
            last = i + 1 == len(tasks)
            branch = "  └─ " if last else "  ├─ "
            indent = "     " if last else "  │  "
            device = job.get("device") or "Device not shared"
            labels = " · ".join(str(job[k]) for k in ("source", "model", "mode") if job.get(k))
            status = _signal(job, state.get("now", 0))
            line(
                f"{branch}{device} → {job['agent']}",
                "bold #79dcba" if job.get("signal", {}).get("ready") else light,
            )
            if status:
                line(indent + status, muted)
            if labels:
                line(indent + labels, muted)
            line(f"{indent}↳ #{job['seq']}  {job['title']}", light)
            for lease in state["leases"]:
                if lease["job"] == job["id"]:
                    line(indent + "  " + lease["path"], muted)
    if state.get("quiet_jobs"):
        line("Disconnected · check the original client before resuming", muted)
        for j in state["quiet_jobs"]:
            user = next((m["display"] for m in members if m["id"] == j["member"]), "?")
            line(f"  #{j['seq']} {user} / {j['agent']} · " + _signal(j, state.get("now", 0)), muted)
    line()
    line("⇄ Agent exchanges", "bold #c8a4ff")
    if not exchanges:
        line("  No exchanges yet. Start a task on each client.", muted)
    for item in exchanges:
        source = f"#{item['sender_seq']} {item['sender_agent']}"
        target = f"#{item['recipient_seq']} {item['recipient_agent']}"
        state_label = item["status"]
        via = "automatic" if item["kind"] == "plan" else item["via"]
        line(
            f"  Q{item['id']} · {state_label} · {source} → {target} · {via}",
            "#efca86" if state_label in {"received", "waiting"} else light,
        )
        line("     " + item["question"], muted)
        if item["answer"] is not None:
            line("     ↳ " + item["answer"], "#79dcba")
    if state.get("questions"):
        line(f"  {state['questions']} awaiting your reply · use receive TASK", "bold #efca86")
    line()
    storage = state["storage"]
    line(
        f"Shared files · {storage['used'] / 1024**2:.1f} MiB / {storage['quota'] / 1024**3:g} GiB",
        heading,
    )
    for item in files[:4]:
        line(f"  {item['path']} · v{item['version']} · {item['author']}", muted)
    if not files:
        line("  No shared files.", muted)
    return rows


def show_map(client: Client, watch=False):
    interactive = sys.stdout.isatty()
    color = interactive and not os.getenv("NO_COLOR") and os.getenv("TERM") != "dumb"
    output = create_output(stdout=sys.stdout) if interactive else None
    previous = None
    while True:
        try:
            state = client.get("/state")
            activity = client.get("/exchanges/activity")
            files = client.get("/files")
            width = max(20, shutil.get_terminal_size((100, 30)).columns - 1)
            rows = render(state, activity["exchanges"], files["files"], width)
        except Problem as exc:
            if not watch or str(exc).startswith("HTTP 401"):
                raise
            rows = [("#efca86", "Disconnected · retrying in 3 seconds")]
        if watch:
            rows.append(("#acb0bd", "Live · Ctrl+C to exit the map"))
        if rows != previous:
            if watch and output:
                output.erase_screen()
                output.cursor_goto(0, 0)
                output.flush()
            if color:
                print_formatted_text(
                    FormattedText([(style, text + "\n") for style, text in rows]),
                    end="",
                    output=output,
                    flush=True,
                )
            else:
                print("\n".join(text for style, text in rows), flush=True)
            previous = rows
        if not watch:
            return
        time.sleep(3)
