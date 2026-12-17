"""Exercise the local Git baseline without a remote, a private repository, or user identity."""

import subprocess

import pytest
from test_continuity_client import setup
from test_continuity_drafts import act, build, show

from angysync.client import Problem
from angysync.draft_client import DraftWatcher


def git(root, *args):
    return subprocess.run(
        [
            "git",
            "-c",
            "core.autocrlf=false",
            "-c",
            "user.name=Test developer",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-C",
            str(root),
            *args,
        ],
        capture_output=True,
        check=True,
    ).stdout.strip()


def seed(root):
    git(root, "init", "-q")
    (root / "src/api.py").write_bytes(b"clean baseline\n")
    git(root, "add", "src/api.py")
    git(root, "commit", "-qm", "baseline")
    return git(root, "rev-parse", "HEAD").decode()


def test_git_inspection_never_shares_mcp_standard_input(tmp_path, monkeypatch):
    from angysync.draft_checkout import git as inspect

    calls = []

    def capture(*args, **kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(subprocess, "run", capture)
    inspect(tmp_path, "rev-parse", "--verify", "HEAD")
    inspect(tmp_path, "hash-object", "--no-filters", "--stdin", stdin=b"example")
    assert calls[0].get("stdin") == subprocess.DEVNULL or calls[0].get("input") == b""
    assert calls[1]["input"] == b"example"


def test_changed_source_requires_local_consent_and_matching_commit(
    tmp_path, monkeypatch, api, team
):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "credentials"))
    a, b = [
        setup(api, tmp_path / part, user)
        for part, user in zip(["one", "two"], team[:2], strict=True)
    ]
    first, second = [DraftWatcher(part["client"], part["job"]) for part in (a, b)]
    original = seed(a["root"])
    git(b["root"], "init", "-q")
    git(b["root"], "fetch", "--quiet", str(a["root"]), "HEAD")
    git(b["root"], "checkout", "-q", "--detach", "FETCH_HEAD")
    git(b["root"], "commit", "--allow-empty", "-qm", "Moved ahead")
    (a["root"] / "src/api.py").write_bytes(b"local changes")
    build(api, a, paths=["src/api.py"]).raise_for_status()
    with pytest.raises(Problem, match="include-existing"):
        first.tick(force=True)
    assert show(api, b)["warning"] == "existing" and not show(api, b)["batch"]
    assert first.tick(force=True, include_existing=True)["status"] == "saved"
    task = show(api, b)
    assert task["git"] == original
    old = act(api, a, task, "pause").raise_for_status().json()
    act(api, b, old, "take").raise_for_status()
    with pytest.raises(Problem, match="Git commit"):
        second.tick(force=True)
    assert show(api, b)["take"]["warning"] == "conflict"
    assert show(api, a)["holder"] == a["job"]
    assert (b["root"] / "src/api.py").read_bytes() == b"clean baseline\n"
    git(b["root"], "checkout", "--quiet", "--detach", original)
    assert second.tick(force=True)["status"] == "accepted"
    assert (b["root"] / "src/api.py").read_bytes() == b"local changes"
    assert git(b["root"], "rev-parse", "HEAD").decode() == original
    assert git(b["root"], "diff", "--cached", "--name-only") == b""
    assert git(b["root"], "diff", "--name-only") == b"src/api.py"


def test_preselected_clean_baseline_and_later_edits_sync_automatically(
    tmp_path, monkeypatch, api, team
):
    monkeypatch.setenv("ANGYSYNC_HOME", str(tmp_path / "credentials"))
    a = setup(api, tmp_path / "sender", team[0])
    watcher = DraftWatcher(a["client"], a["job"])
    original = seed(a["root"])
    build(api, a, paths=["src/api.py"]).raise_for_status()
    assert watcher.tick(force=True)["status"] == "saved"
    (a["root"] / "src/api.py").write_bytes(b"selected change")
    assert watcher.tick(force=True)["status"] == "saved"
    assert show(api, a)["git"] == original
