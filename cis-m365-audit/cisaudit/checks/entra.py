import datetime as _dt
import json

from ..model import MANUAL, CheckResult, failed, passed
from ..rawdata import MissingDataset
from . import check

# Bevoorrechte rollen (role template id's) die door MFA-beleid gedekt moeten zijn.
ADMIN_ROLES = {
    "62e90394-69f5-4237-9190-012177145e10": "Global Administrator",
    "e8611ab8-c189-46e8-94e1-60213ab1f814": "Privileged Role Administrator",
    "7be44c8a-adaf-4e2a-84d6-ab2649e08a13": "Privileged Authentication Administrator",
    "194ae4cb-b126-40b2-bd5b-6091b380977d": "Security Administrator",
    "b1be1c3e-b65d-4f19-8427-f6fa0d97feb9": "Conditional Access Administrator",
    "29232cdf-9323-42fd-ade2-1d097af3e4de": "Exchange Administrator",
    "f28a1f50-f6e7-4571-818b-6a12f2af6b6c": "SharePoint Administrator",
    "fe930be7-5e62-47db-91af-98c3a49a38b1": "User Administrator",
    "729827e3-9c14-49f7-bb1b-9608f156bbb8": "Helpdesk Administrator",
    "c4e39bd9-1100-46d3-8c65-fb160da0071f": "Authentication Administrator",
    "9b895d92-2cd3-44c7-9d02-a6ac2d5ea5c3": "Application Administrator",
    "158c047a-c907-4556-b7ef-446551a6b5f7": "Cloud Application Administrator",
    "b0f54661-2d74-4c50-afa3-1ec803f12efe": "Billing Administrator",
}

# De 15 rollen die CIS (5.2.2.1, 5.2.2.4, 5.2.2.5) minimaal in het beheerdersbeleid verwacht
CIS_ADMIN_ROLES = {
    **ADMIN_ROLES,
    "f2ef992c-3afb-46b9-b7cf-a126ee74c451": "Global Reader",
    "966707d0-3269-4727-9be2-8c3a10f19b9d": "Password Administrator",
}



# ------------------------------------------------------------- helpers Conditional Access
def _enabled(p):
    return p.get("state") == "enabled"


def _cond(p, *path):
    cur = p.get("conditions") or {}
    for k in path:
        cur = (cur or {}).get(k)
    return cur or []


def _all_apps(p):
    return "All" in _cond(p, "applications", "includeApplications")


def _requires_mfa(p):
    # CIS: builtInControls bevat mfa OF authenticationStrength.id is ingevuld
    g = p.get("grantControls") or {}
    return "mfa" in (g.get("builtInControls") or []) or bool((g.get("authenticationStrength") or {}).get("id"))



def _narrowing_conditions(p):
    """Voorwaarden die het bereik van een beleid beperken. CIS toetst ze in 5.2.2.1/5.2.2.2 niet, maar een beleid
    dat bijvoorbeeld alleen voor Android of alleen bij aanmeldrisico geldt, moet de auditor zelf beoordelen."""
    c = p.get("conditions") or {}
    out = {}
    for k in ("signInRiskLevels", "userRiskLevels", "servicePrincipalRiskLevels"):
        if c.get(k):
            out[k] = c[k]
    plat = (c.get("platforms") or {}).get("includePlatforms")
    if plat not in (None, [], ["all"]):
        out["platforms"] = plat
    loc = (c.get("locations") or {}).get("includeLocations")
    if loc not in (None, [], ["All"]):
        out["locations"] = loc
    if (c.get("clientAppTypes") or ["all"]) != ["all"]:
        out["clientAppTypes"] = c["clientAppTypes"]
    return out


def _conditional_result(good_policies, expected, ev, ok_text):
    """PASS als minstens één passend beleid geen beperkende voorwaarden heeft; anders MANUAL met uitleg."""
    plain = [p for p in good_policies if not _narrowing_conditions(p)]
    if plain:
        return None
    detail = "; ".join(f"'{p.get('displayName')}' alleen bij {_narrowing_conditions(p)}" for p in good_policies)
    return CheckResult(MANUAL, f"{ok_text} voldoet aan de CIS-criteria, maar geldt alleen onder voorwaarden ({detail}); "
                       "beoordeel of dit alle aanmeldingen dekt", expected=expected, evidence=ev)


def _blocks(p):
    return "block" in ((p.get("grantControls") or {}).get("builtInControls") or [])


def _all_users(p):
    return "All" in _cond(p, "users", "includeUsers")


