"""Wachtwoorden (scrypt), sessies (token in database), CSRF en ondertekende waarden."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import timedelta

from .config import settings
from .db import LoginSession, User, utcnow

COOKIE = "cis_session"
_N, _R, _P = 2**14, 8, 1
_failures: dict[str, list[float]] = {}


def hash_password(pw: str) -> str:
    if len(pw) < 12:
        raise ValueError("Wachtwoord moet minimaal 12 tekens hebben")
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(h).decode()}"


def verify_password(pw: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        _, n, r, p, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(h))
    except (ValueError, TypeError):
        return False


def too_many_failures(username: str) -> bool:
    now = time.time()
    recent = [t for t in _failures.get(username.lower(), []) if now - t < 900]
    _failures[username.lower()] = recent
    return len(recent) >= 5


def record_failure(username: str) -> None:
    _failures.setdefault(username.lower(), []).append(time.time())


def clear_failures(username: str) -> None:
    _failures.pop(username.lower(), None)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.add(LoginSession(token_hash=_hash_token(token), user_id=user.id, csrf=secrets.token_urlsafe(24),
                        expires_at=utcnow() + timedelta(hours=settings().session_hours)))
    user.last_login = utcnow()
    db.commit()
    return token


def get_session(db, token: str | None) -> LoginSession | None:
    if not token:
        return None
    s = db.get(LoginSession, _hash_token(token))
    if not s or s.expires_at < utcnow() or not s.user.active:
        return None
    return s


def delete_session(db, token: str | None) -> None:
    if token:
        s = db.get(LoginSession, _hash_token(token))
        if s:
            db.delete(s)
            db.commit()


# ------------------------------------------------------------------ ondertekende waarden (consent-state, SSO-state)
def secret_key() -> bytes:
    path = settings().data_dir / "secret.key"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return bytes.fromhex(path.read_text().strip())


def sign(data: dict, max_age_s: int) -> str:
    body = dict(data, exp=int(time.time()) + max_age_s)
    raw = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode()).decode().rstrip("=")
    mac = hmac.new(secret_key(), raw.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{raw}.{mac}"


def unsign(value: str) -> dict | None:
    try:
        raw, mac = value.rsplit(".", 1)
    except (ValueError, AttributeError):
        return None
    if not hmac.compare_digest(hmac.new(secret_key(), raw.encode(), hashlib.sha256).hexdigest()[:32], mac):
        return None
    data = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    return data if data.get("exp", 0) >= time.time() else None
