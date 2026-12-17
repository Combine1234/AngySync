"""Keep sharing decisions at the client boundary as well as on the provider."""

import re

from .paths import public_text

# This check is intentionally conservative. Withhold the whole submission rather
# than trying to keep a possibly sensitive suffix from a multi-line credential.
_PRIVATE = re.compile(
    r"(?:angy|join|internal|agent|pair|session|device)_[a-z0-9_-]{24,}"
    r"|(?:sk-|gh[pousr]_|github_pat_|AIza|xox[baprs]-|AKIA)[a-z0-9_-]{12,}"
    r"|(?:bearer|basic)\s+\S{8,}|-----BEGIN [^\n]*PRIVATE KEY"
    r"|https?://[^/\s]+:[^/\s]+@"
    r"|(?:sk|rk|pk)_(?:live|test)_[a-z0-9]{8,}"
    r"|(?<![a-z0-9])(?:password|passwd|passphrase|secret|token|credential|"
    r"(?:access|private|secret|api)[_-]?key(?:[_-]?id)?)\b[\"']?\s*[:=]\s*\S"
    r"|\b(?:password|passphrase|secret|api[-_ ]?key|token|authorization|cookie|private[-_ ]?key|รหัสผ่าน)\b.{0,4}[:=]\s*\S"
    r"|eyJ[a-z0-9_-]{10,}\.[a-z0-9_-]{8,}\.[a-z0-9_-]{8,}",
    re.I,
)
WITHHELD = "[Sensitive text withheld]"


def shared_text(text: str, limit: int = 6000) -> str:
    if _PRIVATE.search(text):
        return WITHHELD
    value = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "  ").strip()
    public_text(value.replace("\n", " "))
    return value if len(value) <= limit else value[: limit - 1] + "…"
