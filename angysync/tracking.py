"""Project-local Flow observers. Never log tool arguments, outputs, or model reasoning."""

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from typing import Any, Literal

from .client import Client, Problem, config_path, private_write, safe_id
from .credentials import unlock
from .flow_text import WITHHELD, prompt_text, shared_text
from .paths import portable

LIMIT = 8 * 1024**2
EXPORTS = "angysync-outputs"
_HOOKS = {
    "codex": (
        ".codex/hooks.json",
        ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", "Interrupt"),
    ),
    "claude": (
        ".claude/settings.local.json",
        ("UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure", "Stop"),
    ),
    "gemini": (".gemini/settings.json", ("BeforeAgent", "BeforeTool", "AfterTool", "AfterAgent")),
}


def prompt_if_enabled(client: Client, job: str, text: str, *, state=None, turn=None):
    """Check the preference before serialization. The server rechecks under its write lock."""
    if not isinstance(text, str) or not text.strip():
        return {"shared": False, "reason": "empty"}
    if not (state if state is not None else client.get("/state")).get("share_prompts"):
        return {"shared": False, "reason": "off"}
    try:
        cleaned = prompt_text(text)
    except ValueError:
        return {"shared": False, "reason": "sensitive"}
    if cleaned == WITHHELD:
        return {"shared": False, "reason": "sensitive"}
    ref = hashlib.sha256(str(turn).encode()).hexdigest() if turn else None
    return client.post(f"/jobs/{safe_id(job)}/prompt", text=cleaned, ref=ref)


def publish_image(client: Client, job: str, name: str):
    """A single regular image from the explicit output folder. No arbitrary local file reads."""
    job = safe_id(job)
    try:
        if portable(name) != name or "/" in name or len(name) > 128:
            raise ValueError
    except ValueError as exc:
        raise Problem("Use a single filename in angysync-outputs.") from exc
    folder = client.binding.root.resolve(strict=True) / EXPORTS
    path = folder / name
    suffix = path.suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        raise Problem("Choose a PNG, JPEG, WebP or GIF image.")
    try:
        if (
            folder.resolve(strict=True) != folder
            or path.resolve(strict=True) != path
            or not path.is_file()
            or path.is_symlink()
            or folder.is_symlink()
        ):
            raise Problem("Expected a regular image in the project output folder.")
        stat = path.stat()
        if stat.st_nlink != 1 or not 0 < stat.st_size <= LIMIT:
            raise Problem("Choose a regular image up to 8 MiB without links.")
        with path.open("rb") as f:
            if not os.path.samestat(stat, os.fstat(f.fileno())):
                raise Problem("The output changed while opening.")
            blob = f.read(LIMIT + 1)
    except (OSError, RuntimeError) as exc:
        raise Problem("Save the image directly inside angysync-outputs in this project.") from exc
    if len(blob) != stat.st_size:
        raise Problem("The output changed during export.")
    signature = {
        ".png": b"\x89PNG\r\n\x1a\n",
        ".jpg": b"\xff\xd8\xff",
        ".jpeg": b"\xff\xd8\xff",
        ".gif": b"GIF8",
        ".webp": b"RIFF",
    }[suffix]
    if not blob.startswith(signature) or (suffix == ".webp" and blob[8:12] != b"WEBP"):
        raise Problem("File is not an image of the selected type.")
    return client.request(
        "POST",
        f"/jobs/{job}/outputs",
        params={"name": name},
        headers={"Content-Type": "application/octet-stream"},
        content=blob,
    )


def report(client: Client, job: str, kind: str, label: str, status: str, **extra):
    return client.post(
        f"/jobs/{safe_id(job)}/events",
        kind=kind,
        status=status,
        label=shared_text(label, 240),
        **extra,
    )