def _summary(p):
    return {
        "displayName": p.get("displayName"),
        "id": p.get("id"),
        "state": p.get("state"),
        "includeUsers": _cond(p, "users", "includeUsers"),
        "excludeUsers": _cond(p, "users", "excludeUsers"),
        "excludeGroups": _cond(p, "users", "excludeGroups"),
        "includeRoles": _cond(p, "users", "includeRoles"),
        "includeApplications": _cond(p, "applications", "includeApplications"),
        "clientAppTypes": (p.get("conditions") or {}).get("clientAppTypes"),
        "grantControls": p.get("grantControls"),
    }


@check("5.2.2.1")
def mfa_admin_roles(raw):
    # CIS: één ingeschakeld beleid met includeRoles = de beheerrollen, alle resources, MFA of authenticatiesterkte
    # 'All resources ... with no exclusions' (CIS-UI-procedure)
    pols = [p for p in raw.list("graph.conditionalAccessPolicies") if _enabled(p) and _all_apps(p) and _requires_mfa(p)
            and not _cond(p, "applications", "excludeApplications")]
    rows = []
    for p in pols:
        roles = set(_cond(p, "users", "includeRoles"))
        missing = sorted(CIS_ADMIN_ROLES[r] for r in set(CIS_ADMIN_ROLES) - roles)
        rows.append({**_summary(p), "missingRoles": missing,
                     "excludeApplications": _cond(p, "applications", "excludeApplications")})
    good = [r for r in rows if not r["missingRoles"]]
    expected = "Ingeschakeld CA-beleid: includeRoles bevat de 15 CIS-beheerrollen, alle resources zonder uitsluitingen, MFA of authenticatiesterkte"
    ev = {"candidatePolicies": rows}
    if good:
        cond = _conditional_result([p for p in pols if p.get("id") in {r["id"] for r in good}], expected, ev, "MFA-beleid voor beheerders")
        if cond:
            return cond
        excl = sorted({x for r in good for x in r["excludeUsers"] + r["excludeGroups"]})
        note = f" ({len(excl)} uitsluiting(en): moeten gedocumenteerd zijn en jaarlijks beoordeeld)" if excl else ""
        return passed(f"MFA voor beheerrollen via: {', '.join(r['displayName'] for r in good)}{note}", expected=expected,
                      actual=[r["displayName"] for r in good], evidence=ev)
    best = min((r for r in rows if len(r["missingRoles"]) < len(CIS_ADMIN_ROLES)), key=lambda r: len(r["missingRoles"]), default=None)
    detail = f"; dichtstbij: '{best['displayName']}' mist {', '.join(best['missingRoles'])}" if best else ""
    return failed(f"Geen beleid dat MFA afdwingt voor alle 15 CIS-beheerrollen{detail}", expected=expected,
                  actual=[r["displayName"] for r in rows], evidence=ev)


@check("5.2.2.2")
def mfa_all_users(raw):
    # 'All resources ... with no exclusions' (CIS-UI-procedure)
    pols = [p for p in raw.list("graph.conditionalAccessPolicies")
            if _enabled(p) and _all_apps(p) and _all_users(p) and _requires_mfa(p)
            and not _cond(p, "applications", "excludeApplications")]
    expected = "Ingeschakeld CA-beleid: alle gebruikers, alle resources zonder uitsluitingen, MFA of authenticatiesterkte"
    ev = {"matchingPolicies": [{**_summary(p), "voorwaarden": _narrowing_conditions(p)} for p in pols]}
    if pols:
        cond = _conditional_result(pols, expected, ev, "MFA-beleid voor alle gebruikers")
        if cond:
            return cond
        excl = sorted({u for p in pols for u in _cond(p, "users", "excludeUsers")} |
                      {g for p in pols for g in _cond(p, "users", "excludeGroups")})
        note = f" ({len(excl)} uitsluiting(en): moeten gedocumenteerd zijn en jaarlijks beoordeeld)" if excl else ""
        return passed(f"MFA afgedwongen voor alle gebruikers{note}", expected=expected,
                      actual=[p.get("displayName") for p in pols], evidence=ev)
    return failed("Geen ingeschakeld CA-beleid dat MFA afdwingt voor alle gebruikers", expected=expected,
                  actual=[], evidence=ev)


