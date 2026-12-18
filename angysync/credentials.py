"""Keep existing records readable and protect newly written Windows credentials."""

import os


def protect(record: dict) -> dict:
    if os.name != "nt" or not record.get("token"):
        return record
    from .device_client import _protect

    data = record.copy()
    data["dpapi"] = _protect(data.pop("token"))
    return data


def unlock(record: dict) -> dict:
    if "dpapi" not in record:
        return record
    if os.name != "nt" or "token" in record:
        raise ValueError("Use the original Windows profile to read this credential.")
    from .device_client import _protect

    data = record.copy()
    data["token"] = _protect(data.pop("dpapi"), reading=True)
    return data
