"""Privileged Identity Management en toegangsbeoordelingen (5.3.x)."""
from ..model import failed, passed
from ..params import param
from . import check
from .entra import ADMIN_ROLES

GLOBAL_ADMIN = "62e90394-69f5-4237-9190-012177145e10"
PRA = "e8611ab8-c189-46e8-94e1-60213ab1f814"


@check("5.3.1")
def pim_used(raw):
    permanent = []
    for a in raw.list("graph.roleAssignmentScheduleInstances"):
        if a.get("roleDefinitionId") not in ADMIN_ROLES or a.get("assignmentType") != "Assigned" or a.get("endDateTime"):
            continue
        pr = a.get("principal") or {}
        permanent.append({"role": ADMIN_ROLES[a["roleDefinitionId"]], "principal": pr.get("userPrincipalName") or pr.get("displayName") or a.get("principalId")})
    eligible = len([e for e in raw.list("graph.roleEligibilitySchedules") if e.get("roleDefinitionId") in ADMIN_ROLES])
    ga = [p for p in permanent if p["role"] == "Global Administrator"]
    other = [p for p in permanent if p["role"] != "Global Administrator"]
    mx = param("max_permanent_global_admins")
    ev = {"permanentAssignments": permanent, "eligibleAssignments": eligible}
    expected = f"Bevoorrechte rollen via PIM (eligible); permanent alleen maximaal {mx} break-glass Global Administrators"
    if other or len(ga) > mx or eligible == 0:
        return failed(f"{len(permanent)} permanente toewijzing(en) van bevoorrechte rollen, {eligible} via PIM",
                      expected=expected, actual=ev, evidence=ev)
    return passed(f"Beheerrollen via PIM ({eligible} eligible); {len(ga)} permanente GA (break-glass?)",
                  expected=expected, actual=ev, evidence=ev)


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
def ga_activation_approval(raw):
    return _approval(raw, GLOBAL_ADMIN, "Global Administrator")


@check("5.3.5")
def pra_activation_approval(raw):
    return _approval(raw, PRA, "Privileged Role Administrator")


def _reviews(raw, predicate):
    rows = []
    for d in raw.list("graph.accessReviews"):
        scope = str(d.get("scope") or "") + str(d.get("instanceEnumerationScope") or "")
        rec = ((d.get("settings") or {}).get("recurrence") or {}).get("pattern")
        rows.append({"displayName": d.get("displayName"), "status": d.get("status"), "recurring": bool(rec),
                     "autoApply": (d.get("settings") or {}).get("autoApplyDecisionsEnabled"), "match": predicate(scope.lower())})
    return rows


@check("5.3.2")
def guest_access_reviews(raw):
    rows = _reviews(raw, lambda s: "guest" in s)
    good = [r["displayName"] for r in rows if r["match"] and r["recurring"] and r["status"] not in ("Completed",)]
    expected = "Actieve, terugkerende toegangsbeoordeling voor gastgebruikers"
    if good:
        return passed(f"Toegangsbeoordeling voor gasten: {', '.join(good)}", expected=expected, actual=good, evidence={"reviews": rows})
    return failed("Geen terugkerende toegangsbeoordeling voor gasten", expected=expected, actual=rows, evidence={"reviews": rows})


@check("5.3.3")
def role_access_reviews(raw):
    rows = _reviews(raw, lambda s: "roledefinition" in s or "roleassignmentscheduleinstances" in s or "roleeligibility" in s)
    good = [r["displayName"] for r in rows if r["match"] and r["recurring"] and r["status"] not in ("Completed",)]
    expected = "Actieve, terugkerende toegangsbeoordeling voor bevoorrechte rollen"
    if good:
        return passed(f"Toegangsbeoordeling voor rollen: {', '.join(good)}", expected=expected, actual=good, evidence={"reviews": rows})
    return failed("Geen terugkerende toegangsbeoordeling voor bevoorrechte rollen", expected=expected, actual=rows, evidence={"reviews": rows})
