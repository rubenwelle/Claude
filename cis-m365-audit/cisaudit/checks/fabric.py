"""Fabric / Power BI-tenantinstellingen (9.1.x). Normen en titels staan in catalog/parameters.yaml."""
from ..model import failed, passed
from ..params import param
from . import check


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
