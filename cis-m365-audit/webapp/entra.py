"""Microsoft Entra: tenant opzoeken, toestemmingslink (admin consent) en SSO voor de webapp zelf."""
from __future__ import annotations

import base64
import json
import re
import secrets
from urllib.parse import urlencode

import httpx

from .config import settings
from .security import sign, unsign

LOGIN = "https://login.microsoftonline.com"
GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def resolve_tenant_id(domain: str, client: httpx.Client | None = None) -> str:
    """Zoekt de tenant-ID op bij een domein (bijv. contoso.onmicrosoft.com) via de openbare OpenID-configuratie."""
    c = client or httpx.Client(timeout=10)
    r = c.get(f"{LOGIN}/{domain}/v2.0/.well-known/openid-configuration")
    if r.status_code != 200:
        raise ValueError(f"Tenant voor '{domain}' niet gevonden")
    m = re.search(r"/([0-9a-fA-F-]{36})/", r.json().get("token_endpoint", ""))
    if not m:
        raise ValueError(f"Tenant-ID voor '{domain}' niet te bepalen")
    return m.group(1).lower()


def consent_url(customer_id: int, tenant_id: str) -> str:
    """Link voor de beheerder van de klant: geeft in één keer admin consent voor alle rechten van de audit-app.
    Geldig 30 dagen."""
    s = settings()
    state = sign({"c": customer_id, "t": tenant_id}, 30 * 24 * 3600)
    q = urlencode({"client_id": s.app_id, "redirect_uri": s.consent_redirect, "state": state})
    return f"{LOGIN}/{tenant_id}/adminconsent?{q}"


def check_consent_callback(params: dict) -> tuple[int, str]:
    """Controleert de terugkeer na admin consent. Geeft (customer_id, tenant_id) terug of gooit ValueError."""
    if params.get("error"):
        raise ValueError(f"{params.get('error')}: {params.get('error_description', '')}".strip())
    state = unsign(params.get("state", ""))
    if not state:
        raise ValueError("Ongeldige of verlopen toestemmingslink")
    if str(params.get("admin_consent", "")).lower() != "true":
        raise ValueError("Toestemming is niet gegeven")
    if (params.get("tenant") or "").lower() != state["t"].lower():
        raise ValueError("Toestemming is gegeven in een andere tenant dan die van deze klant")
    return int(state["c"]), state["t"]


# ------------------------------------------------------------------ SSO (OpenID Connect, authorization code)
def sso_enabled() -> bool:
    s = settings()
    return "entra" in s.auth_modes and bool(s.sso_tenant_id and s.sso_client_id and s.sso_client_secret)


def sso_start() -> tuple[str, str]:
    """Geeft (redirect-URL naar Microsoft, waarde voor de state-cookie)."""
    s = settings()
    state, nonce = secrets.token_urlsafe(16), secrets.token_urlsafe(16)
    q = urlencode({"client_id": s.sso_client_id, "response_type": "code", "redirect_uri": s.sso_redirect,
                   "response_mode": "query", "scope": "openid profile email", "state": state, "nonce": nonce})
    return f"{LOGIN}/{s.sso_tenant_id}/oauth2/v2.0/authorize?{q}", sign({"s": state, "n": nonce}, 600)


def _claims(jwt: str) -> dict:
    p = jwt.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))


def sso_finish(params: dict, cookie: str | None, client: httpx.Client | None = None) -> dict:
    """Wisselt de code in voor een ID-token en controleert tenant, audience en nonce.
    Het ID-token komt rechtstreeks van Microsoft over TLS (code flow, vertrouwelijke client),
    zodat de handtekening niet apart gecontroleerd hoeft te worden (OIDC Core 3.1.3.7)."""
    s = settings()
    if params.get("error"):
        raise ValueError(params.get("error_description") or params["error"])
    st = unsign(cookie or "")
    if not st or st["s"] != params.get("state"):
        raise ValueError("Ongeldige of verlopen aanmelding, probeer opnieuw")
    c = client or httpx.Client(timeout=15)
    r = c.post(f"{LOGIN}/{s.sso_tenant_id}/oauth2/v2.0/token", data={
        "client_id": s.sso_client_id, "client_secret": s.sso_client_secret, "grant_type": "authorization_code",
        "code": params.get("code", ""), "redirect_uri": s.sso_redirect, "scope": "openid profile email"})
    if r.status_code != 200:
        raise ValueError("Aanmelding bij Microsoft mislukt")
    claims = _claims(r.json()["id_token"])
    if claims.get("tid", "").lower() != s.sso_tenant_id.lower() or claims.get("aud") != s.sso_client_id:
        raise ValueError("Token hoort niet bij deze organisatie")
    if claims.get("nonce") != st["n"]:
        raise ValueError("Ongeldige aanmelding (nonce)")
    username = (claims.get("preferred_username") or claims.get("email") or "").lower()
    if not username:
        raise ValueError("Geen gebruikersnaam in het token")
    return {"username": username, "name": claims.get("name") or username, "groups": claims.get("groups") or []}