@check("5.2.2.3")
def block_legacy_auth(raw):
    pols = []
    for p in raw.list("graph.conditionalAccessPolicies"):
        types = set((p.get("conditions") or {}).get("clientAppTypes") or [])
        if _enabled(p) and _all_users(p) and _all_apps(p) and _blocks(p) and {"exchangeActiveSync", "other"} <= types:
            pols.append(p)
    expected = "Ingeschakeld CA-beleid dat 'exchangeActiveSync' en 'other' blokkeert voor alle gebruikers"
    ev = {"matchingPolicies": [_summary(p) for p in pols]}
    if pols:
        return passed("Legacy authenticatie wordt geblokkeerd", expected=expected,
                      actual=[p.get("displayName") for p in pols], evidence=ev)
    return failed("Geen beleid dat legacy authenticatie blokkeert", expected=expected, actual=[], evidence=ev)


@check("5.2.3.4")
def users_mfa_capable(raw):
    members = [u for u in raw.list("graph.userRegistrationDetails") if (u.get("userType") or "member").lower() == "member"]
    not_capable = sorted(u.get("userPrincipalName") for u in members if not u.get("isMfaCapable"))
    expected = "isMfaCapable = true voor alle member-gebruikers"
    ev = {"memberCount": len(members), "notMfaCapable": not_capable}
    if not_capable:
        return failed(f"{len(not_capable)} van {len(members)} gebruikers zonder MFA-methode", expected=expected,
                      actual=not_capable, evidence=ev)
    return passed(f"Alle {len(members)} gebruikers zijn MFA-capable", expected=expected, actual=[], evidence=ev)


@check("5.1.2.3")
def restrict_tenant_creation(raw):
    val = (raw.get("graph.authorizationPolicy").get("defaultUserRolePermissions") or {}).get("allowedToCreateTenants")
    ev = {"allowedToCreateTenants": val}
    expected = "allowedToCreateTenants = false"
    if val is False:
        return passed("Gebruikers kunnen geen tenants aanmaken", expected=expected, actual=val, evidence=ev)
    return failed("Gebruikers kunnen tenants aanmaken", expected=expected, actual=val, evidence=ev)


@check("5.1.5.1")
def user_consent_disabled(raw):
    grants = (raw.get("graph.authorizationPolicy").get("defaultUserRolePermissions") or {}).get(
        "permissionGrantPoliciesAssigned") or []
    # CIS: alleen deze twee waarden laten de audit falen
    bad_values = {"managepermissiongrantsforself.microsoft-user-default-low",
                  "managepermissiongrantsforself.microsoft-user-default-legacy"}
    self_consent = [g for g in grants if g.lower() in bad_values]
    ev = {"permissionGrantPoliciesAssigned": grants}
    expected = "permissionGrantPoliciesAssigned bevat niet microsoft-user-default-low of microsoft-user-default-legacy"
    if self_consent:
        return failed("Gebruikers kunnen zelf toestemming geven aan apps", expected=expected, actual=self_consent,
                      evidence=ev)
    return passed("Gebruikersconsent voor apps is uitgeschakeld", expected=expected, actual=grants, evidence=ev)


def _user_perms(raw):
    return raw.get("graph.authorizationPolicy").get("defaultUserRolePermissions") or {}


@check("5.1.3.1")
def users_cannot_create_security_groups(raw):
    val = _user_perms(raw).get("allowedToCreateSecurityGroups")
    ev = {"allowedToCreateSecurityGroups": val}
    expected = "allowedToCreateSecurityGroups = false"
    if val is False:
        return passed("Gebruikers kunnen geen beveiligingsgroepen maken", expected=expected, actual=val, evidence=ev)
    return failed("Gebruikers kunnen beveiligingsgroepen maken", expected=expected, actual=val, evidence=ev)


@check("5.1.2.2")
def users_cannot_register_apps(raw):
    val = _user_perms(raw).get("allowedToCreateApps")
    ev = {"allowedToCreateApps": val}
    if val is False:
        return passed("Gebruikers kunnen geen apps registreren", expected="allowedToCreateApps = false", actual=val, evidence=ev)
    return failed("Gebruikers kunnen apps registreren", expected="allowedToCreateApps = false", actual=val, evidence=ev)


@check("5.1.4.6")
def bitlocker_self_service(raw):
    val = _user_perms(raw).get("allowedToReadBitlockerKeysForOwnedDevice")
    ev = {"allowedToReadBitlockerKeysForOwnedDevice": val}
    expected = "allowedToReadBitlockerKeysForOwnedDevice = false"
    if val is False:
        return passed("Gebruikers kunnen BitLocker-sleutels niet zelf ophalen", expected=expected, actual=val, evidence=ev)
    return failed("Gebruikers kunnen BitLocker-sleutels zelf ophalen", expected=expected, actual=val, evidence=ev)


