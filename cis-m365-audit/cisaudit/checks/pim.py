"""Privileged Identity Management en toegangsbeoordelingen (5.3.x)."""
import datetime as _dt
import re

from ..model import failed, passed
from ..params import param
from ..rawdata import MissingDataset
from . import check
from .entra import ADMIN_ROLES

NO_P2 = ("Geen Entra ID P2- of ID Governance-licentie aanwezig; "
         "PIM/access reviews zijn niet beschikbaar en niet ingericht")
ACTIVE_SKU = {"enabled", "warning"}
ACTIVE_PLAN = {"success", "pendingprovisioning", "pendingactivation"}


def _p2_plans(sku: dict) -> list[str]:
    return [p.get("servicePlanName") for p in sku.get("servicePlans") or []
            if (p.get("servicePlanName") or "").upper() == "AAD_PREMIUM_P2"
            or "GOVERNANCE" in (p.get("servicePlanName") or "").upper()]


def _no_p2_licence(raw):
    """Stelt uit graph.subscribedSkus vast of er GEEN actief plan Entra ID P2 / ID Governance is.
    Geeft een FAIL-resultaat terug als dat zeker is, anders None (dan loopt de check gewoon door).
    Oudere runs zonder servicePlans zijn niet sluitend en veranderen dus niets."""
    try:
        data = raw.envelope("graph.subscribedSkus").get("data")
    except MissingDataset:
        return None
    skus = [s for s in (data if isinstance(data, list) else [data]) if isinstance(s, dict) and s.get("skuId")]
    if not skus or not all("servicePlans" in s for s in skus):
        return None
    skus = raw.list("graph.subscribedSkus")  # nu pas als bron (bewijs) vastleggen
    active = []
    for s in skus:
        enabled = ((s.get("prepaidUnits") or {}).get("enabled"))
        sku_on = (s.get("capabilityStatus") or "").lower() in ACTIVE_SKU and (enabled is None or enabled > 0)
        for p in s.get("servicePlans") or []:
            if p.get("servicePlanName") in _p2_plans(s) and sku_on \
                    and (p.get("provisioningStatus") or "").lower() in ACTIVE_PLAN:
                active.append(f"{s.get('skuPartNumber')}: {p.get('servicePlanName')}")
    if active:
        return None
    ev = {"licenties": [{"skuPartNumber": s.get("skuPartNumber"), "capabilityStatus": s.get("capabilityStatus"),
                         "enabledUnits": (s.get("prepaidUnits") or {}).get("enabled"),
                         "p2OfGovernancePlannen": _p2_plans(s)} for s in skus]}
    return failed(NO_P2, expected="Actief plan AAD_PREMIUM_P2 of ID Governance (enabled units > 0)",
                  actual="Geen", evidence=ev)


def _requires_p2(fn):
    def wrapper(raw):
        return _no_p2_licence(raw) or fn(raw)
    wrapper.__name__, wrapper.__doc__ = fn.__name__, fn.__doc__
    return wrapper


GLOBAL_ADMIN = "62e90394-69f5-4237-9190-012177145e10"
PRA = "e8611ab8-c189-46e8-94e1-60213ab1f814"


