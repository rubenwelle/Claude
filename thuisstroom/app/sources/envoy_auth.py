"""Token-beheer voor de Enphase Envoy (IQ Gateway).

Vanaf firmware 7 wil de Envoy een JWT-token bij elke lokale API-aanvraag.
Dat token haal je met je Enphase/Enlighten-account op. Het token van een
systeemeigenaar is ongeveer een jaar geldig.

Twee manieren:
1. Zelf een token plakken in ``TS_ENVOY_TOKEN`` (via https://entrez.enphaseenergy.com).
2. E-mail en wachtwoord opgeven; dan haalt de app het token zelf op, bewaart
   het in de datamap en vernieuwt het als het bijna verloopt of geweigerd wordt.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import time
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

ENLIGHTEN_LOGIN_URL = "https://enlighten.enphaseenergy.com/login/login.json"
ENTREZ_TOKEN_URL = "https://entrez.enphaseenergy.com/tokens"
RENEW_BEFORE_SECONDS = 7 * 24 * 3600


def jwt_expiry(token: str) -> float | None:
    """Lees het ``exp``-veld uit een JWT (zonder handtekening te controleren)."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return float(json.loads(base64.urlsafe_b64decode(payload))["exp"])
    except Exception:  # noqa: BLE001 - elk afwijkend token behandelen we als 'onbekend'
        return None


def token_is_fresh(token: str | None, now: float | None = None) -> bool:
    if not token:
        return False
    exp = jwt_expiry(token)
    if exp is None:
        return True  # onbekend formaat: gewoon proberen, de Envoy zegt het wel
    return exp - (now or time.time()) > RENEW_BEFORE_SECONDS


def parse_serial_from_info(xml_text: str) -> str | None:
    """Haal het serienummer uit het antwoord van ``/info`` (XML)."""
    m = re.search(r"<sn>\s*([0-9A-Za-z]+)\s*</sn>", xml_text)
    return m.group(1) if m else None


class EnvoyTokenManager:
    def __init__(
        self,
        cache_file: Path,
        static_token: str | None = None,
        email: str | None = None,
        password: str | None = None,
        serial: str | None = None,
    ) -> None:
        self.cache_file = cache_file
        self.static_token = static_token
        self.email = email
        self.password = password
        self.serial = serial
        self._token: str | None = static_token or self._load_cache()

    @property
    def can_fetch(self) -> bool:
        return bool(self.email and self.password)

    @property
    def token(self) -> str | None:
        return self._token

    def _load_cache(self) -> str | None:
        try:
            return json.loads(self.cache_file.read_text())["token"]
        except (FileNotFoundError, KeyError, ValueError):
            return None

    def _save_cache(self, token: str) -> None:
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        self.cache_file.write_text(json.dumps({"token": token, "saved_at": time.time()}))
        try:
            self.cache_file.chmod(0o600)
        except OSError:
            pass

    async def ensure(self, envoy_client: httpx.AsyncClient) -> str | None:
        """Geef een bruikbaar token terug, en haal zo nodig een nieuw op."""
        if token_is_fresh(self._token) or not self.can_fetch:
            return self._token
        return await self.refresh(envoy_client)

    async def refresh(self, envoy_client: httpx.AsyncClient) -> str | None:
        if not self.can_fetch:
            return self._token
        serial = self.serial or await self._detect_serial(envoy_client)
        if not serial:
            raise RuntimeError(
                "Kan het serienummer van de Envoy niet bepalen; zet TS_ENVOY_SERIAL."
            )
        log.info("Nieuw Envoy-token ophalen bij Enphase voor gateway %s", serial)
        async with httpx.AsyncClient(timeout=30) as cloud:
            login = await cloud.post(
                ENLIGHTEN_LOGIN_URL,
                data={"user[email]": self.email, "user[password]": self.password},
            )
            login.raise_for_status()
            session_id = login.json().get("session_id")
            if not session_id:
                raise RuntimeError("Inloggen bij Enlighten mislukt (geen session_id).")
            resp = await cloud.post(
                ENTREZ_TOKEN_URL,
                json={"session_id": session_id, "serial": serial, "username": self.email},
            )
            resp.raise_for_status()
            token = resp.text.strip()
        self._token = token
        self._save_cache(token)
        return token

    async def _detect_serial(self, envoy_client: httpx.AsyncClient) -> str | None:
        try:
            resp = await envoy_client.get("/info")
            resp.raise_for_status()
        except httpx.HTTPError:
            return None
        self.serial = parse_serial_from_info(resp.text)
        return self.serial
