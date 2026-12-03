import json
import re

from ..rawdata import MissingDataset
from ..model import failed, not_applicable, passed
from . import check

GLOBAL_ADMIN = "62e90394-69f5-4237-9190-012177145e10"


def _role_members(raw, template_id=None):
    for role in raw.list("graph.privilegedRoleMembers"):
        if template_id and role.get("roleTemplateId") != template_id:
            continue
        for m in role.get("members") or []:
            yield role, m


@check("1.1.1")
def admin_accounts_cloud_only(raw):
    synced = []
    for role, m in _role_members(raw):
        if m.get("@odata.type", "#microsoft.graph.user") != "#microsoft.graph.user":
            continue
        if m.get("onPremisesSyncEnabled"):
            synced.append({"user": m.get("userPrincipalName"), "role": role.get("roleDisplayName")})
    expected = "Geen enkel lid van een bevoorrechte rol is vanuit on-premises AD gesynchroniseerd"
    if synced:
        return failed(f"{len(synced)} beheertoewijzing(en) aan gesynchroniseerde accounts",
                      expected=expected, actual=synced, evidence={"syncedAdmins": synced})
    return passed("Alle beheeraccounts zijn cloud-only", expected=expected, actual=[])


@check("1.1.3")
def global_admin_count(raw):
    admins = sorted({m.get("userPrincipalName") or m.get("id") for _, m in _role_members(raw, GLOBAL_ADMIN)
                     if m.get("@odata.type", "#microsoft.graph.user") == "#microsoft.graph.user"})
    n = len(admins)
    ev = {"globalAdmins": admins, "count": n}
    expected = "2 t/m 4 Global Administrators"
    if 2 <= n <= 4:
        return passed(f"{n} Global Administrators", expected=expected, actual=n, evidence=ev)
    return failed(f"{n} Global Administrator(s)", expected=expected, actual=n, evidence=ev)


@check("1.2.2")
def shared_mailbox_signin_blocked(raw):
    shared = raw.list("exo.sharedMailboxes")
    if not shared:
        return not_applicable("Geen gedeelde mailboxen aanwezig")
    users = {u["id"]: u for u in raw.list("graph.users")}
    enabled = []
    for mb in shared:
        u = users.get(mb.get("ExternalDirectoryObjectId"))
        if u is not None and u.get("accountEnabled"):
            enabled.append(mb.get("UserPrincipalName") or mb.get("PrimarySmtpAddress"))
    ev = {"sharedMailboxCount": len(shared), "signInEnabled": enabled}
    expected = "accountEnabled = false voor alle gedeelde mailboxen"
    if enabled:
        return failed(f"{len(enabled)} van {len(shared)} gedeelde mailboxen kunnen zich aanmelden",
                      expected=expected, actual=enabled, evidence=ev)
    return passed(f"Aanmelden geblokkeerd voor alle {len(shared)} gedeelde mailboxen",
                  expected=expected, actual=[], evidence=ev)


NEVER_EXPIRE = 2147483647


@check("1.3.1")
def password_never_expires(raw):
    rows = [{"domain": d["id"], "passwordValidityPeriodInDays": d.get("passwordValidityPeriodInDays")}
            for d in raw.list("graph.domains") if d.get("isVerified")]
    bad = [r for r in rows if r["passwordValidityPeriodInDays"] != NEVER_EXPIRE]
    expected = f"passwordValidityPeriodInDays = {NEVER_EXPIRE} (nooit verlopen) voor alle domeinen"
    if bad:
        return failed(f"Wachtwoorden verlopen op {len(bad)} domein(en)", expected=expected, actual=bad,
                      evidence={"domains": rows})
    return passed("Wachtwoorden verlopen niet", expected=expected, actual=rows, evidence={"domains": rows})


@check("1.3.6")
def customer_lockbox(raw):
    org = raw.get("exo.organizationConfig")
    val = org.get("CustomerLockBoxEnabled")
    ev = {"CustomerLockBoxEnabled": val}
    if val is True:
        return passed("Customer Lockbox staat aan", expected="CustomerLockBoxEnabled = True", actual=val, evidence=ev)
    return failed("Customer Lockbox staat uit", expected="CustomerLockBoxEnabled = True", actual=val, evidence=ev)


@check("1.1.4")
def admin_license_footprint(raw):
    skus = {s.get("skuId"): s.get("skuPartNumber") for s in raw.list("graph.subscribedSkus")}
    rows = []
    seen = set()
    for role, m in _role_members(raw):
        if m.get("@odata.type", "#microsoft.graph.user") != "#microsoft.graph.user" or m.get("id") in seen:
            continue
        seen.add(m.get("id"))
        names = [skus.get(l.get("skuId"), l.get("skuId")) for l in (m.get("assignedLicenses") or [])]
        heavy = [n for n in names if not str(n).upper().startswith("AAD_PREMIUM")]
        rows.append({"user": m.get("userPrincipalName"), "licenses": names, "notAllowed": heavy})
    bad = [r for r in rows if r["notAllowed"]]
    expected = "Beheeraccounts hebben geen licentie of alleen Entra ID P1/P2"
    if bad:
        return failed(f"{len(bad)} beheeraccount(s) met productiviteitslicentie", expected=expected, actual=bad,
                      evidence={"admins": rows})
    return passed(f"Geen productiviteitslicenties op {len(rows)} beheeraccount(s)", expected=expected, actual=rows,
                  evidence={"admins": rows})


