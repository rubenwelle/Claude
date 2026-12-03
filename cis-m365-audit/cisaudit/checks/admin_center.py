import json
import re

from ..rawdata import MissingDataset
from ..model import failed, not_applicable, passed
from . import check

GLOBAL_ADMIN = "62e90394-69f5-4237-9190-012177145e10"


# Bekende licenties (voor oude runs waarin graph.subscribedSkus leeg was)
KNOWN_SKUS = {
    "078d2b04-f1bd-4111-bbd4-b4b1b354cef4": "AAD_PREMIUM",
    "84a661c4-e949-4bd2-a560-ed7766fcaf2b": "AAD_PREMIUM_P2",
    "a403ebcc-fae0-4ca2-8c8c-7a907fd6c235": "POWER_BI_STANDARD",
    "f30db892-07e9-47e9-837c-80727f46fd3d": "FLOW_FREE",
    "05e9a617-0261-4cee-bb44-138d3ef5d965": "SPE_E3",
    "06ebc4ee-1bb5-47dd-8120-11324bc54e06": "SPE_E5",
    "6fd2c87f-b296-42f0-b197-1e91e994b900": "ENTERPRISEPACK",
    "c7df2760-2c81-4ef7-b578-5b5392b571df": "ENTERPRISEPREMIUM",
    "f245ecc8-75af-4f8e-b61f-27d8114de5f3": "O365_BUSINESS_PREMIUM",
    "cbdc14ab-d96c-4c30-b9f4-6ada7cdc1d46": "SPB",
    "3b555118-da6a-4418-894f-7df1e2096870": "O365_BUSINESS_ESSENTIALS",
    "4b9405b0-7788-4568-add1-99614e613b69": "EXCHANGESTANDARD",
    "18181a46-0d4e-45cd-891e-60aabd171b4e": "STANDARDPACK",
    "4b585984-651b-448a-9e53-3b10f069cf7f": "DESKLESSPACK",
}


def _is_admin_role(role):
    """CIS-audit 1.1.1/1.1.4: rollen met 'Administrator' in de naam, plus Global Reader."""
    name = role.get("roleDisplayName") or ""
    return "administrator" in name.lower() or name == "Global Reader"


def _role_members(raw, template_id=None):
    for role in raw.list("graph.privilegedRoleMembers"):
        if template_id and role.get("roleTemplateId") != template_id:
            continue
        if not template_id and not _is_admin_role(role):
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
    # CIS: directe GA-leden plus de gebruikers in groepen die de GA-rol hebben, uniek geteld
    try:
        group_members = {g.get("groupId"): g.get("members") or [] for g in raw.list("graph.roleGroupMembers")}
    except MissingDataset:
        group_members = None  # oudere run zonder deze dataset
    admins, groups = set(), []
    for _, m in _role_members(raw, GLOBAL_ADMIN):
        kind = m.get("@odata.type", "#microsoft.graph.user")
        if kind == "#microsoft.graph.user":
            admins.add(m.get("userPrincipalName") or m.get("id"))
        elif kind == "#microsoft.graph.group":
            groups.append(m.get("displayName") or m.get("id"))
            for gm in (group_members or {}).get(m.get("id"), []):
                if gm.get("@odata.type", "#microsoft.graph.user") == "#microsoft.graph.user":
                    admins.add(gm.get("userPrincipalName") or gm.get("id"))
    admins = sorted(admins)
    n = len(admins)
    ev = {"globalAdmins": admins, "count": n, "groupsWithGlobalAdminRole": groups}
    if groups and group_members is None:
        ev["let op"] = "groepsleden niet opgehaald in deze run (collector ouder dan 0.5.0)"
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
    skus = {**KNOWN_SKUS, **{s.get("skuId"): s.get("skuPartNumber") for s in raw.list("graph.subscribedSkus") if s.get("skuId")}}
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
                "CA-beleid met 'Use app enforced restrictions', alleen app Office 365 en alleen client-app Browser")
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
            for a in apps[:1]:  # CIS-script: ApplicationPolicies[0]
                secs = _timespan_seconds(a.get("WebSessionIdleTimeout"))
                timeouts.append({"policy": p.get("displayName"), "applicationId": a.get("ApplicationId"),
                                 "webSessionIdleTimeout": a.get("WebSessionIdleTimeout"), "seconds": secs})
    ca = [{"name": p.get("displayName"), "state": p.get("state"),
           "apps": ((p.get("conditions") or {}).get("applications") or {}).get("includeApplications") or [],
           "clientAppTypes": (p.get("conditions") or {}).get("clientAppTypes") or []}
          for p in raw.list("graph.conditionalAccessPolicies")
          if (((p.get("sessionControls") or {}).get("applicationEnforcedRestrictions") or {}).get("isEnabled"))]
    # CIS-script: precies één app 'Office365', precies één client-app 'browser', ingeschakeld
    ca_ok = [c for c in ca if c["state"] == "enabled" and c["apps"] == ["Office365"] and c["clientAppTypes"] == ["browser"]]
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
                      "'app enforced restrictions' voor alleen Office 365 en alleen Browser", expected=expected,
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
    # CIS: 'Default Sharing Policy' moet uit staan (Org settings > Calendar: niet extern delen)
    pols = [{"Identity": p.get("Identity"), "Enabled": p.get("Enabled"), "Default": p.get("Default"),
             "Domains": p.get("Domains") or []} for p in raw.list("exo.sharingPolicies")]
    default = next((p for p in pols if p["Identity"] == "Default Sharing Policy"), None) or \
        next((p for p in pols if p["Default"]), None)
    expected = "'Default Sharing Policy': Enabled = False"
    if default is None:
        return failed("'Default Sharing Policy' niet gevonden", expected=expected, actual=pols, evidence={"policies": pols})
    if default["Enabled"] is False:
        return passed("Extern delen van agenda's staat uit", expected=expected, actual=default, evidence={"policies": pols})
    return failed("Agenda's kunnen extern gedeeld worden (Default Sharing Policy staat aan)", expected=expected,
                  actual=default, evidence={"policies": pols})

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
    expected = "BookingsMailboxCreationEnabled = False in OwaMailboxPolicy-Default, of BookingsEnabled = False (organisatie)"
    if org.get("BookingsEnabled") is False:
        return passed("Bookings staat organisatiebreed uit", expected=expected, actual=ev, evidence=ev)
    default = next((p for p in pols if p["Identity"] == "OwaMailboxPolicy-Default"), None) or \
        next((p for p in pols if p["IsDefault"]), None)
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