@check("5.1.5.2")
def admin_consent_workflow(raw):
    p = raw.get("graph.adminConsentRequestPolicy")
    ev = {"isEnabled": p.get("isEnabled"), "notifyReviewers": p.get("notifyReviewers"),
          "remindersEnabled": p.get("remindersEnabled"), "reviewers": len(p.get("reviewers") or [])}
    expected = "isEnabled = true"
    if p.get("isEnabled") is True:
        return passed("Gebruikers kunnen beheerderstoestemming aanvragen", expected=expected, actual=ev, evidence=ev)
    return failed("Admin consent workflow staat uit", expected=expected, actual=ev, evidence=ev)


GUEST_ROLES = {
    "a0b1b346-4d3e-4e8b-98f8-753987be4970": "zelfde rechten als leden",
    "10dae51f-b6af-4016-8d66-8c2a99b929b3": "beperkte toegang",
    "2af84b1e-32c8-42b7-82bc-daa82404023b": "alleen eigen objecten",
}


@check("5.1.6.2")
def guest_access_restricted(raw):
    rid = raw.get("graph.authorizationPolicy").get("guestUserRoleId")
    ev = {"guestUserRoleId": rid, "betekenis": GUEST_ROLES.get(rid, "onbekend")}
    expected = "guestUserRoleId = beperkte toegang of alleen eigen objecten"
    if rid in ("10dae51f-b6af-4016-8d66-8c2a99b929b3", "2af84b1e-32c8-42b7-82bc-daa82404023b"):
        return passed(f"Gasttoegang is beperkt ({GUEST_ROLES[rid]})", expected=expected, actual=rid, evidence=ev)
    return failed(f"Gasttoegang niet beperkt ({GUEST_ROLES.get(rid, rid)})", expected=expected, actual=rid, evidence=ev)


@check("5.1.6.3")
def guest_invite_restrictions(raw):
    val = raw.get("graph.authorizationPolicy").get("allowInvitesFrom")
    ev = {"allowInvitesFrom": val}
    expected = "allowInvitesFrom = adminsAndGuestInviters (of none)"
    if val in ("adminsAndGuestInviters", "none"):
        return passed(f"Uitnodigen van gasten is beperkt ({val})", expected=expected, actual=val, evidence=ev)
    return failed(f"Te veel gebruikers kunnen gasten uitnodigen ({val})", expected=expected, actual=val, evidence=ev)


def _method_states(raw):
    pol = raw.get("graph.authenticationMethodsPolicy")
    return pol, {(m.get("id") or "").lower(): m.get("state") for m in pol.get("authenticationMethodConfigurations") or []}


@check("5.2.3.5")
def weak_methods_disabled(raw):
    _, states = _method_states(raw)
    # Alleen sms en spraak; e-mail-OTP heeft een eigen control (5.2.3.7)
    rows = {m: states.get(m, "niet gevonden") for m in ("sms", "voice")}
    bad = [m for m, s in rows.items() if s == "enabled"]
    expected = "Sms en spraakoproep uitgeschakeld"
    if bad:
        return failed(f"Zwakke methoden ingeschakeld: {', '.join(bad)}", expected=expected, actual=rows, evidence={"methods": rows})
    return passed("Zwakke verificatiemethoden zijn uitgeschakeld", expected=expected, actual=rows, evidence={"methods": rows})


@check("5.2.3.6")
def system_preferred_mfa(raw):
    pol, _ = _method_states(raw)
    pref = pol.get("systemCredentialPreferences") or {}
    targets = [t.get("id") for t in pref.get("includeTargets") or []]
    ev = {"state": pref.get("state"), "includeTargets": targets}
    expected = "systemCredentialPreferences.state = enabled voor all_users"
    if pref.get("state") == "enabled" and "all_users" in targets:
        return passed("Systeemvoorkeur voor MFA staat aan voor alle gebruikers", expected=expected, actual=ev, evidence=ev)
    return failed("Systeemvoorkeur voor MFA staat niet aan voor alle gebruikers", expected=expected, actual=ev, evidence=ev)


@check("5.2.3.7")
def email_otp_disabled(raw):
    _, states = _method_states(raw)
    val = states.get("email", "niet gevonden")
    ev = {"email": val}
    if val == "enabled":
        return failed("E-mail-OTP staat aan", expected="Email OTP = disabled", actual=val, evidence=ev)
    return passed("E-mail-OTP staat uit", expected="Email OTP = disabled", actual=val, evidence=ev)


# ------------------------------------------------------------- 5.1.x aanvullend
import re as _re

from ..params import param as _param
from ..model import not_applicable as _na


