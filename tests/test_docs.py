"""Check the links readers follow from GitHub, without making network requests."""

import re
import shlex
from pathlib import Path
from urllib.parse import unquote, urlsplit

from angysync.cli import parser

ROOT = Path(__file__).resolve().parents[1]
PAGES = sorted(ROOT.glob("*.md")) + sorted((ROOT / "docs").glob("*.md"))


def headings(page):
    source = page.read_text(encoding="utf-8")
    return {
        re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
        for title in re.findall(r"^#{1,6} (.+)$", source, re.MULTILINE)
    }


def test_local_links_and_gallery():
    problems = []
    for page in PAGES:
        source = page.read_text(encoding="utf-8")
        for match in re.finditer(r'\]\(([^)\s]+)\)|(?:href|src)="([^"]+)"', source):
            link = urlsplit(match[1] or match[2])
            if link.scheme or link.netloc:
                continue
            dest = (page.parent / unquote(link.path)).resolve() if link.path else page
            if not dest.is_relative_to(ROOT) or not dest.exists():
                problems.append(f"{page.name}: missing {link.path}")
            elif link.fragment and dest.suffix == ".md" and link.fragment not in headings(dest):
                problems.append(f"{page.name}: missing {link.fragment} in {dest.name}")
            elif dest.suffix == ".png":
                with dest.open("rb") as image:
                    if image.read(8) != b"\x89PNG\r\n\x1a\n":
                        problems.append(f"{dest.name}: invalid PNG header")
    assert not problems, "\n".join(problems)


def test_quickstart_commands_match_cli():
    """Parse examples without executing commands or contacting a workspace."""
    cli = parser()
    for name in ("README.md", "docs/README.th.md", "docs/quickstart.md", "docs/connect-agents.md"):
        source = (ROOT / name).read_text(encoding="utf-8")
        for block in re.findall(r"```sh\n(.*?)\n```", source, re.DOTALL):
            for line in block.splitlines():
                if line.startswith("angysync "):
                    cli.parse_args(shlex.split(line)[1:])
