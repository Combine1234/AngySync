"""One approved device observes only the paths selected for its active job."""

import contextlib
import json
import random
import threading
import time

import httpx

from .client import Client, Problem, config_path, home, private_write, safe_id
from .device_client import _locked, checked_path, verify_folder
from .draft_checkout import (
    UnsafeDraft,
    install_set,
    matches_base,
    read_file,
    select_paths,
    stage_dir,
    staged_set,
)
from .draft_rules import checksum
from .paired import _file


def compare_local(client, job, draft, *, save=False):
    """An earlier writer may privately compare offline work, never rejoin by sending it."""
    from .store import new_id

    root = client.binding.root
    data = json.loads(_file(root).read_text(encoding="utf8"))
    verify_folder(root, data)
    grant = data.get("device_grant")
    settings = client.get(f"/jobs/{safe_id(job)}/drafts", compare=safe_id(draft))
    if (
        not grant
        or data["job"] != job
        or settings["room"] != data["room"]
        or grant["id"] != settings["device"]
        or settings["folders"] != grant["folders"]
    ):
        raise Problem("Check this device and the workspace before comparing local files.")
    task = settings.get("comparison")
    if not task or task["id"] != draft or not task["batch"]:
        raise Problem("Choose an earlier attempt with a verified draft in this workspace.")
    paths, _ = select_paths(root, grant["folders"], task)
    hashes = {entry["path"]: entry["sha256"] for entry in task["files"]}
    if sorted(hashes) != paths:
        raise Problem("Check the draft manifest before comparing local files.")
    result = {"draft": draft, "batch": task["batch"], "different": [], "same": [], "missing": []}
    target = home() / "recoveries" / config_path(root).stem / safe_id(draft) / new_id()
    if target.resolve().is_relative_to(root):
        raise Problem("The private recovery folder must be outside this project.")
    for name in paths:
        raw = read_file(root, name, missing=True)
        if raw is None:
            result["missing"].append(name)
        elif checksum(raw) == hashes[name]:
            result["same"].append(name)
        else:
            result["different"].append(name)
            if save:
                private_write(target / name, raw.decode("utf8"), newline="")
                result["saved_under_home"] = target.relative_to(home()).as_posix()
    return result