@check("5.1.2.1")
def per_user_mfa_disabled(raw):
    rows = raw.list("graph.perUserMfa")
    on = sorted(r.get("userPrincipalName") for r in rows if (r.get("perUserMfaState") or "disabled").lower() != "disabled")
    ev = {"usersChecked": len(rows), "perUserMfaEnabledOrEnforced": on}
    expected = "perUserMfaState = disabled voor alle gebruikers (MFA via Conditional Access)"
    if on:
        return failed(f"Per-gebruiker-MFA actief voor {len(on)} gebruiker(s)", expected=expected, actual=on, evidence=ev)
    return passed(f"Per-gebruiker-MFA uit voor alle {len(rows)} gebruikers", expected=expected, actual=[], evidence=ev)


def _dir_setting(raw, name):
    for s in raw.list("graph.directorySettings"):
        if (s.get("displayName") or "").lower() == name.lower():
            return s.get("values") or {}
    return None


def _truthy(v):
    return str(v).lower() == "true"


@check("5.1.3.4")
def group_creation_restricted(raw):
    vals = _dir_setting(raw, "Group.Unified")
    val = (vals or {}).get("EnableGroupCreation", "true (standaard)")
    ev = {"EnableGroupCreation": val, "GroupCreationAllowedGroupId": (vals or {}).get("GroupCreationAllowedGroupId")}
    expected = "EnableGroupCreation = false in de directory-instelling Group.Unified"
    if str(val).lower() == "false":
        return passed("Gebruikers kunnen geen Microsoft 365-groepen maken", expected=expected, actual=ev, evidence=ev)
    return failed("Gebruikers kunnen Microsoft 365-groepen maken", expected=expected, actual=ev, evidence=ev)


def _drp(raw):
    return raw.get("graph.deviceRegistrationPolicy") or {}


def _membership(obj):
    t = ((obj or {}).get("@odata.type") or "").lower()
    if "all" in t:
        return "all"
    if "enumerated" in t:
        return "selected"
    if "no" in t:
        return "none"
    return t or "onbekend"


@check("5.1.4.1")
def device_join_restricted(raw):
    who = _membership((_drp(raw).get("azureADJoin") or {}).get("allowedToJoin"))
    ev = {"allowedToJoin": who}
    if who in ("selected", "none"):
        return passed(f"Apparaten koppelen is beperkt ({who})", expected="allowedToJoin = selected of none", actual=who, evidence=ev)
    return failed(f"Alle gebruikers kunnen apparaten koppelen ({who})", expected="allowedToJoin = selected of none", actual=who, evidence=ev)


@check("5.1.4.2")
def device_quota(raw):
    q = _drp(raw).get("userDeviceQuota")
    mx = _param("max_devices_per_user")
    ev = {"userDeviceQuota": q}
    if q is not None and 0 < int(q) <= mx:
        return passed(f"Maximaal {q} apparaten per gebruiker", expected=f"userDeviceQuota <= {mx}", actual=q, evidence=ev)
    return failed(f"Maximaal aantal apparaten per gebruiker is {q}", expected=f"userDeviceQuota <= {mx}", actual=q, evidence=ev)


@check("5.1.4.3")
def ga_not_local_admin(raw):
    val = ((_drp(raw).get("azureADJoin") or {}).get("localAdmins") or {}).get("enableGlobalAdmins")
    ev = {"enableGlobalAdmins": val}
    if val is False:
        return passed("Global Administrators worden geen lokale beheerder", expected="enableGlobalAdmins = false", actual=val, evidence=ev)
    return failed("Global Administrators worden lokale beheerder bij Entra join", expected="enableGlobalAdmins = false", actual=val, evidence=ev)


@check("5.1.4.4")
def local_admin_limited(raw):
    who = _membership(((_drp(raw).get("azureADJoin") or {}).get("localAdmins") or {}).get("registeringUsers"))
    ev = {"registeringUsers": who}
    expected = "registeringUsers = selected of none"
    if who in ("selected", "none"):
        return passed(f"Lokale beheerrechten bij Entra join zijn beperkt ({who})", expected=expected, actual=who, evidence=ev)
    return failed("Elke gebruiker die een apparaat koppelt wordt lokale beheerder", expected=expected, actual=who, evidence=ev)


@check("5.1.4.5")
def laps_enabled(raw):
    val = (_drp(raw).get("localAdminPassword") or {}).get("isEnabled")
    ev = {"localAdminPassword.isEnabled": val}
    if val is True:
        return passed("Windows LAPS is ingeschakeld in Entra ID", expected="localAdminPassword.isEnabled = true", actual=val, evidence=ev)
    return failed("Windows LAPS is niet ingeschakeld in Entra ID", expected="localAdminPassword.isEnabled = true", actual=val, evidence=ev)


