"""Manage an account from the terminal without copying private member keys."""

import sys

from .client import Binding, Client, Problem, config_path, home, safe_id, save_binding


def manage(args, client: Client):
    operation = args.operation
    if operation == "list":
        return client.get("/projects")
    if operation == "create":
        result = client.post("/projects", name=args.name)
        return {k: result[k] for k in ("room", "name", "id", "role")}

    room = safe_id(args.room)
    path = f"/projects/{room}/"
    if operation == "restore":
        return client.post(path + "restore", **({"name": args.name} if args.name else {}))

    entry = next((p for p in client.get("/projects")["projects"] if p["room"] == room), None)
    if not entry:
        raise Problem("Workspace not found. Check 'workspace list'.")
    if operation == "bind":
        root = args.directory.resolve(strict=True)
        if (
            not root.is_dir()
            or home().is_relative_to(root)
            or root.is_relative_to(home())
            or config_path(root).exists()
        ):
            raise Problem("Choose an existing, unbound project folder outside AngySync settings.")
        project = client.post(path + "open")
        save_binding(
            Binding(root, client.binding.server, project["token"]), room=room, name=project["name"]
        )
        return {"room": room, "name": project["name"], "directory": str(root)}

    if entry["role"] != "owner":
        raise Problem("Only the workspace owner can do that.")
    if operation == "rename":
        return client.post(path + "rename", name=args.name, previous=entry["name"])

    if operation != "delete":
        raise Problem("Unknown workspace operation")
    print(
        f"Move {entry['name']!r} to trash? Everyone loses access, agents disconnect and "
        "unfinished uploads are discarded. Files and history are purged after 7 days.",
        file=sys.stderr,
    )
    print("Enter the exact workspace name to confirm: ", file=sys.stderr, end="", flush=True)
    if input() != entry["name"]:
        raise Problem("Name did not match. Workspace unchanged.")
    return client.post(path + "delete", name=entry["name"])