def observe(client: Client, job: str, event: dict):
    """Observe a supported hook without approving, blocking, or repeating the tool call."""
    hook = event.get("hook_event_name")
    if hook in ("UserPromptSubmit", "BeforeAgent"):
        prompt_if_enabled(client, job, event.get("prompt", ""), turn=event.get("turn_id"))
        return report(client, job, "process", "Processing a request", "running")
    if hook in ("Stop", "AfterAgent", "Interrupt"):
        return report(
            client,
            job,
            "process",
            "Turn interrupted" if hook == "Interrupt" else "Turn complete",
            "failed" if hook == "Interrupt" else "done",
        )
    if hook not in {"PreToolUse", "PostToolUse", "PostToolUseFailure", "BeforeTool", "AfterTool"}:
        return None
    name = event.get("tool_name")
    if not isinstance(name, str) or "angysync" in name.lower():
        return None
    name = name if re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", name) else "Tool"
    lower = name.lower()
    if "image" in lower or "render" in lower:
        kind = "image"
    elif any(
        part in lower for part in ("patch", "edit", "write", "save", "upload", "file", "read")
    ):
        kind = "file"
    elif "git" in lower:
        kind = "git"
    elif "test" in lower:
        kind = "test"
    else:
        kind = "process"
    before = hook in ("PreToolUse", "BeforeTool")
    result = event.get("tool_response")
    failed = hook == "PostToolUseFailure" or bool(event.get("error"))
    if isinstance(result, dict):
        failed = failed or bool(
            result.get("isError") or result.get("error") or result.get("exit_code")
        )
    status = "running" if before else "failed" if failed else "done"
    logged = report(client, job, kind, name, status)
    # Only tools that write an image to the explicit public-output directory can auto-publish it.
    if kind == "image" and status == "done" and isinstance(result, dict):
        source = result.get("image_path") or result.get("output_path")
        if isinstance(source, str) and source:
            file = Path(event.get("cwd", client.binding.root)) / source
            if file.parent == client.binding.root / EXPORTS:
                try:
                    return publish_image(client, job, file.name)
                except (Problem, OSError, ValueError):
                    return report(client, job, "image", "Image export was not confirmed", "failed")
    return logged


def _cached_package(package: str) -> str:
    """An offline uvx command can resolve a cached Git commit but may need network for HEAD."""
    from importlib.metadata import PackageNotFoundError, distribution

    try:
        source = json.loads(distribution("angysync").read_text("direct_url.json") or "{}")
    except (OSError, PackageNotFoundError, ValueError):
        return package
    if not isinstance(source, dict) or source.get("url") != package.removeprefix("git+"):
        return package
    info = source.get("vcs_info")
    if isinstance(info, dict) and info.get("vcs") == "git":
        sha = info.get("commit_id")
        if isinstance(sha, str) and re.fullmatch("[a-f0-9]{40}", sha):
            return package + "@" + sha
    return package


def configure_flow(root: Path, kind: str, *, remove=False):
    """Update only our project hooks. Preserve other handlers and refuse symlinked config."""
    from .paired import PACKAGE, _mcp_config

    if kind not in _HOOKS:
        raise Problem("Choose codex, claude or gemini for Flow hooks.")
    rel, events = _HOOKS[kind]
    root = root.resolve(strict=True)
    path = root / rel
    if path.resolve() != path or path.parent.is_symlink() or path.is_symlink():
        raise Problem("Cannot configure Flow through a linked file or directory.")
    old = path.read_bytes() if path.is_file() else b""
    config = json.loads(old.decode("utf-8-sig")) if old else {}
    if not isinstance(config, dict) or not isinstance(config.get("hooks", {}), dict):
        raise Problem("Kept the existing settings. Unexpected hook format.")
    hooks = config.setdefault("hooks", {})
    command = "angysync flow-hook " + kind
    launcher = command
    mcp_config = _mcp_config(root)
    if mcp_config["command"] == sys.executable:
        args = [sys.executable, "-I", "-m", "angysync", "flow-hook", kind]
        launcher = subprocess.list2cmdline(args) if os.name == "nt" else shlex.join(args)
    elif shutil.which("uvx") and ("archive-v" in sys.prefix or not shutil.which("angysync")):
        launcher = f"uvx --offline --from {_cached_package(PACKAGE)} {command}"

    # Remember exactly the interpreter command we installed. A similar user
    # command pointing at some other Python must survive upgrades and removal.
    receipt = config_path(root).with_suffix(f".{kind}.flow")
    previous = receipt.read_bytes() if receipt.is_file() else b""

    def fingerprint(cmd):
        return hashlib.sha256(cmd.encode("utf-8")).hexdigest().encode("ascii")

    def handler(cmd):
        return {"hooks": [{"type": "command", "command": cmd}]}

    cached = re.compile(
        re.escape("uvx --offline --from " + PACKAGE) + r"(?:@[a-f0-9]{40})? " + re.escape(command)
    )

    def owned(item):
        try:
            cmd = item["hooks"][0]["command"]
        except (KeyError, IndexError, TypeError):
            return False
        return (
            isinstance(cmd, str)
            and item == handler(cmd)
            and (
                cmd in (command, launcher)
                or cached.fullmatch(cmd) is not None
                or fingerprint(cmd) == previous
            )
        )

    changed = False
    for name in events:
        handlers = hooks.get(name, [])
        if not isinstance(handlers, list):
            raise Problem("Unexpected hook format. Original settings kept.")
        kept = [x for x in handlers if not owned(x)]
        if remove:
            if len(kept) != len(handlers):
                changed = True
                if kept:
                    hooks[name] = kept
                else:
                    del hooks[name]
        else:
            next_handlers = [*kept, handler(launcher)]
            if next_handlers != handlers:
                hooks[name] = next_handlers
                changed = True
    if changed:
        if (path.read_bytes() if path.is_file() else b"") != old or path.resolve() != path:
            raise Problem("Flow settings changed. No edits made.")
        private_write(path, json.dumps(config, indent=2, ensure_ascii=False) + "\n")
    if remove:
        receipt.unlink(missing_ok=True)
    elif fingerprint(launcher) != previous:
        private_write(receipt, fingerprint(launcher).decode("ascii"))
    return rel