def _iso_days(d):
    m = _re.fullmatch(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)D)?(?:T.*)?", d or "")
    if not m:
        return None
    y, mo, dd = (int(x or 0) for x in m.groups())
    return y * 365 + mo * 30 + dd


def _restriction_problems(pol, part, kind, restriction, max_days):
    """CIS 5.1.5.3-5.1.5.6, per deel (applicationRestrictions en servicePrincipalRestrictions)."""
    rs = ((pol.get(part) or {}).get(kind) or [])
    hit = next((r for r in rs if (r.get("restrictionType") or "").lower() == restriction.lower()), None)
    if hit is None:
        return hit, ["niet ingesteld"]
    problems = []
    if hit.get("state") != "enabled":
        problems.append(f"state = {hit.get('state')}")
    after = str(hit.get("restrictForAppsCreatedAfterDateTime") or "0001-01-01T00:00:00Z")
    if not after.startswith("0001-01-01"):
        try:
            when = _dt.datetime.fromisoformat(after.replace("Z", "+00:00"))
            if when > _dt.datetime.now(_dt.timezone.utc):
                problems.append(f"geldt pas voor apps gemaakt na {after}")
        except ValueError:
            problems.append(f"onbekende datum {after}")
    if max_days:
        days = _iso_days(hit.get("maxLifetime"))
        if days is None or days > max_days:
            problems.append(f"maxLifetime = {hit.get('maxLifetime')}")
    return hit, problems


def _app_check(raw, kind, restriction, label, max_days=None):
    pol = raw.get("graph.appManagementPolicy") or {}
    ev, problems = {"isEnabled": pol.get("isEnabled")}, []
    if pol.get("isEnabled") is not True:
        problems.append("standaard app-beheerbeleid staat uit")
    for part, nl in (("applicationRestrictions", "applicaties"), ("servicePrincipalRestrictions", "service principals")):
        hit, probs = _restriction_problems(pol, part, kind, restriction, max_days)
        ev[part] = hit
        problems += [f"{nl}: {p}" for p in probs]
    expected = (f"defaultAppManagementPolicy ingeschakeld; '{restriction}' enabled voor applicaties én service principals"
                + (f", maxLifetime maximaal P{max_days}D" if max_days else "")
                + ", restrictForAppsCreatedAfterDateTime niet ingesteld of niet in de toekomst")
    if problems:
        return failed(f"{label}: " + "; ".join(problems), expected=expected, actual=ev, evidence=ev)
    return passed(f"{label}: afgedwongen", expected=expected, actual=ev, evidence=ev)


@check("5.1.5.3")
def app_password_addition_blocked(raw):
    return _app_check(raw, "passwordCredentials", "passwordAddition", "Toevoegen van app-wachtwoorden geblokkeerd")


@check("5.1.5.4")
def app_password_lifetime(raw):
    return _app_check(raw, "passwordCredentials", "passwordLifetime", "Geldigheid van app-wachtwoorden",
                      _param("max_app_secret_lifetime_days"))


@check("5.1.5.5")
def app_custom_password_blocked(raw):
    return _app_check(raw, "passwordCredentials", "customPasswordAddition", "Zelfgekozen app-wachtwoorden geblokkeerd")


@check("5.1.5.6")
def app_cert_lifetime(raw):
    return _app_check(raw, "keyCredentials", "asymmetricKeyLifetime", "Geldigheid van app-certificaten",
                      _param("max_app_cert_lifetime_days"))


def _is_hybrid(raw):
    org = raw.list("graph.organization")
    return bool(org and org[0].get("onPremisesSyncEnabled"))


@check("5.1.8.1")
def password_hash_sync(raw):
    if not _is_hybrid(raw):
        return _na("Geen hybride identiteit (directorysynchronisatie staat uit)")
    sync = raw.list("graph.onPremisesSynchronization")
    feats = (sync[0].get("features") or {}) if sync else {}
    val = feats.get("passwordSyncEnabled")
    ev = {"passwordSyncEnabled": val}
    if val is True:
        return passed("Password hash sync staat aan", expected="passwordSyncEnabled = true", actual=val, evidence=ev)
    return failed("Password hash sync staat uit", expected="passwordSyncEnabled = true", actual=val, evidence=ev)


# ------------------------------------------------------------- 5.2.3.x aanvullend
def _authenticator(raw):
    pol = raw.get("graph.authenticationMethodsPolicy")
    for m in pol.get("authenticationMethodConfigurations") or []:
        if (m.get("id") or "").lower() == "microsoftauthenticator":
            return m
    return {}


