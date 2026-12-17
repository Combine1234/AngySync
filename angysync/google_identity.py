"""Google Identity Services configuration and verification of signed ID tokens."""

import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import jwt
from fastapi import HTTPException, Request
from pydantic import SecretStr

from .paths import public_text
from .store import digest, session_cookie

_CERTS = "https://www.googleapis.com/oauth2/v3/certs"
_ISSUERS = ("accounts.google.com", "https://accounts.google.com")
_CLIENT = re.compile(r"[0-9]+(?:-[A-Za-z0-9_-]+)?\.apps\.googleusercontent\.com")
_UNAVAILABLE = "Google sign-in is temporarily unavailable. Try again later."
_INVALID = "Google could not verify your sign-in. Please try again."


def _valid_origin(value: str, *, local: bool) -> bool:
    parsed = urlsplit(value)
    return bool(
        parsed.hostname
        and re.fullmatch(r"[a-z0-9.:-]+", parsed.hostname)
        and parsed.username is None
        and parsed.password is None
        and value == f"{parsed.scheme}://{parsed.netloc.lower()}"
        and not parsed.netloc.endswith(":")
        and (parsed.port is None or parsed.port > 0)
        and (
            parsed.scheme == "https"
            or (
                local
                and parsed.scheme == "http"
                and parsed.hostname in ("localhost", "127.0.0.1", "::1")
            )
        )
    )


@dataclass(frozen=True)
class GoogleConfig:
    origin: str
    client_id: str

    @classmethod
    def load(cls, root: Path, requested: str | None = None):
        # Read the small, private operator file on demand so enabling or disabling
        # the button never requires restarting an active collaboration session.
        try:
            with (root / "google.json").open(encoding="utf-8-sig") as stream:
                data = json.loads(stream.read(4097))
            if not isinstance(data, dict) or set(data) - {"additional_origins"} != {
                "origin",
                "client_id",
            }:
                return None
            origin, client_id = data["origin"], data["client_id"]
            aliases = data.get("additional_origins", [])
            if not isinstance(aliases, list) or not isinstance(client_id, str):
                return None
            origins = [origin, *aliases]
            if not (
                all(isinstance(v, str) and _valid_origin(v, local=not aliases) for v in origins)
                and len(set(origins)) == len(origins)
                and (requested is None or requested in origins)
                and _CLIENT.fullmatch(client_id)
                and len(client_id) <= 256
            ):
                return None
            # The nonce and cookie stay bound to the requesting, approved origin.
            return cls(requested or origin, client_id)
        except (OSError, ValueError, RecursionError):
            return None


def configuration(request: Request) -> GoogleConfig | None:
    scheme = "https" if session_cookie(request).startswith("__Host-") else "http"
    origin = f"{scheme}://{request.headers.get('host', '').lower()}"
    return GoogleConfig.load(request.app.state.store.root, origin)


def _fetch_keys() -> tuple[dict, int]:
    # Only Google's fixed JWKS endpoint is contacted. No user data leaves this server.
    response = httpx.get(_CERTS, timeout=5, follow_redirects=False, trust_env=False)
    response.raise_for_status()
    match = re.search(r"\bmax-age=(\d+)", response.headers.get("cache-control", ""), re.I)
    lifetime = int(match[1]) if match else 300
    age = int(response.headers.get("age", "0"))
    return response.json(), max(0, min(lifetime - age, 86400))


class GoogleKeys:
    """One cache per provider. Refresh on rotation without fetching on each attempt."""

    def __init__(self):
        self._lock = threading.Lock()
        self._keys = {}
        self._expires = self._refresh_after = 0.0

    def get(self, kid: str):
        with self._lock:
            now = time.monotonic()
            if now < self._expires and kid in self._keys:
                return self._keys[kid]
            if now >= self._refresh_after:
                self._refresh_after = now + 30
                try:
                    data, lifetime = _fetch_keys()
                    keys = {
                        item["kid"]: jwt.PyJWK.from_dict(item).key
                        for item in data["keys"]
                        if item.get("alg") == "RS256"
                        and item.get("kty") == "RSA"
                        and item.get("use") == "sig"
                    }
                    if not keys:
                        raise ValueError("Empty key set")
                except (
                    httpx.HTTPError,
                    jwt.PyJWTError,
                    ValueError,
                    KeyError,
                    TypeError,
                    AttributeError,
                ) as exc:
                    raise HTTPException(503, _UNAVAILABLE) from exc
                self._keys = keys
                self._expires = now + lifetime
                self._refresh_after = min(self._refresh_after, self._expires)
            elif now >= self._expires:
                raise HTTPException(503, _UNAVAILABLE)
            if kid not in self._keys:
                raise HTTPException(403, _INVALID)
            return self._keys[kid]


@dataclass(frozen=True)
class GoogleIdentity:
    subject: str
    email_hint: str
    given_name: str | None


def _given_name(value) -> str | None:
    # This is a public display label. Never derive it from a private email address.
    if isinstance(value, str) and len(value) <= 64 and "@" not in value:
        try:
            return public_text(value)
        except ValueError:
            pass
    return None


def verify(keys: GoogleKeys, credential: SecretStr, client_id: str, nonce: str) -> GoogleIdentity:
    """Use the issuer's stable subject, never a name or email, for membership lookup."""
    token = credential.get_secret_value()
    try:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if header.get("alg") != "RS256" or not isinstance(kid, str) or not 1 <= len(kid) <= 256:
            raise ValueError("Invalid signing algorithm or key ID")
        claims = jwt.decode(
            token,
            keys.get(kid),
            algorithms=["RS256"],
            audience=client_id,
            issuer=_ISSUERS,
            options={
                "require": ["iss", "sub", "aud", "exp", "iat", "nonce"],
                "strict_aud": True,
            },
        )
        subject, email = claims["sub"], claims.get("email")
        if not (
            claims["nonce"] == nonce
            and claims.get("azp", client_id) == client_id
            and claims.get("email_verified") is True
            and isinstance(subject, str)
            and 1 <= len(subject) <= 255
            and subject.isascii()
            and isinstance(email, str)
            and len(email) <= 320
            and re.fullmatch(r"[^@\s]+@[^@\s]+", email)
        ):
            raise ValueError("Invalid identity")
    except (jwt.PyJWTError, ValueError, TypeError, OverflowError) as exc:
        raise HTTPException(403, _INVALID) from exc
    # Only a masked reminder is needed on the private account screen.
    local, domain = email.split("@")
    return GoogleIdentity(
        digest("google/" + subject),
        f"{local[0]}•••@{domain}",
        _given_name(claims.get("given_name")),
    )