class DraftWatcher:
    def __init__(self, client: Client, job: str, keeper=None):
        self.client = client
        self.job = safe_id(job)
        self.root = client.binding.root
        self.endpoint = f"/jobs/{self.job}/drafts"
        self.keeper = keeper
        self.pending = None
        self.observed = {}
        self.last = None
        self.changed = 0
        self.queue = home() / "queues" / config_path(self.root).stem / (self.job + ".json")

    def _get_blob(self, path, sha):
        if self.client.verify_binding:
            self.client.verify_binding()
        try:
            with self.client.http.stream(
                "GET", "/v1" + path + "/" + sha, headers=self.client.headers
            ) as r:
                if r.status_code != 200:
                    raise UnsafeDraft("conflict", "Handoff no longer available")
                data = bytearray()
                for chunk in r.iter_bytes():
                    data.extend(chunk)
                    if len(data) > 2 * 1024**2:
                        raise UnsafeDraft("invalid", "Oversized draft blob")
                return bytes(data)
        except httpx.HTTPError as exc:
            raise UnsafeDraft("offline", "Retry the handoff when connected") from exc

    def _warn(self, task, code):
        if task.get("warning") != code:
            with contextlib.suppress(Problem):
                self.client.post(
                    self.endpoint + "/" + task["id"] + "/warning",
                    revision=task["revision"],
                    code=code,
                )

    def _receive(self, task, folders):
        path = self.endpoint + "/" + safe_id(task["id"])
        batch = safe_id(task["batch"])
        folder, originals = staged_set(
            self.root, task, folders, lambda sha: self._get_blob(path + "/blob/" + batch, sha)
        )
        # A lost response must not cause the receiver to upload its old files over the draft.
        private_write(self.queue, json.dumps({"take": task["id"], "batch": batch}))
        received = self.client.post(path + "/accept", revision=task["revision"], batch=batch)
        # The server serializes competing receivers here. Keep the brief pending
        # until the winning device has installed the entire set. If installation
        # fails, report the problem against the new holder's revision.
        if received["batch"] != batch or received["holder"] != self.job:
            raise UnsafeDraft("conflict", "Handoff changed before installation")
        task["revision"] = received["revision"]
        task["warning"] = received["warning"]
        install_set(self.root, task, folder, originals)
        self.queue.unlink(missing_ok=True)
        self.last = None
        self.client.post(path + "/warning", revision=received["revision"], code="ready")
        return {"status": "accepted", "id": task["id"], "batch": received["batch"]}

    def _recover(self, task, folders):
        if not self.queue.exists():
            return
        queued = json.loads(self.queue.read_text(encoding="utf-8"))
        if queued.get("take") != task["id"] or queued["batch"] != task["batch"]:
            return
        select_paths(self.root, folders, task)
        folder = stage_dir(self.root, task)
        originals = {}
        for i, e in enumerate(task["files"]):
            old = folder / (str(i) + ".original")
            before = old.read_bytes() if old.exists() else None
            data = read_file(self.root, e["path"], missing=True)
            if data != before and (data is None or checksum(data) != e["sha256"]):
                raise UnsafeDraft("conflict", "Review local changes before restoring the handoff")
            originals[e["path"]] = data
        install_set(self.root, task, folder, originals)
        self.queue.unlink(missing_ok=True)

    def _send(self, task, folders, force, include_existing):
        uid = safe_id(task["id"])
        path = self.endpoint + "/" + uid
        names, git = select_paths(self.root, folders, task)
        if task["reserved"] != len(names):
            raise UnsafeDraft("reservation", "Check reservations and resume from the workspace")
        files = []
        observed = {}
        for name in names:
            info = checked_path(self.root, name).stat()
            signature = (
                uid,
                info.st_dev,
                info.st_ino,
                info.st_mtime_ns,
                info.st_ctime_ns,
                info.st_size,
            )
            previous = self.observed.get(name)
            if (
                previous
                and not force
                and previous[0] == signature
                and time.monotonic() - previous[2] < 30
            ):
                entry = previous[1]
                observed[name] = previous
            else:
                data = read_file(self.root, name)
                base = task["paths"][name]
                if (
                    not task["batch"]
                    and not include_existing
                    and (git or base["sha256"])
                    and not matches_base(self.root, name, base, data, git)
                ):
                    raise UnsafeDraft(
                        "existing",
                        "Review prior local edits before syncing. Use angysync agent sync --include-existing to include them.",
                    )
                entry = {"path": name, "size": len(data), "sha256": checksum(data)}
                observed[name] = (signature, entry, time.monotonic())
            files.append(entry)
        self.observed = observed
        if files == task["files"] and not task["transferring"]:
            self.pending = None
            self.queue.unlink(missing_ok=True)
            if task["warning"]:
                self._warn(task, "ready")
            return {"status": "synced", "batch": task["batch"]}
        observation = (uid, task["revision"], files)
        if self.pending != observation:
            self.pending = observation
            self.changed = time.monotonic()
            private_write(
                self.queue, json.dumps({"draft": uid, "revision": task["revision"], "files": files})
            )
            if not force:
                self._warn(task, "waiting")
        if not force and time.monotonic() - self.changed < 2:
            return {"status": "settling"}
        result = self.client.post(path + "/batch", revision=task["revision"], files=files, git=git)
        if result["complete"]:
            return {"status": "synced", "batch": result["batch"]}
        batch = safe_id(result["batch"])
        missing = set(result["missing"])
        for item in files:
            sha = item["sha256"]
            if sha not in missing:
                continue
            data = read_file(self.root, item["path"])
            if checksum(data) != sha:
                raise UnsafeDraft("changed", "File changed while uploading")
            self.client.request(
                "PATCH",
                path + "/batch/" + batch + "/" + sha,
                headers={"Content-Type": "application/octet-stream"},
                content=data,
            )
            missing.remove(sha)
        if missing or any(checksum(read_file(self.root, f["path"])) != f["sha256"] for f in files):
            raise UnsafeDraft("changed", "Draft changed before final verification")
        ready = self.client.post(path + "/complete", revision=task["revision"], batch=batch)
        self.queue.unlink(missing_ok=True)
        self.pending = None
        return {"status": "saved", "batch": ready["batch"]}

    def tick(self, force=False, *, include_existing=False):
        path = _file(self.root)
        if not path.is_file():
            return {"status": "idle"}
        data = json.loads(path.read_text(encoding="utf-8"))
        grant = data.get("device_grant")
        if not grant or data["job"] != self.job:
            return {"status": "idle"}
        self.queue.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # The MCP watcher and a manual CLI sync must not adopt a handoff twice.
        with _locked(self.queue):
            return self._tick(data, grant, force, include_existing)

    def _tick(self, data, grant, force, include_existing):
        verify_folder(self.root, data)
        state = self.client.get(self.endpoint)
        if (
            grant["id"] != state["device"]
            or grant["folders"] != state["folders"]
            or data["room"] != state["room"]
        ):
            raise Problem("Device or folder scope changed. Check the workspace before syncing.")
        task = state["offer"] or state["current"]
        if not task:
            self.pending = None
            self.observed.clear()
            self.last = None
            return {"status": "idle"}
        try:
            if state["offer"]:
                return self._receive(task, state["folders"])
            self._recover(task, state["folders"])
            result = self._send(task, state["folders"], force, include_existing)
            if self.keeper and (self.last != task["id"] or result["status"] == "saved"):
                self.keeper.touch(self.job, state.get("leases", []))
            self.last = task["id"]
            return result
        except UnsafeDraft as exc:
            self._warn(task, exc.code)
            raise
        except (ValueError, OSError) as exc:
            self._warn(task, "invalid")
            raise Problem("File unavailable or outside the approved source folder") from exc
        except Problem as exc:
            code = "quota" if str(exc).startswith(("HTTP 413:", "HTTP 507:")) else "conflict"
            self._warn(task, code)
            raise

    def run(self, stop):
        delay = 2
        watcher = self
        while not stop.wait(delay):
            if self.keeper:
                current = self.keeper.running_job(watcher.job)
                if not current:
                    return
                if current != watcher.job:
                    # A new job has its own queue and no selected files.
                    watcher = DraftWatcher(self.client, current, self.keeper)
            try:
                watcher.tick()
                delay = 2
            except (Problem, OSError, ValueError, KeyError):
                delay = min(30, random.uniform(1.5, 2) * delay)


@contextlib.contextmanager
def watch_drafts(client, job, keeper=None):
    if not job:
        yield
        return
    stop = threading.Event()
    watcher = DraftWatcher(client, job, keeper)
    worker = threading.Thread(target=watcher.run, args=(stop,), daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=2)