def _feature(m, name):
    f = (m.get("featureSettings") or {}).get(name) or {}
    return {"state": f.get("state"), "target": ((f.get("includeTarget") or {}).get("id"))}


@check("5.2.3.1")
def authenticator_mfa_fatigue(raw):
    m = _authenticator(raw)
    app, loc = _feature(m, "displayAppInformationRequiredState"), _feature(m, "displayLocationInformationRequiredState")
    targets = [t.get("id") for t in m.get("includeTargets") or []]
    excl = {"method": [t.get("id") for t in m.get("excludeTargets") or []],
            "showAppName": ((m.get("featureSettings") or {}).get("displayAppInformationRequiredState") or {}).get("excludeTarget"),
            "showLocation": ((m.get("featureSettings") or {}).get("displayLocationInformationRequiredState") or {}).get("excludeTarget")}
    ev = {"state": m.get("state"), "includeTargets": targets, "showAppName": app, "showLocation": loc, "exclusions": excl}
    expected = ("Authenticator: state = enabled voor all_users; app-naam en locatie tonen = enabled met includeTarget all_users; "
                "uitsluitingen alleen geldige groepen (break-glass)")
    problems = []
    if m.get("state") != "enabled":
        problems.append(f"Authenticator state = {m.get('state')}")
    if "all_users" not in targets:
        problems.append("niet voor alle gebruikers")
    for n, f in (("app-naam", app), ("locatie", loc)):
        if f["state"] != "enabled" or f["target"] != "all_users":
            problems.append(f"{n} tonen = {f['state']} ({f['target']})")
    if problems:
        return failed("Authenticator niet volgens CIS ingesteld: " + "; ".join(problems), expected=expected, actual=ev, evidence=ev)
    return passed("Authenticator toont app-naam en locatie voor alle gebruikers; beoordeel de uitsluitingen", expected=expected,
                  actual=ev, evidence=ev)


@check("5.2.3.10")
def authenticator_companion_disabled(raw):
    f = _feature(_authenticator(raw), "companionAppAllowedState")
    ev = {"companionAppAllowedState": f}
    if f["state"] == "disabled":
        return passed("Authenticator op companion-apps staat uit", expected="companionAppAllowedState = disabled", actual=f, evidence=ev)
    return failed("Authenticator op companion-apps staat niet uit", expected="companionAppAllowedState = disabled", actual=f, evidence=ev)


def _pw_rules(raw):
    return _dir_setting(raw, "Password Rule Settings")


@check("5.2.3.2")
def custom_banned_passwords(raw):
    v = _pw_rules(raw) or {}
    lst = [x for x in str(v.get("BannedPasswordList") or "").replace("\t", ",").split(",") if x.strip()]
    ev = {"EnableBannedPasswordCheck": v.get("EnableBannedPasswordCheck"), "BannedPasswordListCount": len(lst)}
    expected = "EnableBannedPasswordCheck = true met een gevulde lijst"
    if _truthy(v.get("EnableBannedPasswordCheck")) and lst:
        return passed(f"Eigen lijst met {len(lst)} verboden wachtwoorden actief", expected=expected, actual=ev, evidence=ev)
    return failed("Geen eigen lijst met verboden wachtwoorden actief", expected=expected, actual=ev, evidence=ev)


@check("5.2.3.3")
def onprem_password_protection(raw):
    if not _is_hybrid(raw):
        return _na("Geen hybride identiteit (directorysynchronisatie staat uit)")
    v = _pw_rules(raw) or {}
    ev = {"EnableBannedPasswordCheckOnPremises": v.get("EnableBannedPasswordCheckOnPremises"),
          "BannedPasswordCheckOnPremisesMode": v.get("BannedPasswordCheckOnPremisesMode")}
    expected = "EnableBannedPasswordCheckOnPremises = true en mode = Enforce"
    if _truthy(ev["EnableBannedPasswordCheckOnPremises"]) and str(ev["BannedPasswordCheckOnPremisesMode"]).lower() == "enforce":
        return passed("Wachtwoordbeveiliging voor on-premises AD staat aan (afgedwongen)", expected=expected, actual=ev, evidence=ev)
    return failed("Wachtwoordbeveiliging voor on-premises AD staat uit of in auditmodus", expected=expected, actual=ev, evidence=ev)