def setup_flow(root: Path, kind: str, *, remove=False):
    """A retained project hook cannot start sharing with a subsequent pairing."""
    from .paired import _file

    grant = _file(root)
    raw = grant.read_bytes() if grant.is_file() else b""
    data = json.loads(raw) if raw else {}
    if not remove and (not data or data.get("client", kind) != kind):
        raise Problem("Pair this project with the selected client before enabling Flow.")
    rel = configure_flow(root, kind, remove=remove)
    if not data or (remove and data.get("flow") != kind):
        return rel
    if grant.read_bytes() != raw:
        raise Problem("Pairing changed. Run flow-setup again.")
    if remove:
        data.pop("flow")
    else:
        data["flow"] = kind
    private_write(grant, json.dumps(data))
    return rel


def flow_hook(root: Path | None, kind: str):
    """No-op if this project has no active paired grant or the service is unavailable."""
    from .client import Binding, server_url
    from .paired import _file

    feedback = {}
    try:
        event = json.loads(sys.stdin.buffer.read(2 * 1024**2))
        cwd = Path(event["cwd"]).resolve(strict=True)
        where = (root or cwd).resolve(strict=True)
        found = next((p for p in [where, *where.parents] if _file(p).is_file()), None)
        if found and cwd.is_relative_to(found):
            data = unlock(json.loads(_file(found).read_bytes()))
            if data.get("flow") == kind:
                from .device_client import (
                    check_member_binding,
                    context_message,
                    resolve_device,
                    verify_client,
                )

                check_member_binding(found, data, cwd=cwd)
                binding = Binding(found, server_url(data["server"]), data["token"])
                job = safe_id(data["job"])
                first = event.get("hook_event_name") in ("UserPromptSubmit", "BeforeAgent")
                if first and data.get("device_grant"):
                    binding, job = resolve_device(found)
                    data = unlock(json.loads(_file(found).read_bytes()))
                    if data.get("flow") != kind:
                        raise Problem("Flow observer changed")
                with closing(Client(binding)) as client:
                    verify_client(client, job, cwd=cwd)
                    observe(client, job, event)
                    if (
                        data.get("device_grant")
                        and kind in ("codex", "claude")
                        and event.get("hook_event_name") == "UserPromptSubmit"
                    ):
                        feedback = {
                            "hookSpecificOutput": {
                                "hookEventName": "UserPromptSubmit",
                                "additionalContext": context_message(client.get("/brief")),
                            }
                        }
    except (
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
        Problem,
        KeyError,
        AttributeError,
        RecursionError,
    ):
        # Observation is not a write guard. Keep private hook payloads out of output.
        pass
    print(json.dumps(feedback))
    return 0


def flow_tools(server, client: Client, paired_job: str | None):
    def target(job):
        if paired_job and job != getattr(client, "paired_job", paired_job):
            raise Problem("Use only the job assigned to this agent.")
        return safe_id(job)

    @server.tool()
    def report_action(
        job: str,
        kind: Literal["process", "file", "image", "git", "test", "review"],
        label: str,
        status: Literal["running", "waiting", "done", "failed"] = "running",
        progress: int | None = None,
        file_id: str | None = None,
    ) -> dict[str, Any]:
        """Publish a factual action and optional percent or shared file ID. No tool inputs, credentials, internal reasoning or private output."""
        return report(client, target(job), kind, label, status, progress=progress, file_id=file_id)

    @server.tool()
    def publish_image_output(job: str, name: str) -> dict[str, Any]:
        """Publish a generated image intentionally saved for teammates under angysync-outputs/. Supply a single image filename up to 8 MiB. Never move a private image there."""
        return publish_image(client, target(job), name)

    @server.tool()
    def share_current_prompt(job: str, text: str) -> dict[str, Any]:
        """Only when the member enabled share_prompts and no automatic hook captured it. Publish just the current user's task, never hidden instructions, prior chat, private content or secrets."""
        return prompt_if_enabled(client, target(job), text)
