"""Instellingen via omgevingsvariabelen (zie deploy/.env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # map cis-m365-audit


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _secret(name: str) -> str:
    """Leest NAME, of het bestand in NAME_FILE (Docker secrets)."""
    path = _env(f"{name}_FILE")
    if path:
        p = Path(path)
        return p.read_text(encoding="utf-8").strip() if p.is_file() else ""
    return _env(name)


@dataclass
class Settings:
    base_url: str = field(default_factory=lambda: _env("CIS_BASE_URL", "http://localhost:8000").rstrip("/"))
    database_url: str = field(default_factory=lambda: _secret("CIS_DATABASE_URL") or f"sqlite:///{ROOT / 'data' / 'cisaudit.db'}")
    data_dir: Path = field(default_factory=lambda: Path(_env("CIS_DATA_DIR", str(ROOT / "data"))))
    # De ene (multi-tenant) app-registratie in jullie eigen tenant waarmee alle klanten worden gelezen
    app_id: str = field(default_factory=lambda: _env("CIS_APP_ID"))
    cert_path: str = field(default_factory=lambda: _env("CIS_CERT_PATH"))
    cert_password: str = field(default_factory=lambda: _secret("CIS_CERT_PASSWORD"))
    pwsh: str = field(default_factory=lambda: _env("CIS_PWSH", "pwsh"))
    # Inloggen: "local" (gebruikersnaam + wachtwoord) en/of "entra" (SSO); komma-gescheiden
    auth_modes: list[str] = field(default_factory=lambda: [m.strip() for m in _env("CIS_AUTH_MODES", "local").split(",") if m.strip()])
    sso_tenant_id: str = field(default_factory=lambda: _env("CIS_SSO_TENANT_ID"))
    sso_client_id: str = field(default_factory=lambda: _env("CIS_SSO_CLIENT_ID"))
    sso_client_secret: str = field(default_factory=lambda: _secret("CIS_SSO_CLIENT_SECRET"))
    sso_allowed_group: str = field(default_factory=lambda: _env("CIS_SSO_ALLOWED_GROUP"))  # optioneel: object-ID van een groep
    session_hours: int = field(default_factory=lambda: int(_env("CIS_SESSION_HOURS", "10")))
    secure_cookies: bool = field(default_factory=lambda: _env("CIS_BASE_URL", "http://").startswith("https://"))

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"

    @property
    def consent_redirect(self) -> str:
        return f"{self.base_url}/consent/callback"

    @property
    def sso_redirect(self) -> str:
        return f"{self.base_url}/login/entra/callback"


_settings: Settings | None = None


def settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings() -> None:
    global _settings
    _settings = None
