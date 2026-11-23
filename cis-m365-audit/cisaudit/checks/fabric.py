"""Fabric / Power BI-tenantinstellingen (9.1.x). Normen en titels staan in catalog/parameters.yaml."""
from ..model import failed, passed
from ..params import param
from . import check


def _find(settings, title):
    t = title.lower()
    for s in settings:
        if (s.get("title") or "").lower() == t or (s.get("settingName") or "").lower() == t.replace(" ", "").lower():
            return s
    return None


def _make(cid):
    def fn(raw):
        spec = param("fabric_settings")[cid]
        s = _find(raw.list("fabric.tenantSettings"), spec["title"])
        expect = spec["expect"]
        expected = {"restricted": "uit, of alleen aan voor specifieke beveiligingsgroepen", "disabled": "uit",
                    "enabled": "aan"}[expect]
        expected = f"'{spec['title']}': {expected}"
        if s is None:
            return failed("Instelling niet gevonden in de Fabric-API; controleer de titel in parameters.yaml",
                          expected=expected, actual=None)
        groups = [g.get("name") or g.get("graphId") for g in (s.get("enabledSecurityGroups") or [])]
        ev = {"title": s.get("title"), "settingName": s.get("settingName"), "enabled": s.get("enabled"), "securityGroups": groups}
        on = s.get("enabled") is True
        ok = {"restricted": (not on) or bool(groups), "disabled": not on, "enabled": on}[expect]
        state = "uit" if not on else ("aan voor " + ", ".join(groups) if groups else "aan voor de hele organisatie")
        if ok:
            return passed(f"{spec['title']}: {state}", expected=expected, actual=ev, evidence=ev)
        return failed(f"{spec['title']}: {state}", expected=expected, actual=ev, evidence=ev)
    fn.__name__ = f"fabric_{cid.replace('.', '_')}"
    return fn


for _i in range(1, 13):
    check(f"9.1.{_i}")(_make(f"9.1.{_i}"))
