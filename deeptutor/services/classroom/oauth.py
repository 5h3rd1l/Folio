"""Google OAuth2 (PKCE + state) for Classroom access.

Tokens and the OAuth client file live in the owner's secrets directory under
``data/system``, which the exec sandbox never mounts, so the model cannot read
them. Files are created 0600 inside a 0700 directory.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import logging
import os
from pathlib import Path
import secrets
import stat
import tempfile
import time
from typing import Any
from urllib.parse import urlencode

import httpx

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.me.readonly",
    "https://www.googleapis.com/auth/classroom.courseworkmaterials.readonly",
    "https://www.googleapis.com/auth/classroom.announcements.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]

_AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_URI = "https://oauth2.googleapis.com/token"
_LOGIN_TTL_SECONDS = 600


def classroom_private_root() -> Path:
    from deeptutor.multi_user.paths import get_owner_secrets_dir

    return get_owner_secrets_dir() / "private" / "google-classroom"


def _ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, stat.S_IRWXU)


def write_private_json(path: Path, payload: Any) -> None:
    _ensure_private_dir(path.parent)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def read_private_json(path: Path) -> Any | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warning("Unreadable Classroom file %s; ignoring it", path.name)
        return None


def parse_client_config(raw: dict[str, Any]) -> dict[str, str]:
    """Accept Google's downloaded client JSON (``installed`` or ``web``)."""
    section = raw.get("installed") or raw.get("web") or raw
    client_id = str(section.get("client_id") or "").strip()
    client_secret = str(section.get("client_secret") or "").strip()
    if not client_id.endswith(".apps.googleusercontent.com") or not client_secret:
        raise ValueError("Not a Google OAuth client file")
    return {"client_id": client_id, "client_secret": client_secret}


@dataclass
class _PendingLogin:
    verifier: str
    redirect_uri: str
    root: Path
    expires_at: float


_PENDING: dict[str, _PendingLogin] = {}


class ClassroomAuth:
    """Google tokens for one owner, stored outside the sandbox-visible tree."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.client_path = root / "client.json"
        self.tokens_path = root / "tokens.json"

    def has_client(self) -> bool:
        return read_private_json(self.client_path) is not None

    def save_client(self, raw: dict[str, Any]) -> None:
        write_private_json(self.client_path, parse_client_config(raw))

    def _client(self) -> dict[str, str]:
        client = read_private_json(self.client_path)
        if not client:
            raise FileNotFoundError("Upload your Google OAuth client file first")
        return client

    @property
    def is_authenticated(self) -> bool:
        tokens = read_private_json(self.tokens_path)
        return bool(tokens and tokens.get("refresh_token"))

    def build_auth_url(self, redirect_uri: str, *, scopes: list[str] | None = None) -> str:
        client = self._client()
        now = time.time()
        for key in [k for k, v in _PENDING.items() if v.expires_at < now]:
            _PENDING.pop(key, None)
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        _PENDING[state] = _PendingLogin(verifier, redirect_uri, self.root, now + _LOGIN_TTL_SECONDS)
        params = {
            "client_id": client["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(scopes or SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return f"{_AUTH_URI}?{urlencode(params)}"

    @staticmethod
    async def complete_login(state: str, code: str) -> None:
        """Finish a login started by build_auth_url; the state is single-use."""
        pending = _PENDING.pop(state, None)
        if pending is None or pending.expires_at < time.time():
            raise PermissionError("Sign-in link expired or was not started here")
        auth = ClassroomAuth(pending.root)
        client = auth._client()
        async with httpx.AsyncClient(timeout=30) as http:
            resp = await http.post(
                _TOKEN_URI,
                data={
                    "client_id": client["client_id"],
                    "client_secret": client["client_secret"],
                    "code": code,
                    "code_verifier": pending.verifier,
                    "grant_type": "authorization_code",
                    "redirect_uri": pending.redirect_uri,
                },
            )
        resp.raise_for_status()
        data = resp.json()
        if not data.get("refresh_token"):
            raise PermissionError("Google returned no refresh token")
        write_private_json(
            auth.tokens_path,
            {
                "access_token": data["access_token"],
                "refresh_token": data["refresh_token"],
                "expiry": time.time() + int(data.get("expires_in", 3600)),
            },
        )

    async def get_access_token(self) -> str:
        tokens = read_private_json(self.tokens_path)
        if not tokens or not tokens.get("refresh_token"):
            raise PermissionError("Not signed in to Google Classroom")
        if time.time() < float(tokens.get("expiry", 0)) - 60:
            return tokens["access_token"]
        client = self._client()
        async with httpx.AsyncClient(timeout=30) as http:
            resp = await http.post(
                _TOKEN_URI,
                data={
                    "client_id": client["client_id"],
                    "client_secret": client["client_secret"],
                    "refresh_token": tokens["refresh_token"],
                    "grant_type": "refresh_token",
                },
            )
        if resp.status_code in (400, 401):
            raise PermissionError("Google sign-in expired or was revoked")
        resp.raise_for_status()
        data = resp.json()
        tokens["access_token"] = data["access_token"]
        tokens["expiry"] = time.time() + int(data.get("expires_in", 3600))
        write_private_json(self.tokens_path, tokens)
        return tokens["access_token"]

    def sign_out(self) -> None:
        self.tokens_path.unlink(missing_ok=True)


def get_classroom_auth() -> ClassroomAuth:
    return ClassroomAuth(classroom_private_root())