@check("1.2.1")
def public_groups(raw):
    groups = raw.list("graph.groups")
    public = sorted(g.get("displayName") for g in groups if (g.get("visibility") or "").lower() == "public")
    ev = {"m365Groups": len(groups), "publicGroups": public}
    expected = "Geen openbare Microsoft 365-groepen, tenzij aantoonbaar goedgekeurd"
    if public:
        return failed(f"{len(public)} openbare groep(en); controleer of deze goedgekeurd zijn", expected=expected,
                      actual=public, evidence=ev)
    return passed(f"Geen openbare groepen ({len(groups)} groepen)", expected=expected, actual=[], evidence=ev)


@check("1.3.2")
def idle_session_timeout(raw):
    """Idle session timeout (M365 admin center) = activityBasedTimeoutPolicy, plus een CA-beleid met
    'app enforced restrictions' voor Exchange/SharePoint zodat het alleen voor onbeheerde apparaten geldt.
    Zonder activityBasedTimeoutPolicies-dataset (oudere runs) valt de check terug op de SharePoint-instelling."""
    expected = ("Idle session timeout (M365 admin center) ingeschakeld, maximaal 3 uur, en een ingeschakeld "
                "CA-beleid met 'Use app enforced restrictions' voor Office 365 / Exchange / SharePoint")
    try:
        policies = raw.list("graph.activityBasedTimeoutPolicies")
    except MissingDataset:
        return _idle_from_sharepoint(raw, expected)
    timeouts = []
    for p in policies:
        for d in p.get("definition") or []:
            try:
                apps = (json.loads(d).get("ActivityBasedTimeoutPolicy") or {}).get("ApplicationPolicies") or []
            except (TypeError, ValueError):
                continue
            for a in apps:
                secs = _timespan_seconds(a.get("WebSessionIdleTimeout"))
                timeouts.append({"policy": p.get("displayName"), "applicationId": a.get("ApplicationId"),
                                 "webSessionIdleTimeout": a.get("WebSessionIdleTimeout"), "seconds": secs})
    ca = [{"name": p.get("displayName"), "state": p.get("state"),
           "apps": ((p.get("conditions") or {}).get("applications") or {}).get("includeApplications") or []}
          for p in raw.list("graph.conditionalAccessPolicies")
          if (((p.get("sessionControls") or {}).get("applicationEnforcedRestrictions") or {}).get("isEnabled"))]
    ca_ok = [c for c in ca if c["state"] == "enabled" and
             set(c["apps"]) & {"Office365", "All", "00000002-0000-0ff1-ce00-000000000000", "00000003-0000-0ff1-ce00-000000000000"}]
    ev = {"timeouts": timeouts, "appEnforcedRestrictionPolicies": ca}
    ok_timeouts = [t for t in timeouts if t["seconds"] and t["seconds"] <= 10800]
    if not timeouts:
        return failed("Idle session timeout staat uit (geen activityBasedTimeoutPolicy)", expected=expected,
                      actual=ev, evidence=ev)
    if not ok_timeouts:
        longest = max(timeouts, key=lambda t: t["seconds"] or 0)
        return failed(f"Idle session timeout langer dan 3 uur ({longest['webSessionIdleTimeout']})", expected=expected,
                      actual=ev, evidence=ev)
    t = min(ok_timeouts, key=lambda t: t["seconds"])
    if not ca_ok:
        return failed(f"Idle session timeout {t['webSessionIdleTimeout']}, maar geen ingeschakeld CA-beleid met "
                      "'app enforced restrictions' voor Office 365 / Exchange / SharePoint", expected=expected,
                      actual=ev, evidence=ev)
    return passed(f"Idle session timeout {t['webSessionIdleTimeout']}; CA-beleid: {', '.join(c['name'] for c in ca_ok)}",
                  expected=expected, actual=ev, evidence=ev)


def _timespan_seconds(value) -> int | None:
    """'03:00:00' of '1.00:00:00' (dagen.uren:minuten:seconden) naar seconden."""
    m = re.fullmatch(r"(?:(\d+)\.)?(\d+):(\d+):(\d+)", str(value or "").strip())
    if not m:
        return None
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + se


