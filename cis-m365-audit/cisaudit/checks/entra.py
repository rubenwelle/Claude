from ..model import failed, passed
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
    g = p.get("grantControls") or {}
    if g.get("authenticationStrength"):
        return True
    controls = g.get("builtInControls") or []
    if "mfa" not in controls:
        return False
    # Met OR en andere controls (bijv. compliantDevice) wordt MFA niet afgedwongen
    return len(controls) == 1 or (g.get("operator") or "OR") == "AND"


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
    pols = [p for p in raw.list("graph.conditionalAccessPolicies") if _enabled(p) and _all_apps(p) and _requires_mfa(p)]
    covered = set()
    used = []
    for p in pols:
        roles = set(_cond(p, "users", "includeRoles"))
        if _all_users(p):
            roles = set(ADMIN_ROLES)
        roles -= set(_cond(p, "users", "excludeRoles"))
        if roles & set(ADMIN_ROLES):
            covered |= roles
            used.append(_summary(p))
    missing = sorted(ADMIN_ROLES[r] for r in set(ADMIN_ROLES) - covered)
    expected = "Ingeschakeld CA-beleid met MFA voor alle cloud-apps dat alle bevoorrechte rollen dekt"
    ev = {"matchingPolicies": used, "uncoveredRoles": missing}
    if missing:
        return failed(f"MFA niet afgedwongen voor {len(missing)} beheerrol(len)", expected=expected,
                      actual=missing, evidence=ev)
    return passed(f"MFA afgedwongen voor alle beheerrollen via {len(used)} beleid(sregel)s", expected=expected,
                  actual=[u["displayName"] for u in used], evidence=ev)


@check("5.2.2.2")
def mfa_all_users(raw):
    pols = [p for p in raw.list("graph.conditionalAccessPolicies")
            if _enabled(p) and _all_apps(p) and _all_users(p) and _requires_mfa(p)]
    expected = "Ingeschakeld CA-beleid: alle gebruikers, alle cloud-apps, MFA vereist"
    ev = {"matchingPolicies": [_summary(p) for p in pols]}
    if pols:
        excl = sorted({u for p in pols for u in _cond(p, "users", "excludeUsers")} |
                      {g for p in pols for g in _cond(p, "users", "excludeGroups")})
        note = f" ({len(excl)} uitzondering(en): controleer of dit alleen break-glass-accounts zijn)" if excl else ""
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
    self_consent = [g for g in grants if g.lower().startswith("managepermissiongrantsforself.")]
    ev = {"permissionGrantPoliciesAssigned": grants}
    expected = "Geen 'ManagePermissionGrantsForSelf.*'-beleid toegewezen aan gebruikers"
    if self_consent:
        return failed("Gebruikers kunnen zelf toestemming geven aan apps", expected=expected, actual=self_consent,
                      evidence=ev)
    return passed("Gebruikersconsent voor apps is uitgeschakeld", expected=expected, actual=grants, evidence=ev)