@check("5.2.3.8")
def lockout_threshold(raw):
    v = _pw_rules(raw) or {}
    val = int(v.get("LockoutThreshold") or 10)  # standaard 10
    mx = _param("lockout_threshold_max")
    ev = {"LockoutThreshold": val, "default": "LockoutThreshold" not in v}
    if val <= mx:
        return passed(f"Vergrendeling na {val} mislukte pogingen", expected=f"LockoutThreshold <= {mx}", actual=val, evidence=ev)
    return failed(f"Vergrendeling pas na {val} mislukte pogingen", expected=f"LockoutThreshold <= {mx}", actual=val, evidence=ev)


@check("5.2.3.9")
def lockout_duration(raw):
    v = _pw_rules(raw) or {}
    val = int(v.get("LockoutDurationInSeconds") or 60)  # standaard 60
    mn = _param("lockout_duration_min_seconds")
    ev = {"LockoutDurationInSeconds": val, "default": "LockoutDurationInSeconds" not in v}
    if val >= mn:
        return passed(f"Vergrendelingsduur {val} seconden", expected=f"LockoutDurationInSeconds >= {mn}", actual=val, evidence=ev)
    return failed(f"Vergrendelingsduur slechts {val} seconden", expected=f"LockoutDurationInSeconds >= {mn}", actual=val, evidence=ev)


# ------------------------------------------------------------- B2B, SSPR
def _b2b_domains_policy(definition):
    if isinstance(definition, str):
        definition = json.loads(definition)
    pol = (definition or {}).get("B2BManagementPolicy", definition or {})
    return pol.get("InvitationsAllowedAndBlockedDomainsPolicy") or {}


@check("5.1.6.1")
def invitations_allowed_domains_only(raw):
    try:
        data = raw.get("graph.b2bManagementPolicy")
    except MissingDataset as e:
        if e.skipped:
            raise
        # Ongedocumenteerde bèta-API: lukt het ophalen niet, dan handmatig beoordelen i.p.v. een fout
        return CheckResult(MANUAL, f"Handmatig beoordelen: B2B-domeinbeleid niet op te halen ({e.reason})",
                           expected="Zie instructie")
    definition = (data or {}).get("definition")
    if isinstance(definition, str):
        definition = json.loads(definition)
    if not isinstance(definition, dict) or "B2BManagementPolicy" not in definition:
        # Oudere collector pakte soms een ander legacy-beleid
        return CheckResult(MANUAL, "Handmatig beoordelen: B2BManagementPolicy niet in de opgehaalde gegevens",
                           expected="Zie instructie")
    dom = _b2b_domains_policy(definition)
    allowed = [d for d in (dom.get("AllowedDomains") or []) if d]
    ev = {"InvitationsAllowedAndBlockedDomainsPolicy": dom}
    # CIS: eigenschap AllowedDomains aanwezig (mag leeg zijn) = compliant; BlockedDomains aanwezig = niet compliant
    expected = "Eigenschap AllowedDomains aanwezig (leeg of alleen goedgekeurde domeinen); geen BlockedDomains"
    if "BlockedDomains" in dom:
        return failed("Uitnodigingen naar alle domeinen behalve een blokkeerlijst", expected=expected, actual=dom, evidence=ev)
    if "AllowedDomains" in dom:
        what = f"{len(allowed)} toegestane domein(en): controleer of die goedgekeurd zijn" if allowed else "geen enkel domein"
        return passed(f"Gastuitnodigingen alleen naar opgegeven domeinen ({what})", expected=expected,
                      actual=allowed, evidence=ev)
    return failed("Uitnodigingen naar elk domein toegestaan", expected=expected, actual=dom or None, evidence=ev)


@check("5.2.4.1")
def sspr_all_users(raw):
    users = [u for u in raw.list("graph.userRegistrationDetails") if (u.get("userType") or "member").lower() == "member"]
    without = sorted(u.get("userPrincipalName") or u.get("id") for u in users if u.get("isSsprEnabled") is not True)
    expected = "isSsprEnabled = true voor alle member-gebruikers (SSPR-bereik 'Alle')"
    ev = {"memberUsers": len(users), "withoutSspr": len(without), "examples": without[:25]}
    if not users:
        return failed("Geen gebruikers gevonden in de registratiegegevens", expected=expected, actual=None, evidence=ev)
    if not without:
        return passed(f"SSPR staat aan voor alle {len(users)} gebruikers", expected=expected, actual="alle", evidence=ev)
    scope = "bereik is 'Geen' of 'Geselecteerd'; beheerders vallen altijd onder SSPR"
    return failed(f"SSPR staat niet aan voor alle gebruikers: {len(without)} van {len(users)} zonder ({scope})",
                  expected=expected, actual=f"{len(users) - len(without)}/{len(users)}", evidence=ev)
