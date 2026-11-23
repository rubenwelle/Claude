from ..model import failed, passed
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


PLATFORMS = ["androidRestriction", "androidForWorkRestriction", "iosRestriction", "macOSRestriction", "windowsRestriction"]


@check("4.2")
def personal_enrollment_blocked(raw):
    cfgs = raw.list("graph.enrollmentRestrictions")
    rows = {}
    for c in cfgs:
        t = c.get("@odata.type", "")
        if t.endswith("deviceEnrollmentPlatformRestrictionsConfiguration") and c.get("priority", 0) == 0:
            for pl in PLATFORMS:
                r = c.get(pl) or {}
                rows[pl] = bool(r.get("platformBlocked") or r.get("personalDeviceEnrollmentBlocked"))
        elif t.endswith("deviceEnrollmentPlatformRestrictionConfiguration") and c.get("priority", 0) == 0:
            r = c.get("platformRestriction") or {}
            rows[c.get("platformType", "onbekend")] = bool(r.get("platformBlocked") or r.get("personalDeviceEnrollmentBlocked"))
    ev = {"defaultRestrictions": rows}
    expected = "In de standaard inschrijfbeperking is persoonlijk eigendom voor alle platformen geblokkeerd"
    if not rows:
        return failed("Standaard inschrijfbeperking niet gevonden", expected=expected, actual=ev, evidence=ev)
    open_ = [k for k, v in rows.items() if not v]
    if open_:
        return failed(f"Privéapparaten kunnen zich inschrijven op: {', '.join(open_)}", expected=expected, actual=rows, evidence=ev)
    return passed("Inschrijven van privéapparaten is voor alle platformen geblokkeerd", expected=expected, actual=rows, evidence=ev)
