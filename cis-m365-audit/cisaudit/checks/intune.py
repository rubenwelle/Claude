from ..model import MANUAL, CheckResult, failed, passed
from . import check


@check("4.1")
def no_policy_not_compliant(raw):
    s = raw.get("graph.intuneSettings") or {}
    val = s.get("secureByDefault")
    ev = {"secureByDefault": val}
    expected = "secureByDefault = true (apparaten zonder compliancebeleid zijn niet-compliant)"
    if val is True:
        return passed("Apparaten zonder compliancebeleid gelden als niet-compliant", expected=expected, actual=val, evidence=ev)
    return failed("Apparaten zonder compliancebeleid gelden als compliant", expected=expected, actual=val, evidence=ev)


PLATFORMS = ["windowsRestriction", "iosRestriction", "androidForWorkRestriction", "macOSRestriction", "androidRestriction"]


@check("4.2")
def personal_enrollment_blocked(raw):
    # CIS: beta deviceEnrollmentConfigurations, id bevat 'DefaultPlatformRestrictions', priority 0; per platform
    # personalDeviceEnrollmentBlocked = true (platformBlocked = true telt ook)
    cfg = next((c for c in raw.list("graph.enrollmentRestrictions")
                if "DefaultPlatformRestrictions" in (c.get("id") or "") and (c.get("priority") or 0) == 0), None)
    expected = "Standaard platformbeperking: persoonlijke apparaten geblokkeerd (of platform geblokkeerd) voor Windows, iOS, Android Enterprise (werkprofiel), macOS en Android"
    if cfg is None:
        return failed("Standaard platformbeperking (DefaultPlatformRestrictions) niet gevonden", expected=expected, actual=None)
    rows = {}
    for pl in PLATFORMS:
        r = cfg.get(pl)
        rows[pl] = "niet opgehaald" if r is None else bool(r.get("personalDeviceEnrollmentBlocked") or r.get("platformBlocked"))
    ev = {"defaultRestrictions": rows}
    open_ = [k for k, v in rows.items() if v is False]
    missing = [k for k, v in rows.items() if v == "niet opgehaald"]
    if open_:
        return failed(f"Privéapparaten kunnen zich inschrijven op: {', '.join(open_)}", expected=expected, actual=rows, evidence=ev)
    if missing:
        return CheckResult(MANUAL, f"Overige platformen in orde; niet opgehaald (oudere collector gebruikte de v1.0-API): "
                           f"{', '.join(missing)}. Controleer handmatig of draai collector 0.5.0.", expected=expected,
                           actual=rows, evidence=ev)
    return passed("Inschrijven van privéapparaten is voor alle platformen geblokkeerd", expected=expected, actual=rows, evidence=ev)
