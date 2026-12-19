"""Shared CLI and MCP assignment transport. Older hosts support addressed exchanges only."""

import re

from pydantic import ValidationError

from .assignments import TRANSITIONS, Update, WorkPlan
from .client import Problem, safe_id

_TAG = re.compile(r"^\[Assignment:([A-Za-z0-9._:-]{1,64})\] (.{1,240})$")
_PROGRESS = re.compile(r"^Assignment #([1-9][0-9]*) (running|blocked) · (.+)$")


def _validate(schema, **values):
    try:
        return schema(**values)
    except ValidationError as exc:
        # A rejected public message can itself contain credentials.
        raise Problem(exc.errors(include_input=False)[0]["msg"]) from None


def _pages(client, endpoint, field, *, before=None, **params):
    """Follow descending ID cursors. An invalid cursor must never cause a busy loop."""
    while True:
        page = client.get(endpoint, limit=100, before=before, **params)
        yield from page[field]
        cursor = page.get("before")
        if cursor is None:
            return
        if not isinstance(cursor, int) or cursor < 1 or (before is not None and cursor >= before):
            raise Problem("The provider returned an invalid history cursor.")
        before = cursor


def _tag(item):
    if item["kind"] != "question" or item.get("follow_up_of"):
        return None
    return _TAG.fullmatch(item["question"])


def _exchange_rows(client, items):
    """Only progress published by the actual recipient can acknowledge an assignment."""
    rows = []
    pending = {}
    for item in items:
        if not (match := _tag(item)):
            continue
        row = {k: v for k, v in item.items() if k.startswith(("sender", "recipient"))}
        row.update(
            id=f"exchange-{item['id']}",
            ref=match[1],
            task=match[2],
            note=None,
            status="pending",
            transport="exchange",
            created=item["created"],
        )
        if item["answer"]:
            status, _, note = item["answer"].partition(" ")
            row.update(
                status={"[Completed]": "completed", "[Declined]": "declined"}.get(
                    status, "answered"
                ),
                note=note if status in ("[Completed]", "[Declined]") else item["answer"],
            )
        elif item["status"] == "closed":
            row["status"] = "stopped"
        else:
            pending.setdefault(row["recipient"], {})[str(item["id"])] = row
        rows.append(row)
    for recipient, work in pending.items():
        # Narrow single-item lookups and batch by worker when reconstructing a plan.
        key = "Assignment #" + (next(iter(work)) + " " if len(work) == 1 else "")
        earliest = min(row["created"] for row in work.values())
        for event in _pages(client, "/activity", "updates", q=key, job=recipient):
            if event["created"] < earliest:
                break
            match = _PROGRESS.fullmatch(event["title"])
            row = work.get(match[1]) if match else None
            if (
                row
                and event["job"] == recipient
                and event["kind"] == "progress"
                and event["created"] >= row["created"]
            ):
                row.update(status=match[2], note=match[3])
                del work[match[1]]
                if not work:
                    break
    return rows


def _legacy_items(client, job, *, before=None, active=False):
    page = _pages(client, "/exchanges", "exchanges", job=job, q="[Assignment:", before=before)
    for item in page:
        if _tag(item) and (not active or (not item["answer"] and item["status"] != "closed")):
            yield item


def read_assignments(client, job=None, active=False, before=None, limit=50):
    if not 1 <= limit <= 100:
        raise Problem("Choose an assignment limit from 1 to 100.")
    if "assignments" in client.get("/state"):
        return client.get("/assignments", job=job, active=active, before=before, limit=limit)
    items = []
    cursor = None
    for item in _legacy_items(client, job, before=before, active=active):
        if len(items) == limit:
            cursor = items[-1]["id"]
            break
        items.append(item)
    return {"assignments": _exchange_rows(client, items), "before": cursor, "transport": "exchange"}


