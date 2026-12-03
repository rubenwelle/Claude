"""Fabric / Power BI-tenantinstellingen (9.1.x). Normen en titels staan in catalog/parameters.yaml."""
import re

from ..model import failed, not_applicable, passed
from ..params import param
from ..rawdata import MissingDataset
from . import active_plans, check, licence_evidence, licence_skus

# Serviceplannen die Power BI / Fabric geven, ook de gratis licentie (BI_AZURE_P0 / Microsoft Fabric (Free))
FABRIC_PLAN = re.compile(r"^(BI_AZURE|POWER_?BI|PBI|FABRIC)", re.I)
NO_FABRIC = ("Geen Power BI- of Fabric-licentie aanwezig (ook geen gratis licentie) en gebruikers kunnen zich "
             "niet zelf aanmelden; er is geen Fabric-omgeving in gebruik")


def _is_fabric(name: str) -> bool:
    return bool(FABRIC_PLAN.match(name))


def _no_fabric(raw):
    """N.v.t. als sluitend vaststaat dat niemand Fabric/Power BI kan gebruiken: geen actief Power BI-/Fabric-plan
    (ook niet gratis) EN zelfaanmelding voor gratis abonnementen uit (allowedToSignUpEmailBasedSubscriptions).
    Anders None: dan blijft het gedrag zoals het was."""
    try:
        pol = raw.envelope("graph.authorizationPolicy").get("data") or {}
    except MissingDataset:
        return None
    if isinstance(pol, list):
        pol = pol[0] if pol else {}
    if pol.get("allowedToSignUpEmailBasedSubscriptions") is not False:
        return None
    skus = licence_skus(raw)
    if skus is None or active_plans(skus, _is_fabric):
        return None
    raw.get("graph.authorizationPolicy")  # als bron vastleggen
    ev = licence_evidence(skus, _is_fabric, "powerBiOfFabricPlannen")
    ev["allowedToSignUpEmailBasedSubscriptions"] = False
    return not_applicable(NO_FABRIC, expected="Fabric-tenantinstellingen beoordelen als Fabric/Power BI in gebruik is",
                          actual="Geen Power BI-/Fabric-licentie, zelfaanmelding uit", evidence=ev)


def _find(settings, spec):
    name = (spec.get("settingName") or "").lower()
    for s in settings:
        if name and (s.get("settingName") or "").lower() == name:
            return s
    t = spec["title"].lower()
    return next((s for s in settings if (s.get("title") or "").lower() == t), None)


def _create_p2w(s):
    for p in s.get("properties") or []:
        if (p.get("name") or "") == "createP2w":
            return str(p.get("value")).lower() == "true"
    return None


def _make(cid):
    def fn(raw):
        na = _no_fabric(raw)
        if na:
            return na
        spec = param("fabric_settings")[cid]
        s = _find(raw.list("fabric.tenantSettings"), spec)
        expect = spec["expect"]
        expected = {"restricted": "uit, of alleen aan voor specifieke beveiligingsgroepen", "disabled": "uit",
                    "enabled": "aan",
                    "publish_to_web": "uit, of aan met createP2w = false en specifieke beveiligingsgroepen"}[expect]
        expected = f"'{spec['title']}': {expected}"
        if s is None:
            return failed("Instelling niet gevonden in de Fabric-API; controleer de titel in parameters.yaml",
                          expected=expected, actual=None)
        groups = [g.get("name") or g.get("graphId") for g in (s.get("enabledSecurityGroups") or [])]
        ev = {"title": s.get("title"), "settingName": s.get("settingName"), "enabled": s.get("enabled"), "securityGroups": groups}
        on = s.get("enabled") is True
        if expect == "publish_to_web":
            ev["createP2w"] = _create_p2w(s)
        ok = {"restricted": (not on) or bool(groups), "disabled": not on, "enabled": on,
              "publish_to_web": (not on) or (bool(groups) and ev.get("createP2w") is False)}[expect]
        state = "uit" if not on else ("aan voor " + ", ".join(groups) if groups else "aan voor de hele organisatie")
        if ok:
            return passed(f"{spec['title']}: {state}", expected=expected, actual=ev, evidence=ev)
        return failed(f"{spec['title']}: {state}", expected=expected, actual=ev, evidence=ev)
    fn.__name__ = f"fabric_{cid.replace('.', '_')}"
    return fn


for _i in range(1, 13):
    check(f"9.1.{_i}")(_make(f"9.1.{_i}"))
