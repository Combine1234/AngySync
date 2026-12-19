"""Keep sharing decisions at the client boundary as well as on the provider."""

import re

from .paths import public_text

# This check is intentionally conservative. Withhold the whole submission rather
# than trying to keep a possibly sensitive suffix from a multi-line credential.
_PRIVATE = re.compile(
    r"^\s*\[private\]|(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqps?)://[^\s]+@"
    # Common first-person disclosures do not always use a colon or equals sign.
    r"|\b(?:my|our)[ \t]+(?:login|password|passphrase|api[ _-]?key|access[ _-]?token)"
    r"[ \t]+(?:is|was)[ \t]+\S"
    r"|รหัสผ่าน"
    r"(?:ของฉัน|ของผม|ของเรา)?[ \t]*คือ[ \t]*\S"
    # A snake_case identifier such as agent_cannot_publish_a_draft is not a key.
    r"|(?:angy|join|internal|agent|pair|session|device)_"
    r"(?!(?-i:[a-z]{1,15}(?:_[a-z]{1,15}){2,})(?![a-z0-9_-]))[a-z0-9_-]{24,}"
    # Words such as task-management-system contain "sk-".
    r"|(?<![a-z0-9])sk-[a-z0-9_-]{12,}"
    r"|(?:gh[pousr]_|github_pat_|AIza|xox[baprs]-|AKIA)[a-z0-9_-]{12,}"
    # Skip a plain word after the scheme, as in "basic functionality".
    r"|(?:bearer|basic)[ \t]+"
    r"(?!(?-i:[A-Za-z][a-z]{0,15}(?:['-][a-z]+)*)[.,;:!?)\"'`]*(?:\s|$))[a-z0-9+/=._~-]{8,}"
    r"|-{5}BEGIN [^\n]*PRIVATE KEY"
    r"|https?://[^/\s]+:[^/\s]+@"
    r"|(?:sk|rk|pk)_(?:live|test)_[a-z0-9]{8,}"
    r"|eyJ[a-z0-9_-]{10,}\.[a-z0-9_-]{8,}\.[a-z0-9_-]{8,}",
    re.I,
)
# Every value assigned to one of these names is private unless _is_code recognizes it.
_ASSIGNMENT = re.compile(
    r"(?:(?<![a-z0-9])(?P<name>password|passwd|passphrase|secret|token|credential|"
    r"(?:access|private|secret|api)[_-]?key(?:[_-]?id)?)\b[\"']?\s*[:=]"
    r"|\b(?P<label>password|passphrase|secret|api[-_ ]?key|token|authorization|cookie|"
    r"private[-_ ]?key|รหัสผ่าน)\b.{0,4}[:=])\s*(?=\S)",
    re.I,
)
_BLOCK = re.compile(r"\s*(?:async|case|class|def|elif|except|for|if|while|with)\b")
_WORD = r"(?:str|int|bytes|bool|string|number|boolean|SecretStr|SecretBytes|None|null|undefined|[Tt]rue|[Ff]alse)"
_TYPE = re.compile(rf"{_WORD}(?:\s*\|\s*{_WORD})*(?=\s*(?:$|[,;:=)\]}}\n]))")
_PLACEHOLDER = re.compile(r"\$?\{[A-Za-z_][\w.\[\]'\"()]*\}")
_IDENTIFIER = r"[A-Za-z_$][\w$]*(?:\??\.[A-Za-z_$][\w$]*)*"
_CALL = re.compile(rf"(?:(?:await|new)\s+)?{_IDENTIFIER}[(\[]")
_ATTRIBUTE = re.compile(
    r"(?:(?:self|this|args|options)\.[A-Za-z_]\w*"
    r"|[A-Za-z_]\w*(?:\.\w+)*\.\w*(?:password|passphrase|secret|token|credential|key|cookie)\w*)"
    r"(?![\w-])"
)
_NO_LITERAL = re.compile(r"[rbfu]{0,2}([\"'`])(?:(?:Bearer|Basic) )?\1(?!\1)", re.I)
# Field names, codecs and short labels may appear in an expression. Other text may not.
_LOOKUP = re.compile(
    r"\[\s*([\"'])[\w.-]{1,64}\1\s*\]"
    r"|\b(?:get|getenv|getItem|header|pop)\(\s*([\"'])[\w.-]{1,64}\2"
    r"|([\"'])(?:[a-z]{0,6}|utf-?8|(?:Bearer|Basic) )\3"
    r"|\bissue\(([\"'])(?:session|internal)\4\)"
)
# A generated password can resemble a call. Source has no word right after a bracket.
_UNLIKELY = re.compile(r"[)\]]\w|[#$%@^~\\]|[\"'`]")
_LONGEST = 2000
WITHHELD = "[Sensitive text withheld]"


def _expression(text: str) -> str | None:
    """One complete expression. An open bracket or quote could hide a literal."""
    closing = []
    quote = None
    skip = False
    for i, char in enumerate(text[:_LONGEST]):
        if skip:
            skip = False
        elif quote:
            skip = char == "\\"
            if char == quote:
                quote = None
        elif char in "\"'`":
            quote = char
        elif char in "([{":
            closing.append({"(": ")", "[": "]", "{": "}"}[char])
        elif char in ")]}":
            if not closing:
                return text[:i]
            if closing.pop() != char:
                return None
        elif char in ",;\n" and not closing:
            return text[:i]
    return None if closing or quote or len(text) > _LONGEST else text


