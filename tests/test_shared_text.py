"""The sharing filter keeps credentials private without refusing ordinary prose and source."""

from pathlib import Path

import pytest

import angysync
from angysync.draft_rules import allowed_path, as_source
from angysync.flow_text import WITHHELD, shared_text


@pytest.mark.parametrize(
    "text",
    [
        "Fix basic functionality of the cart",
        "Explain bearer authentication, then review it",
        "Build a task-management-system",
        "Write a risk-assessment-report",
        "def login(password: str):",
        "password: str | None = None",
        "password: SecretStr = Field(min_length=15, max_length=256)",
        "token = get_token()",
        'token = issue("session")',
        "if token := request.cookies.get(session_cookie(request)):",
        'print("Private demo token:", user["token"], flush=True)',
        "token = client.binding.token",
        'token = os.environ["ANGYSYNC_TOKEN"]',
        'token = response.json()["token"]',
        "connect(password=password, user=user)",
        "if token != expected.token:",
        'password = ""',
        'url = f"/#token={person}"',
        "test_agent_cannot_end_or_publish_an_active_draft",
        "# Login with Bearer\nLEASE_SECONDS = 120",
    ],
)
def test_ordinary_prose_and_code_can_be_shared(text):
    assert shared_text(text) == text
    assert as_source(text.encode()) == text


@pytest.mark.parametrize(
    "text",
    [
        "my login is example123",
        "Our API key is a-synthetic-value",
        "รหัสผ่านของผมคือ ตัวอย่าง123",
        "token={TOKEN}example",
        "password=get_value()!123",
        'print("Private demo token:", "synthetic-value")',
        'token = issue("session", "synthetic-value")',
        "password: hunter2",
        "password: abc.def.ghi",
        'password: str = "hunter2"',
        'password = SecretStr("correcthorse")',
        'token = decode(\n    "hunter2secret"\n)',
        'token = password = "hunter2"',
        'token = os.getenv("TOKEN", "hunter2secret")',
        'if password == "hunter2":',
        "PASSWORD=abc(def",
        "API_TOKEN=abc(def)",
        "password: MyPassword123",
        "password=izZZ(XX9Rml)b#y?",
        "token: k[]L)NDnT*iSrJScqPAZA$h",
        "my password = F($Rhm>r+BX-C))",
        "Authorization: Basic dXNlcjpwYXNzd29yZA==",
        "use basic dXNlcjpwYXNzd29yZA==",
        "curl with bearer abc123def456ghi",
        "sk-" + "x" * 36,
        "key:sk-proj-" + "a1B2" * 8,
        "agent_" + "aB3-_" * 8 + "xyz",
        "agent_" + "x" * 24,
        "pair_" + "x" * 43,
        "session_" + "ab_" + "c" * 30,
        "bearer " + "x" * 20,
        "-----BEGIN RSA PRIVATE KEY-----",
    ],
)
def test_credentials_are_still_withheld(text):
    assert shared_text(text) == WITHHELD
    with pytest.raises(ValueError, match="Sensitive"):
        as_source(text.encode())


@pytest.mark.parametrize(
    "name",
    [
        "client.py",
        "google_auth.py",
        "projects.py",
        "store.py",
        "cli.py",
        "devices.py",
        "paths.py",
        "flow_text.py",
    ],
)
def test_a_draft_can_carry_source_that_handles_credentials(name):
    data = (Path(angysync.__file__).parent / name).read_bytes()
    assert as_source(data) == data.decode()


@pytest.mark.parametrize(
    "name",
    [
        "styles/design-tokens.css",
        "src/tokens.ts",
        "src/password.ts",
        "src/auth/token_store.py",
        "src/tokens/index.ts",
        "src/env.d.ts",
    ],
)
def test_source_named_after_credentials_is_allowed(name):
    assert allowed_path(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "src/credentials.json",
        "src/secrets.py",
        "config/tokens.json",
        "src/passwords.txt",
        "src/env.js",
        "config/prod.env.yaml",
        "src/id_rsa.txt",
        "secrets/index.ts",
    ],
)
def test_files_likely_to_hold_credentials_are_refused(name):
    with pytest.raises(ValueError):
        allowed_path(name)


@pytest.mark.parametrize(
    "expression",
    [
        'secret = os.getenv("MY_LOGIN") or getpass.getpass("Login key: ").strip()',
        'secret = (\n    os.environ.get("MY_PASSWORD") or getpass.getpass("Password: ")\n)',
        'secret: str = Field(pattern=r"^session_[A-Za-z0-9_-]{32}$")',
        '_CREDENTIAL = re.compile(r"(?:api|user)_[A-Za-z0-9_-]{32}")',
        '{"token": secret,\n}',
        'open_url("/#token=" + client.binding.token)',
    ],
)
def test_nonliteral_input_and_regex_forms_are_source_only(expression):
    assert as_source(expression.encode()) == expression
    assert shared_text(expression) == WITHHELD


@pytest.mark.parametrize(
    "expression",
    [
        'secret = os.getenv("MY_PASSWORD", "not-a-real-key") or getpass.getpass("Password: ")',
        'secret = getpass.getpass("Password: not-a-real-key")',
        'secret = getpass.getpass("Key: ") or "not-a-real-key"',
        'secret = getpass.getpass("Key: ")\npassword = "not-a-real-key"',
        'secret: str = Field(pattern=r"^session_[A-Za-z0-9_-]{32}$", default="not-a-real-key")',
        'secret: str = Field(pattern=r"^a-specific-literal$")',
        'secret = re.compile(r"literal-value")',
        '{"token": "secret",\n}',
        'open_url("/#token=" + "not-a-real-key")',
        'open_url("/#token=" + client.binding.token + "extra")',
        "-----BEGIN OPENSSH PRIVATE KEY-----",
    ],
)
def test_draft_declarations_never_hide_literal_defaults_or_suffixes(expression):
    with pytest.raises(ValueError, match="Sensitive"):
        as_source(expression.encode())
