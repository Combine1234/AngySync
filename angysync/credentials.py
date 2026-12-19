"""Keep existing records readable and protect newly written Windows credentials."""

import json
import os


def protect(record: dict) -> dict:
    if os.name != "nt" or not record.get("token"):
        return record
    from .device_client import _protect

    data = record.copy()
    data["dpapi"] = _protect(data.pop("token"))
    return data


def unlock(record: dict) -> dict:
    if not isinstance(record, dict):
        raise ValueError("Invalid credential record.")
    if "dpapi" not in record:
        return record
    if os.name != "nt" or "token" in record or not isinstance(record["dpapi"], str):
        raise ValueError("Use the original Windows profile to read this credential.")
    from .device_client import _protect

    data = record.copy()
    data["token"] = _protect(data.pop("dpapi"), reading=True)
    return data


def binding_format(record):
    if record is None:
        return "absent"
    if not isinstance(record, dict):
        return "invalid"
    if "dpapi" in record:
        return (
            "windows_dpapi"
            if isinstance(record["dpapi"], str) and record["dpapi"] and "token" not in record
            else "invalid"
        )
    if isinstance(record.get("token"), str) and record["token"]:
        return "file"
    return "device_only" if record.get("device_grant") else "invalid"


def migrate(path, *, apply=False):
    """Preflight the replacement before a single atomic write. No plaintext backup."""
    from .client import Problem, private_write
    from .device_client import _locked

    if not path.is_file() or path.is_symlink() or path.resolve() != path:
        raise Problem("Use the exact project root with an existing local credential.")
    original = path.read_bytes()
    record = json.loads(original)
    previous = binding_format(record)
    if previous not in {"file", "windows_dpapi"}:
        raise Problem("No usable credential to upgrade. Existing settings kept.")
    current = unlock(record)
    proposed = "windows_dpapi" if os.name == "nt" else "file"
    if apply:
        with _locked(path):
            replacement = protect(current)
            if binding_format(replacement) != proposed or unlock(replacement) != current:
                raise Problem("Could not verify credential protection. Existing settings kept.")
            if path.read_bytes() != original or path.resolve() != path:
                raise Problem("Binding changed during upgrade. Review this folder again.")
            private_write(path, json.dumps(replacement))
    return {"previous": previous, "storage": proposed, "applied": apply}
