import json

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


def _locations(p):
    """Locations-JSON van Get-DlpCompliancePolicy: lijst van {Workload, Location, Inclusions: [{Identity}]}."""
    out = []
    for item in _as_list(p.get("Locations")):
        try:
            v = json.loads(item) if isinstance(item, str) else item
        except ValueError:
            continue
        out.extend(v if isinstance(v, list) else [v])
    return [x for x in out if isinstance(x, dict)]


def _loc_all(entry):
    return any(str(i.get("Identity") or i.get("Name")) == "All" for i in entry.get("Inclusions") or [])


def _dlp(raw):
    rows = []
    for p in raw.list("ipps.dlpPolicies"):
        locs = _locations(p)
        fields = {k: [x for x in _as_list(p.get(k)) if x] for k in
                  ("ExchangeLocation", "SharePointLocation", "OneDriveLocation", "TeamsLocation")}
        workloads = sorted({l.get("Workload") for l in locs if l.get("Workload")})
        # Locatie gedefinieerd: via het eigen veld, of (oudere runs zonder die velden) via de Locations-JSON
        core = [k for k, v in fields.items() if v] or [w for w in workloads if w in ("Exchange", "SharePoint", "OneDriveForBusiness", "Teams")]
        teams_all = "All" in fields["TeamsLocation"] or any(l.get("Workload") == "Teams" and _loc_all(l) for l in locs)
        planes = [x for x in _as_list(p.get("EnforcementPlanes")) if x]
        inclusions = [x for x in _as_list(p.get("LocationInclusions")) if x]
        copilot_locs = [l for l in locs if str(l.get("Location") or "").lower().startswith("copilot")]
        copilot = any("copilotexperiences" in str(x).lower() for x in planes) or bool(copilot_locs)
        copilot_all = any("all" == str(x).lower() or '"All"' in str(x) for x in inclusions) or any(_loc_all(l) for l in copilot_locs)
        rows.append({"Name": p.get("Name"), "Mode": p.get("Mode"), "Workload": p.get("Workload"),
                     "locaties": core, "teams": "teams" in str(p.get("Workload") or "").lower(), "teamsAll": teams_all,
                     "TeamsLocationException": [x for x in _as_list(p.get("TeamsLocationException")) if x],
                     "copilot": copilot, "copilotAll": copilot_all,
                     "LocationExclusions": [x for x in _as_list(p.get("LocationExclusions")) if x]})
    return rows


def _enforced(r):
    return r["Mode"] == "Enable"


@check("3.2.1")
def dlp_enabled(raw):
    rows = _dlp(raw)
    good = [r["Name"] for r in rows if _enforced(r) and r["locaties"]]
    expected = "Minstens één DLP-beleid met Mode = Enable en een locatie Exchange, SharePoint, OneDrive of Teams"
    if good:
        return passed(f"Afgedwongen DLP-beleid: {', '.join(good)}", expected=expected, actual=good, evidence={"policies": rows})
    return failed("Geen DLP-beleid met Mode = Enable voor Exchange, SharePoint, OneDrive of Teams", expected=expected,
                  actual=rows, evidence={"policies": rows})


@check("3.2.2")
def dlp_teams(raw):
    rows = _dlp(raw)
    good = [r for r in rows if _enforced(r) and r["teams"] and r["teamsAll"]]
    expected = "DLP-beleid met workload Teams, Mode = Enable en TeamsLocation = All (uitzonderingen alleen indien toegestaan)"
    if good:
        exc = [x for r in good for x in r["TeamsLocationException"]]
        note = f"; {len(exc)} uitzondering(en): beoordeel of die toegestaan zijn" if exc else ""
        return passed(f"DLP voor Teams: {', '.join(r['Name'] for r in good)}{note}", expected=expected,
                      actual=[r["Name"] for r in good], evidence={"policies": rows})
    return failed("Geen DLP-beleid voor Teams met Mode = Enable en TeamsLocation = All", expected=expected, actual=rows,
                  evidence={"policies": rows})


@check("3.2.3")
def dlp_copilot(raw):
    rows = _dlp(raw)
    good = [r for r in rows if _enforced(r) and r["copilot"] and r["copilotAll"]]
    expected = "DLP-beleid voor Microsoft 365 Copilot (EnforcementPlanes CopilotExperiences), Mode = Enable, LocationInclusions = All"
    if good:
        exc = [x for r in good for x in r["LocationExclusions"]]
        note = f"; {len(exc)} uitzondering(en): beoordeel of die toegestaan zijn" if exc else ""
        return passed(f"DLP voor Copilot: {', '.join(r['Name'] for r in good)}{note}", expected=expected,
                      actual=[r["Name"] for r in good], evidence={"policies": rows})
    return failed("Geen DLP-beleid voor Copilot met Mode = Enable en alle accounts", expected=expected,
                  actual=rows, evidence={"policies": rows})


@check("3.3.1")
def sensitivity_labels(raw):
    pols = raw.list("ipps.labelPolicies")
    has_type = any("Type" in p for p in pols)
    rows = [{"Name": p.get("Name"), "Type": p.get("Type", "niet opgehaald"), "Labels": p.get("Labels") or [],
             "ExchangeLocation": p.get("ExchangeLocation") or []} for p in pols]
    good = [r["Name"] for r in rows if (r["Type"] == "PublishedSensitivityLabel" if has_type else r["Labels"])]
    expected = "Minstens één gepubliceerd gevoeligheidslabelbeleid (Type = PublishedSensitivityLabel)"
    if good:
        return passed(f"Gepubliceerd labelbeleid: {', '.join(good)}; beoordeel of de locaties passen bij de organisatie",
                      expected=expected, actual=good, evidence={"policies": rows})
    return failed("Geen gepubliceerd gevoeligheidslabelbeleid", expected=expected, actual=rows, evidence={"policies": rows})
