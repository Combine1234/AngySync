#!/bin/sh
# Initial install only. A systemd user manager and Python 3.11+ with venv or uv are required.
set -eu
umask 077
cd "$(dirname "$0")/.."
root="$HOME/.local/share/angysync"
units="$HOME/.config/systemd/user"
unit="$units/angysync.service"
if [ "$(id -u)" = 0 ]; then
    echo "Run under the account that will own this provider." >&2
    exit 1
fi
for target in "$root/current" "$root/data" "$unit"; do
    if [ -e "$target" ] || [ -L "$target" ]; then
        echo "Existing installation detected at $target. No files changed." >&2
        exit 1
    fi
done
systemctl --user show --property=Version >/dev/null
if systemctl --user cat angysync.service >/dev/null 2>&1; then
    echo "This account already has an angysync.service unit." >&2
    exit 1
fi
python3 - <<'PY'
import socket
with socket.socket() as s:
    s.bind(("127.0.0.1", 8844))
PY
mkdir -p "$root/releases" "$units"
release=$(mktemp -d "$root/releases/release-XXXXXXXX")
cp -R angysync README.md LICENSE pyproject.toml uv.lock "$release/"
set -- deploy/angysync-*.whl
if command -v uv >/dev/null 2>&1; then
    (cd "$release" && uv sync --locked --no-dev --no-editable)
elif [ -s deploy/requirements.txt ] && [ "$#" -eq 1 ] && [ -f "$1" ]; then
    python3 -c 'import sys; assert sys.version_info >= (3,11), "Python 3.11+ required"'
    python3 -m venv "$release/.venv"
    "$release/.venv/bin/python" -m pip install --disable-pip-version-check --require-hashes -r deploy/requirements.txt
    "$release/.venv/bin/python" -m pip install --disable-pip-version-check --no-deps "$1"
else
    echo "Install uv for this user or use the prepared Linux bundle." >&2
    exit 1
fi
"$release/.venv/bin/angysync" --version
ln -s "$release" "$root/current"
mkdir -m 700 "$root/data"
install -m 600 deploy/angysync.service "$unit"
systemctl --user daemon-reload
systemctl --user enable --now angysync.service
python3 - <<'PY'
import json
import time
from urllib.request import ProxyHandler, build_opener
client = build_opener(ProxyHandler({}))
for _ in range(40):
    try:
        with client.open("http://127.0.0.1:8844/health", timeout=2) as response:
            if json.load(response).get("status") == "ok":
                print("AngySync is healthy on 127.0.0.1:8844")
                break
    except OSError:
        time.sleep(.5)
else:
    raise SystemExit("Check systemctl --user status angysync.service")
PY