def _idle_from_sharepoint(raw, expected):
    idle = raw.get("graph.sharepointSettings").get("idleSessionSignOut") or {}
    ev = {"idleSessionSignOut": idle}
    secs = idle.get("signOutAfterInSeconds") or 0
    if idle.get("isEnabled") and 0 < secs <= 10800:
        return passed(f"Idle session timeout na {secs // 60} minuten (controleer ook het bijbehorende CA-beleid)",
                      expected=expected, actual=idle, evidence=ev)
    return failed("Idle session timeout uit of langer dan 3 uur", expected=expected, actual=idle, evidence=ev)


@check("1.3.3")
def calendar_external_sharing(raw):
    pols = [{"Identity": p.get("Identity"), "Enabled": p.get("Enabled"), "Default": p.get("Default"),
             "Domains": p.get("Domains") or []} for p in raw.list("exo.sharingPolicies")]
    bad = [p for p in pols if p["Enabled"] and any(str(d).split(":")[0] in ("*", "Anonymous") for d in p["Domains"])]
    expected = "Geen ingeschakeld deelbeleid dat agenda's met alle domeinen of anoniem deelt"
    if bad:
        return failed(f"Agenda's kunnen extern gedeeld worden via {len(bad)} deelbeleid(sregel)s", expected=expected,
                      actual=bad, evidence={"policies": pols})
    return passed("Extern delen van agenda's is niet beschikbaar", expected=expected, actual=pols, evidence={"policies": pols})


@check("1.3.4")
def user_owned_apps(raw):
    s = (raw.get("graph.adminAppsAndServices") or {}).get("settings") or {}
    ev = {"isOfficeStoreEnabled": s.get("isOfficeStoreEnabled"), "isAppAndServicesTrialEnabled": s.get("isAppAndServicesTrialEnabled")}
    expected = "isOfficeStoreEnabled = false en isAppAndServicesTrialEnabled = false"
    if ev["isOfficeStoreEnabled"] is False and ev["isAppAndServicesTrialEnabled"] is False:
        return passed("Gebruikers kunnen geen apps installeren of proefversies starten", expected=expected, actual=ev, evidence=ev)
    return failed("Gebruikers kunnen zelf apps installeren of proefversies starten", expected=expected, actual=ev, evidence=ev)


@check("1.3.5")
def forms_phishing(raw):
    s = (raw.get("graph.adminForms") or {}).get("settings") or {}
    val = s.get("isInOrgFormsPhishingScanEnabled")
    ev = {"isInOrgFormsPhishingScanEnabled": val}
    if val is True:
        return passed("Phishingbescherming voor Forms staat aan", expected="isInOrgFormsPhishingScanEnabled = true", actual=val, evidence=ev)
    return failed("Phishingbescherming voor Forms staat uit", expected="isInOrgFormsPhishingScanEnabled = true", actual=val, evidence=ev)


@check("1.3.9")
def bookings_restricted(raw):
    org = raw.get("exo.organizationConfig")
    pols = [{"Identity": p.get("Identity"), "IsDefault": p.get("IsDefault"),
             "BookingsMailboxCreationEnabled": p.get("BookingsMailboxCreationEnabled")} for p in raw.list("exo.owaMailboxPolicies")]
    ev = {"BookingsEnabled": org.get("BookingsEnabled"), "owaPolicies": pols}
    expected = "Bookings uit, of gedeelde Bookings-pagina's alleen via een apart OWA-beleid voor geselecteerde gebruikers"
    if org.get("BookingsEnabled") is False:
        return passed("Bookings staat organisatiebreed uit", expected=expected, actual=ev, evidence=ev)
    default = next((p for p in pols if p["IsDefault"]), None)
    if default and default["BookingsMailboxCreationEnabled"] is False:
        return passed("Gedeelde Bookings-pagina's zijn beperkt tot geselecteerde gebruikers", expected=expected, actual=ev, evidence=ev)
    return failed("Alle gebruikers kunnen gedeelde Bookings-pagina's maken", expected=expected, actual=ev, evidence=ev)


@check("1.3.7")
def third_party_storage_restricted(raw):
    """Microsoft 365 on the web: 'Let users open files stored in third-party storage services'. De instelling
    schakelt de service principal met appId c1f33bc0-bdb4-4248-ba9b-096807ddb43e uit; bestaat die niet, dan staat
    de optie (standaard) aan."""
    sps = raw.list("graph.thirdPartyStorage")
    ev = {"servicePrincipals": [{"displayName": s.get("displayName"), "accountEnabled": s.get("accountEnabled")} for s in sps]}
    expected = "Service principal c1f33bc0-bdb4-4248-ba9b-096807ddb43e bestaat met accountEnabled = false"
    if not sps:
        return failed("Opslag bij derden staat aan (standaardinstelling, service principal ontbreekt)",
                      expected=expected, actual="geen service principal", evidence=ev)
    if all(s.get("accountEnabled") is False for s in sps):
        return passed("Opslag bij derden in Microsoft 365 op het web is uitgeschakeld", expected=expected,
                      actual="accountEnabled = false", evidence=ev)
    return failed("Opslag bij derden in Microsoft 365 op het web staat aan", expected=expected,
                  actual="accountEnabled = true", evidence=ev)