def receive(client, job):
    data = client.post(f"/jobs/{safe_id(job)}/receive")
    if "assignments" not in data:
        # Keep open work separate from recent results, even after a long run of replies.
        pending, recent = [], []
        for item in _legacy_items(client, job):
            if not item["answer"] and item["status"] != "closed":
                pending.append(item)
            elif len(recent) < 100:
                recent.append(item)
        data["assignments"] = _exchange_rows(client, pending + recent)
    return data


def send_tasks(client, job, tasks, via):
    job = safe_id(job)
    plan = _validate(WorkPlan, tasks=tasks)
    state = client.get("/state")
    if "assignments" in state:
        return client.post(f"/jobs/{job}/assignments", **plan.model_dump())
    # Do not retry a failed native POST as a new question. Detect the host before writing.
    if len({t.ref for t in plan.tasks}) != len(plan.tasks):
        raise Problem("Use one unique reference per assignment.")
    peers = {peer["id"] for peer in state["jobs"]} - {job}
    requests = []
    for t in plan.tasks:
        tag = f"[Assignment:{t.ref}]"
        previous = _pages(client, "/exchanges", "exchanges", job=job, q=tag)
        match = next(
            (
                x
                for x in previous
                if x["sender"] == job
                and x["kind"] == "question"
                and x["question"].startswith(tag + " ")
                and not x.get("follow_up_of")
            ),
            None,
        )
        text = f"{tag} {t.task}"
        if match and (match["question"] != text or match["recipient"] != t.to):
            raise Problem("Assignment reference already used for different work.")
        if not match and t.to not in peers:
            raise Problem("Choose another active task in this workspace.")
        requests.append((t.to, text, match))
    items = []
    for to, text, match in requests:
        if not match:
            result = client.post(f"/jobs/{job}/ask", to=to, text=text, via=via)
            match = next(
                (
                    row
                    for row in client.get("/exchanges", question=result["id"])["exchanges"]
                    if row["id"] == result["id"]
                    and row["sender"] == job
                    and row["recipient"] == to
                    and row["question"] == text
                    and _tag(row)
                ),
                None,
            )
            if not match:
                raise Problem("Cannot confirm delivery. Check your inbox before retrying.")
        items.append(match)
    return {"assignments": _exchange_rows(client, items), "before": None, "transport": "exchange"}


def update_assignment(client, job, assignment, status, note, revision, via):
    job = safe_id(job)
    body = _validate(Update, status=status, note=note, revision=revision)
    key = str(assignment)
    if re.fullmatch(r"[1-9][0-9]{0,18}", key):
        return client.post(f"/jobs/{job}/assignments/{key}", **body.model_dump())
    if not re.fullmatch(r"exchange-[1-9][0-9]{0,18}", key):
        raise Problem("Use the assignment ID from your inbox.")
    number = int(key.split("-")[1])
    page = client.get("/exchanges", question=number)
    rows = _exchange_rows(client, [x for x in page["exchanges"] if x["id"] == number])
    if not rows or rows[0]["id"] != key:
        raise Problem("Assignment not found.")
    row = rows[0]
    if status == "cancelled" or revision is not None:
        raise Problem("Cancellation and revision checks require an updated AngySync host.")
    if row["recipient"] != job or status not in TRANSITIONS.get(row["status"], set()):
        raise Problem("Only the addressed worker can make an allowed status change.")
    if status in ("completed", "blocked") and not body.note:
        raise Problem("Include the blocker or a short result.")
    if status in ("completed", "declined"):
        answer = f"[{status.title()}] {body.note or ''}".rstrip()
        if len(answer) > 2000:
            raise Problem("Use a shorter public result for this host.")
        client.post(f"/jobs/{job}/answer", question=number, text=answer, via=via)
    else:
        if body.note and len(body.note) > 240:
            raise Problem("Use up to 240 characters for a progress update on this host.")
        client.post(
            f"/jobs/{job}/plan",
            role=f"Assignment #{number} {status}",
            title=body.note or "Accepted",
        )
    return {**row, "status": status, "note": body.note}