def _is_code(value: str, name: str) -> bool:
    """Recognize a type, call or reference. Anything unclear stays private."""
    if placeholder := _PLACEHOLDER.match(value):
        rest = value[placeholder.end() :]
        return not rest or rest[0].isspace() or rest[0] in "'\",;)]}"
    if name == name.upper():
        return False  # NAME=value is how environment files hold real credentials.
    value = value.lstrip("=>").lstrip()
    if kind := _TYPE.match(value):
        rest = value[kind.end() :].lstrip(" \t")
        return not rest.startswith("=") or _is_code(rest[1:].lstrip(), name)
    known = (
        _CALL.match(value)
        or _ATTRIBUTE.match(value)
        or _NO_LITERAL.match(value)
        or re.match(re.escape(name) + r"(?=\s*(?:$|[,;)\]}\n]))", value)
    )
    expression = _expression(value) if known else None
    if not expression or _UNLIKELY.search(_LOOKUP.sub("", expression)):
        return False
    # Calls and lookups must consume the value. A suffix after a closed
    # bracket can be arbitrary credential text rather than source.
    return not _CALL.match(value) or expression.rstrip().endswith((")", "]"))


# Only for source drafts. Consume an entire credential input expression with no
# fallback value, or a schema validator containing a constrained character class.
_INPUT = re.compile(
    r"""(?P<wrap>\(\s*)?(?:os\.(?:environ\.get|getenv)\((["'])[A-Z][A-Z0-9_]{0,63}\2\)\s+or\s+)?"""
    r"""getpass\.getpass\((["'])[A-Za-z -]{1,48}:[ ]?\3\)(?:\.strip\(\))?"""
    r"""(?(wrap)\s*\))[ \t]*(?=\r?\n|$)"""
)
_VALIDATOR = re.compile(
    r"""(?:str[ \t]*=[ \t]*)?(?:re\.compile\(|Field\(pattern=)r(["'])\^?"""
    r"""(?:(?:[a-z]{1,12}|\(\?:[a-z]{1,12}(?:\|[a-z]{1,12}){1,15}\))_)?"""
    r"""\[[A-Za-z0-9_-]{2,32}\]\{[1-9][0-9]{0,3}\}\$?\1\)[ \t]*(?=\r?\n|$)"""
)


def _source_reference(text, match, value):
    if source := _INPUT.match(value) or _VALIDATOR.match(value):
        return source.end()
    before = text[match.start() - 1 : match.start()]
    if before in ('"', "'") and match[0].rstrip().endswith(before + ":"):
        # A mapping containing a bare variable, never a quoted value.
        if ref := re.match(r"(?:secret|password|token|credential),[ \t]*(?=[}\r\n]|$)", value):
            return ref.end()
    if before in ("#", "?", "&") and match[0].endswith("="):
        # An empty URL parameter concatenated with a field reference.
        ref = re.match(rf"""["'][ \t]*\+[ \t]*({_IDENTIFIER})(?=[),;\r\n]|$)""", value)
        if ref and ref[1].endswith(".token"):
            return ref.end()
    return 0


def _assigns_secret(text: str, *, source=False) -> bool:
    position = 0
    while match := _ASSIGNMENT.search(text, position):
        position = match.end()  # A chained assignment starts inside this value.
        start = match.start()
        if "\n" in match[0] and match[0].rstrip().endswith(":"):
            if _BLOCK.match(text, text.rfind("\n", 0, start) + 1):
                continue  # A block header is followed by a statement, not a literal.
        # Bound each step. A minified file can hold thousands of names on one line.
        prefix = re.search(r"[\w-]*$", text[max(0, start - 64) : start])[0]
        value = text[position : position + _LONGEST + 1]
        name = prefix + (match["name"] or match["label"])
        if source and (length := _source_reference(text, match, value)):
            position += length
            continue
        if value.startswith("=") and _BLOCK.match(text, text.rfind("\n", 0, start) + 1):
            # A Python assignment expression can end a condition with a colon.
            value = value.partition("\n")[0].rstrip().removesuffix(":")
        # A printed label followed by a field lookup contains no literal value.
        # Keep withholding a label followed by a quoted credential.
        if match[0].rstrip().endswith(":") and re.match(
            rf"""["'],[ \t]*{_IDENTIFIER}\[(["']){re.escape(name)}\1\](?:\s*[,)]|$)""",
            value,
        ):
            continue
        if not _is_code(value, name):
            return True
    return False


def shared_text(text: str, limit: int = 6000, *, source=False) -> str:
    if _PRIVATE.search(text) or _assigns_secret(text, source=source):
        return WITHHELD
    value = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "  ").strip()
    public_text(value.replace("\n", " "))
    return value if len(value) <= limit else value[: limit - 1] + "…"


def prompt_text(text: str) -> str:
    """Keep pasted code blocks out of prompt sharing without blocking Markdown drafts."""
    if re.search(r"(?m)^\s*(?:```|~~~)", text):
        return WITHHELD
    return shared_text(text)