@check("5.3.1")
@_requires_p2
def privileged_assignments_activated(raw):
    """CIS: voor elke actieve toewijzing van een bevoorrechte rol (isPrivileged): gebruikers en groepen
    assignmentType = Activated (Assigned alleen voor maximaal 2 break-glass Global Administrators);
    service principals assignmentType = Assigned met een endDateTime."""
    try:
        defs = {d.get("id"): d.get("displayName") for d in raw.list("graph.privilegedRoleDefinitions")}
        defs.update({d.get("templateId"): d.get("displayName") for d in raw.list("graph.privilegedRoleDefinitions") if d.get("templateId")})
        source = "isPrivileged-roldefinities"
    except MissingDataset:
        defs, source = dict(ADMIN_ROLES), "vaste lijst (privileged-roldefinities niet opgehaald; collector ouder dan 0.5.0)"
    violations, permanent_ga = [], []
    for a in raw.list("graph.roleAssignmentScheduleInstances"):
        role = defs.get(a.get("roleDefinitionId"))
        if role is None:
            continue
        pr = a.get("principal") or {}
        kind = (pr.get("@odata.type") or "#microsoft.graph.user").split(".")[-1]
        who = pr.get("userPrincipalName") or pr.get("displayName") or a.get("principalId")
        row = {"role": role, "principal": who, "type": kind, "assignmentType": a.get("assignmentType"),
               "endDateTime": a.get("endDateTime")}
        if kind == "servicePrincipal":
            if a.get("assignmentType") != "Assigned" or not a.get("endDateTime"):
                violations.append({**row, "probleem": "service principal zonder einddatum"})
        elif a.get("assignmentType") != "Activated":
            if a.get("roleDefinitionId") == GLOBAL_ADMIN and kind == "user":
                permanent_ga.append(row)
            else:
                violations.append({**row, "probleem": "permanent toegewezen (niet via PIM geactiveerd)"})
    mx = param("max_permanent_global_admins")
    if len(permanent_ga) > mx:
        violations += [{**r, "probleem": f"meer dan {mx} permanente Global Administrators"} for r in permanent_ga]
    ev = {"bron": source, "violations": violations, "permanentGlobalAdmins": permanent_ga}
    expected = (f"Bevoorrechte rollen: gebruikers/groepen alleen Activated (PIM); permanent alleen maximaal {mx} break-glass "
                "Global Administrators; service principals Assigned met einddatum")
    if violations:
        return failed(f"{len(violations)} toewijzing(en) van bevoorrechte rollen voldoen niet", expected=expected,
                      actual=violations[:25], evidence=ev)
    names = ", ".join(r["principal"] for r in permanent_ga)
    note = f"; {len(permanent_ga)} permanente Global Administrator(s) ({names}): bevestig dat dit de goedgekeurde break-glass-accounts zijn" if permanent_ga else ""
    return passed(f"Bevoorrechte rollen worden via PIM geactiveerd{note}", expected=expected, actual=ev, evidence=ev)


def _approval(raw, role_id, label):
    pol = next((p for p in raw.list("graph.pimRolePolicies") if p.get("roleDefinitionId") == role_id), None)
    rules = (pol or {}).get("rules") or []
    rule = next((r for r in rules if r.get("id") == "Approval_EndUser_Assignment"), {})
    setting = rule.get("setting") or {}
    approvers = [a for st in (setting.get("approvalStages") or []) for a in (st.get("primaryApprovers") or [])]
    ev = {"isApprovalRequired": setting.get("isApprovalRequired"), "approvers": len(approvers)}
    expected = f"Goedkeuring vereist voor activeren van {label}, minimaal 1 goedkeurder"
    if setting.get("isApprovalRequired") and approvers:
        return passed(f"Activeren van {label} vereist goedkeuring ({len(approvers)} goedkeurder(s))", expected=expected, actual=ev, evidence=ev)
    return failed(f"Activeren van {label} vereist geen goedkeuring", expected=expected, actual=ev, evidence=ev)


@check("5.3.4")
@_requires_p2
def ga_activation_approval(raw):
    return _approval(raw, GLOBAL_ADMIN, "Global Administrator")


@check("5.3.5")
@_requires_p2
def pra_activation_approval(raw):
    return _approval(raw, PRA, "Privileged Role Administrator")


def _review_settings(d, default_decision):
    st = d.get("settings") or {}
    rec = st.get("recurrence") or {}
    problems = []
    if ((rec.get("pattern") or {}).get("type")) not in ("absoluteMonthly", "weekly"):
        problems.append(f"frequentie {((rec.get('pattern') or {}).get('type'))}")
    if not d.get("reviewers"):
        problems.append("geen reviewers")
    for k in ("mailNotificationsEnabled", "reminderNotificationsEnabled", "justificationRequiredOnApproval",
              "autoApplyDecisionsEnabled"):
        if st.get(k) is not True:
            problems.append(f"{k} uit")
    if (st.get("instanceDurationInDays") or 999) > 14:
        problems.append(f"duur {st.get('instanceDurationInDays')} dagen")
    if st.get("defaultDecision") != default_decision:
        problems.append(f"defaultDecision {st.get('defaultDecision')}")
    return st, rec, problems


