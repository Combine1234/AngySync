"""Check the public Git tree and release archives before publishing AngySync Core."""

import argparse
import subprocess
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

WEB_EXTENSIONS = {".html", ".htm", ".js", ".jsx", ".mjs", ".css", ".woff", ".woff2", ".tsx"}


def verify(names, label, *, strip_root=False):
    files = set()
    for name in names:
        path = PurePosixPath(name)
        if strip_root:
            path = PurePosixPath(*path.parts[1:])
        if (
            path.suffix.lower() in WEB_EXTENSIONS
            or path.parts[:2] in {("angysync", "web"), ("scripts", "web"), ("docs", "prototypes")}
            or "private-data" in path.parts
            or path.name.endswith("dashboard.py")
            or path.name in {"test_discovery.py", "robots.txt", "sitemap.xml"}
        ):
            raise SystemExit(f"Unexpected private site file in {label}: {path}")
        files.add(path.as_posix())
    required = {
        "angysync/" + name + ".py" for name in ("cli", "server", "bridge", "workspace_trash")
    }
    if missing := required - files:
        raise SystemExit(f"Incomplete {label}: {sorted(missing)}")
    print(f"{label}: {len(files)} files checked")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path, nargs="?", default=Path("dist"))
    args = parser.parse_args()
    tracked = subprocess.check_output(["git", "ls-files", "-z"]).decode().rstrip("\0").split("\0")
    verify(tracked, "Git index")
    wheels, sources = (
        list(args.dist.glob("angysync-*.whl")),
        list(args.dist.glob("angysync-*.tar.gz")),
    )
    if not wheels or not sources:
        raise SystemExit("Build a wheel and source distribution first.")
    for path in wheels:
        with zipfile.ZipFile(path) as wheel:
            verify(wheel.namelist(), path.name)
    for path in sources:
        with tarfile.open(path) as source:
            verify([m.name for m in source if m.isfile()], path.name, strip_root=True)


if __name__ == "__main__":
    main()
