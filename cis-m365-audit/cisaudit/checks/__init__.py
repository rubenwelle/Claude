"""Registry van checks. Een check is een functie (RawData) -> CheckResult,
gekoppeld aan een CIS-control-id met de @check-decorator."""
from __future__ import annotations

from typing import Callable

from ..model import CheckResult
from ..rawdata import RawData

CheckFn = Callable[[RawData], CheckResult]
REGISTRY: dict[str, CheckFn] = {}


def check(control_id: str):
    def deco(fn: CheckFn) -> CheckFn:
        if control_id in REGISTRY:
            raise ValueError(f"Check voor {control_id} is dubbel geregistreerd")
        REGISTRY[control_id] = fn
        return fn

    return deco


ACTIVE_SKU = {"enabled", "warning"}
ACTIVE_PLAN = {"success", "pendingprovisioning", "pendingactivation"}


def licence_skus(raw: RawData) -> list[dict] | None:
    """De licenties uit graph.subscribedSkus, alleen als ze sluitend zijn (collector >= 0.5.1 legt
    servicePlans vast). Anders None, zonder de dataset als bron te registreren."""
    from ..rawdata import MissingDataset
    try:
        data = raw.envelope("graph.subscribedSkus").get("data")
    except MissingDataset:
        return None
    skus = [s for s in (data if isinstance(data, list) else [data]) if isinstance(s, dict) and s.get("skuId")]
    if not skus or not all("servicePlans" in s for s in skus):
        return None
    return raw.list("graph.subscribedSkus")  # nu pas als bron (bewijs) vastleggen


def active_plans(skus: list[dict], match: Callable[[str], bool]) -> list[str]:
    """Actieve serviceplannen (SKU Enabled/Warning met enabled units > 0, plan geprovisioned) die aan match voldoen."""
    out = []
    for s in skus:
        enabled = (s.get("prepaidUnits") or {}).get("enabled")
        if (s.get("capabilityStatus") or "").lower() not in ACTIVE_SKU or (enabled is not None and enabled <= 0):
            continue
        for p in s.get("servicePlans") or []:
            name = p.get("servicePlanName") or ""
            if match(name) and (p.get("provisioningStatus") or "").lower() in ACTIVE_PLAN:
                out.append(f"{s.get('skuPartNumber')}: {name}")
    return out


def licence_evidence(skus: list[dict], match: Callable[[str], bool], label: str) -> dict:
    return {"licenties": [{"skuPartNumber": s.get("skuPartNumber"), "capabilityStatus": s.get("capabilityStatus"),
                           "enabledUnits": (s.get("prepaidUnits") or {}).get("enabled"),
                           label: [p.get("servicePlanName") for p in s.get("servicePlans") or []
                                   if match(p.get("servicePlanName") or "")]} for s in skus]}


def mail_domains(raw: RawData) -> list[str]:
    """Geverifieerde domeinen met e-mail, zonder de door Microsoft beheerde *.onmicrosoft.com."""
    out = []
    for d in raw.list("graph.domains"):
        if not d.get("isVerified"):
            continue
        if "Email" not in (d.get("supportedServices") or []):
            continue
        if d["id"].lower().endswith(".onmicrosoft.com"):
            continue
        out.append(d["id"].lower())
    return sorted(out)


def setting_check(raw, dataset: str, settings: dict, ok_summary: str, fail_summary: str, policy: str | None = None):
    """Generieke check: één object (of het beleid met Identity == policy) moet voor elke
    instelling de verwachte waarde hebben. settings = {veld: verwachte waarde of functie(waarde) -> bool}."""
    from ..model import failed, passed
    if policy:
        obj = next((p for p in raw.list(dataset) if p.get("Identity") in (policy, f"Tag:{policy}")), None)
        if obj is None:
            return failed(f"Beleid '{policy}' niet gevonden", expected=policy, actual=None)
    else:
        obj = raw.get(dataset)
        if isinstance(obj, list):
            obj = obj[0] if obj else {}
    actual, bad = {}, []
    for field, want in settings.items():
        val = obj.get(field)
        actual[field] = val
        ok = want(val) if callable(want) else val == want
        if not ok:
            bad.append(field)
    expected = ", ".join(f"{k} = {getattr(v, 'label', v)}" for k, v in settings.items())
    ev = {"object": obj.get("Identity") or dataset, **actual}
    if bad:
        return failed(f"{fail_summary} ({', '.join(f'{b} = {actual[b]}' for b in bad)})", expected=expected, actual=actual, evidence=ev)
    return passed(ok_summary, expected=expected, actual=actual, evidence=ev)


def labelled(label: str, fn):
    fn.label = label
    return fn


# Importeren registreert de checks
from . import admin_center, defender, purview, intune, entra, exchange, sharepoint, teams, conditional_access, pim, fabric  # noqa: E402,F401