def _scope_text(d, key):
    sc = d.get("scope") or {}
    parts = [sc.get("query") or ""] + [x.get("query") or "" for x in sc.get(key) or []]
    return " ".join(parts)


@check("5.3.2")
@_requires_p2
def guest_access_reviews(raw):
    rows = []
    for d in raw.list("graph.accessReviews"):
        text = _scope_text(d, "resourceScopes")
        if not re.search(r"userType eq 'Guest'", text, re.I):
            continue
        st, rec, problems = _review_settings(d, "Deny")
        if (rec.get("range") or {}).get("type") != "noEnd":
            problems.append("einde ingesteld")
        rows.append({"displayName": d.get("displayName"), "problemen": problems})
    good = [r["displayName"] for r in rows if not r["problemen"]]
    expected = ("Toegangsbeoordeling voor gasten: maandelijks of vaker, reviewers, meldingen en herinneringen aan, reden "
                "verplicht, max. 14 dagen, automatisch toepassen, bij geen reactie toegang verwijderen, geen einddatum")
    if good:
        return passed(f"Toegangsbeoordeling voor gasten: {', '.join(good)}", expected=expected, actual=good, evidence={"reviews": rows})
    return failed("Geen toegangsbeoordeling voor gasten die aan alle CIS-voorwaarden voldoet", expected=expected, actual=rows,
                  evidence={"reviews": rows})


REVIEW_ROLES = {
    "62e90394-69f5-4237-9190-012177145e10": "Global Administrator",
    "e8611ab8-c189-46e8-94e1-60213ab1f814": "Privileged Role Administrator",
    "29232cdf-9323-42fd-ade2-1d097af3e4de": "Exchange Administrator",
    "f28a1f50-f6e7-4571-818b-6a12f2af6b6c": "SharePoint Administrator",
    "69091246-20e8-4a56-aa4d-066075b2a7a8": "Teams Administrator",
    "194ae4cb-b126-40b2-bd5b-6091b380977d": "Security Administrator",
}


@check("5.3.3")
@_requires_p2
def role_access_reviews(raw):
    now = _dt.date.today().isoformat()
    covered, rows = set(), []
    for d in raw.list("graph.accessReviews"):
        text = _scope_text(d, "resourceScopes")
        if "/directory/roleDefinitions/" not in text:
            continue
        roles = {rid for rid in REVIEW_ROLES if rid in text}
        if not roles:
            continue
        st, rec, problems = _review_settings(d, "None")
        principals = _scope_text(d, "principalScopes")
        if "/v1.0/users" not in principals or "/v1.0/groups" not in principals:
            problems.append("niet voor eligible en actieve toewijzingen (users en groups)")
        start = str((rec.get("range") or {}).get("startDate") or "")
        if not start or start > now:
            problems.append(f"startdatum {start or 'leeg'}")
        rows.append({"displayName": d.get("displayName"), "roles": sorted(REVIEW_ROLES[r] for r in roles), "problemen": problems})
        if not problems:
            covered |= roles
    missing = sorted(REVIEW_ROLES[r] for r in set(REVIEW_ROLES) - covered)
    expected = ("Voor elk van de 6 rollen (GA, PRA, Exchange, SharePoint, Teams, Security Administrator) een toegangsbeoordeling: "
                "eligible en actief, maandelijks of vaker, reviewers, meldingen en herinneringen, reden verplicht, max. 14 dagen, "
                "automatisch toepassen, bij geen reactie geen wijziging")
    ev = {"reviews": rows, "rolesWithoutValidReview": missing}
    if missing:
        return failed(f"Geen geldige toegangsbeoordeling voor: {', '.join(missing)}", expected=expected, actual=rows, evidence=ev)
    return passed("Alle 6 bevoorrechte rollen hebben een geldige toegangsbeoordeling", expected=expected, actual=rows, evidence=ev)
