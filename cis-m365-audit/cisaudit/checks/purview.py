from ..model import failed, passed
from . import check


@check("3.1.1")
def unified_audit_log(raw):
    val = raw.get("exo.adminAuditLogConfig").get("UnifiedAuditLogIngestionEnabled")
    ev = {"UnifiedAuditLogIngestionEnabled": val}
    expected = "UnifiedAuditLogIngestionEnabled = True"
    if val is True:
        return passed("Unified audit log staat aan", expected=expected, actual=val, evidence=ev)
    return failed("Unified audit log staat uit", expected=expected, actual=val, evidence=ev)


def _as_list(v):
    # PowerShell schrijft een array met één element als losse string; list("abc") zou die in letters splitsen
    if v is None:
        return []
    return [v] if isinstance(v, str) else list(v)


def _dlp(raw):
    rows = []
    for p in raw.list("ipps.dlpPolicies"):
        where = " ".join(str(x) for x in [p.get("Workload") or ""] + _as_list(p.get("Locations")) +
                         _as_list(p.get("TeamsLocation")))
        rows.append({"Name": p.get("Name"), "Mode": p.get("Mode"), "Enabled": p.get("Enabled"), "where": where})
    return rows


def _enforced(r):
    return r["Mode"] == "Enable" and r["Enabled"] is not False


@check("3.2.1")
def dlp_enabled(raw):
    rows = _dlp(raw)
    good = [r["Name"] for r in rows if _enforced(r)]
    expected = "Minstens één afgedwongen DLP-beleid (Mode = Enable)"
    if good:
        return passed(f"{len(good)} afgedwongen DLP-beleid(sregel)s", expected=expected, actual=good, evidence={"policies": rows})
    return failed("Geen afgedwongen DLP-beleid", expected=expected, actual=rows, evidence={"policies": rows})


@check("3.2.2")
def dlp_teams(raw):
    rows = _dlp(raw)
    good = [r["Name"] for r in rows if _enforced(r) and "teams" in r["where"].lower()]
    expected = "Afgedwongen DLP-beleid met de locatie Teams"
    if good:
        return passed(f"DLP voor Teams: {', '.join(good)}", expected=expected, actual=good, evidence={"policies": rows})
    return failed("Geen afgedwongen DLP-beleid voor Teams", expected=expected, actual=rows, evidence={"policies": rows})


@check("3.2.3")
def dlp_copilot(raw):
    rows = _dlp(raw)
    good = [r["Name"] for r in rows if _enforced(r) and "copilot" in r["where"].lower()]
    expected = "Afgedwongen DLP-beleid met de locatie Microsoft 365 Copilot"
    if good:
        return passed(f"DLP voor Copilot: {', '.join(good)}", expected=expected, actual=good, evidence={"policies": rows})
    return failed("Geen afgedwongen DLP-beleid voor Copilot (N.v.t. als Copilot niet in gebruik is)", expected=expected,
                  actual=rows, evidence={"policies": rows})


@check("3.3.1")
def sensitivity_labels(raw):
    rows = [{"Name": p.get("Name"), "Enabled": p.get("Enabled"), "Labels": p.get("Labels") or [],
             "ExchangeLocation": p.get("ExchangeLocation") or []} for p in raw.list("ipps.labelPolicies")]
    good = [r["Name"] for r in rows if r["Enabled"] is not False and r["Labels"]]
    expected = "Minstens één ingeschakeld labelbeleid met gepubliceerde labels"
    if good:
        return passed(f"Gepubliceerd labelbeleid: {', '.join(good)}", expected=expected, actual=good, evidence={"policies": rows})
    return failed("Geen gepubliceerd labelbeleid", expected=expected, actual=rows, evidence={"policies": rows})
