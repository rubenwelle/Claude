"""Aanvullende Conditional Access-checks (sectie 5.2.2)."""
from ..model import failed, passed
from . import check
from .entra import CIS_ADMIN_ROLES, covered_admin_roles, _all_apps, _all_users, _blocks, _cond, _enabled, _requires_mfa, _summary

GLOBAL_ADMIN = "62e90394-69f5-4237-9190-012177145e10"
PHISHING_RESISTANT = "00000000-0000-0000-0000-000000000004"


def _policies(raw):
    return [p for p in raw.list("graph.conditionalAccessPolicies") if _enabled(p)]


def _grant(p):
    return (p.get("grantControls") or {}).get("builtInControls") or []


def _admin_policies(pols, ok):
    """Beleid(sregels) die samen alle CIS-beheerrollen dekken en aan ok(p) voldoen; anders []."""
    m = [p for p in pols if ok(p) and covered_admin_roles(p)]
    covered = set().union(*(covered_admin_roles(p) for p in m)) if m else set()
    return m if covered >= set(CIS_ADMIN_ROLES) else []


def _every_time(p):
    f = (p.get("sessionControls") or {}).get("signInFrequency") or {}
    return bool(f.get("isEnabled")) and f.get("frequencyInterval") == "everyTime"


def _result(matches, ok_text, fail_text, expected, all_policies):
    ev = {"matchingPolicies": [_summary(p) for p in matches], "enabledPolicyCount": len(all_policies)}
    if matches:
        return passed(f"{ok_text}: {', '.join(p.get('displayName') for p in matches)}", expected=expected,
                      actual=[p.get("displayName") for p in matches], evidence=ev)
    return failed(fail_text, expected=expected, actual=[], evidence=ev)


@check("5.2.2.4")
def admin_signin_frequency(raw):
    pols = _policies(raw)

    def ok(p):
        s = p.get("sessionControls") or {}
        f = s.get("signInFrequency") or {}
        b = s.get("persistentBrowser") or {}
        hours = (f.get("value") or 0) * (24 if f.get("type") == "days" else 1)
        freq_ok = f.get("isEnabled") and (f.get("frequencyInterval") == "everyTime" or 0 < hours <= 4)
        return _all_apps(p) and freq_ok and b.get("isEnabled") and b.get("mode") == "never"
    return _result(_admin_policies(pols, ok), "Sessiebeperking voor beheerders", "Geen beleid met aanmeldingsfrequentie (max. 4 uur) en niet-persistente browsersessie voor alle 15 CIS-beheerrollen",
                   "CA-beleid voor de 15 CIS-beheerrollen: signInFrequency <= 4 uur en persistentBrowser = never", pols)


@check("5.2.2.5")
def admin_phishing_resistant(raw):
    pols = _policies(raw)
    m = _admin_policies(pols, lambda p: _all_apps(p) and
                        ((p.get("grantControls") or {}).get("authenticationStrength") or {}).get("id") == PHISHING_RESISTANT)
    return _result(m, "Phishingbestendige MFA voor beheerders", "Geen beleid dat phishingbestendige MFA afdwingt voor alle 15 CIS-beheerrollen",
                   "CA-beleid voor de 15 CIS-beheerrollen met authenticatiesterkte 'Phishing-resistant MFA'", pols)


@check("5.2.2.6")
def user_risk_policy(raw):
    pols = _policies(raw)
    m = [p for p in pols if _all_users(p) and _all_apps(p) and "high" in ((p.get("conditions") or {}).get("userRiskLevels") or [])
         and "passwordChange" in _grant(p)
         and ("mfa" in _grant(p) or (p.get("grantControls") or {}).get("authenticationStrength")) and _every_time(p)]
    return _result(m, "Beleid op gebruikersrisico", "Geen ingeschakeld beleid op gebruikersrisico 'hoog' met MFA, wachtwoordwijziging en aanmeldfrequentie 'elke keer'",
                   "CA-beleid voor alle gebruikers met userRiskLevels 'high': MFA + wachtwoordwijziging, signInFrequency = everyTime", pols)


@check("5.2.2.7")
def signin_risk_policy(raw):
    pols = _policies(raw)
    m = [p for p in pols if _all_users(p) and _all_apps(p)
         and {"high", "medium"} <= set((p.get("conditions") or {}).get("signInRiskLevels") or [])
         and ((_requires_mfa(p) and _every_time(p)) or _blocks(p))]
    return _result(m, "Beleid op aanmeldrisico", "Geen ingeschakeld beleid op aanmeldrisico 'gemiddeld' en 'hoog' met MFA en aanmeldfrequentie 'elke keer'",
                   "CA-beleid voor alle gebruikers met signInRiskLevels medium + high: MFA met signInFrequency = everyTime (blokkeren is strenger en telt ook)", pols)


@check("5.2.2.8")
def signin_risk_block(raw):
    pols = _policies(raw)
    m = [p for p in pols if _all_users(p) and _all_apps(p) and _blocks(p)
         and {"high", "medium"} <= set((p.get("conditions") or {}).get("signInRiskLevels") or [])]
    return _result(m, "Aanmeldingen met gemiddeld/hoog risico worden geblokkeerd", "Geen beleid dat aanmeldrisico gemiddeld en hoog blokkeert",
                   "CA-beleid voor alle gebruikers dat signInRiskLevels medium + high blokkeert", pols)


def _requires_managed(p):
    return bool({"compliantDevice", "domainJoinedDevice"} & set(_grant(p)))


@check("5.2.2.9")
def managed_device_required(raw):
    pols = _policies(raw)
    m = [p for p in pols if _all_users(p) and _all_apps(p) and _requires_managed(p)]
    return _result(m, "Beheerd apparaat vereist", "Geen beleid dat een beheerd apparaat vereist voor alle gebruikers",
                   "CA-beleid voor alle gebruikers en apps dat compliantDevice of domainJoinedDevice vereist", pols)


@check("5.2.2.10")
def managed_device_register_security_info(raw):
    pols = _policies(raw)
    m = [p for p in pols if _all_users(p) and _requires_managed(p)
         and "urn:user:registersecurityinfo" in _cond(p, "applications", "includeUserActions")]
    return _result(m, "Beheerd apparaat vereist voor registratie van MFA-methoden",
                   "Geen beleid dat een beheerd apparaat vereist voor het registreren van beveiligingsgegevens",
                   "CA-beleid op gebruikersactie 'registersecurityinfo' met compliantDevice of domainJoinedDevice", pols)


def _flow_blocked(raw, method):
    pols = _policies(raw)
    m = [p for p in pols if _all_users(p) and _all_apps(p) and _blocks(p)
         and method in (((p.get("conditions") or {}).get("authenticationFlows") or {}).get("transferMethods") or "")]
    return pols, m


@check("5.2.2.12")
def device_code_flow_blocked(raw):
    pols, m = _flow_blocked(raw, "deviceCodeFlow")
    return _result(m, "Device code flow wordt geblokkeerd", "Geen beleid dat device code flow blokkeert",
                   "CA-beleid voor alle gebruikers dat authenticationFlows.transferMethods 'deviceCodeFlow' blokkeert", pols)


@check("5.2.2.17")
def auth_transfer_blocked(raw):
    pols, m = _flow_blocked(raw, "authenticationTransfer")
    return _result(m, "Authentication transfer wordt geblokkeerd", "Geen beleid dat authentication transfer blokkeert",
                   "CA-beleid voor alle gebruikers dat authenticationFlows.transferMethods 'authenticationTransfer' blokkeert", pols)


INTUNE_ENROLLMENT_APP = "d4ebce55-015a-49b5-a083-c84d1797ae8c"


@check("5.2.2.11")
def intune_enrollment_every_time(raw):
    pols = _policies(raw)
    m = [p for p in pols if _all_users(p) and INTUNE_ENROLLMENT_APP in _cond(p, "applications", "includeApplications")
         and ((p.get("sessionControls") or {}).get("signInFrequency") or {}).get("frequencyInterval") == "everyTime"]
    return _result(m, "Herauthenticatie bij Intune-inschrijving", "Geen beleid met aanmeldingsfrequentie 'elke keer' voor Microsoft Intune Enrollment",
                   "CA-beleid voor alle gebruikers op Microsoft Intune Enrollment met signInFrequency = everyTime", pols)


@check("5.2.2.13")
def periodic_reauth(raw):
    pols = _policies(raw)
    m = [p for p in pols if _all_users(p) and _all_apps(p)
         and ((p.get("sessionControls") or {}).get("signInFrequency") or {}).get("isEnabled")]
    res = _result(m, "Periodieke herauthenticatie", "Geen beleid met aanmeldingsfrequentie voor alle gebruikers",
                  "CA-beleid voor alle gebruikers en apps met signInFrequency (toets de waarde aan de CIS-PDF)", pols)
    if m:
        res.evidence["frequencies"] = {p.get("displayName"): (p.get("sessionControls") or {}).get("signInFrequency") for p in m}
    return res


def _locations(raw):
    return {l.get("id"): l for l in raw.list("graph.namedLocations")}


def _loc_refs(p):
    loc = (p.get("conditions") or {}).get("locations") or {}
    return set(loc.get("includeLocations") or []), set(loc.get("excludeLocations") or [])


@check("5.2.2.14")
def trusted_named_locations(raw):
    locs = _locations(raw)
    trusted = {i for i, l in locs.items() if l.get("isTrusted")}
    pols = _policies(raw)
    used = [p for p in pols if (lambda inc, exc: (inc | exc) & trusted or "AllTrusted" in (inc | exc))(*_loc_refs(p))]
    ev = {"trustedLocations": [locs[i].get("displayName") for i in trusted], "policiesUsingThem": [p.get("displayName") for p in used]}
    expected = "Minstens één vertrouwde benoemde locatie, gebruikt in een ingeschakeld CA-beleid"
    if trusted and used:
        return passed(f"{len(trusted)} vertrouwde locatie(s), gebruikt in {len(used)} beleid(sregel)s", expected=expected, actual=ev, evidence=ev)
    return failed("Geen vertrouwde benoemde locaties in gebruik", expected=expected, actual=ev, evidence=ev)


@check("5.2.2.15")
def geo_block(raw):
    locs = _locations(raw)
    countries = {i for i, l in locs.items() if "countryNamedLocation" in (l.get("@odata.type") or "")}
    pols = _policies(raw)
    m = [p for p in pols if _all_users(p) and _blocks(p) and (lambda inc, exc: (inc | exc) & countries)(*_loc_refs(p))]
    res = _result(m, "Toegang vanuit niet-toegestane landen wordt geblokkeerd", "Geen beleid dat toegang op basis van land blokkeert",
                  "CA-beleid voor alle gebruikers dat blokkeert op basis van een landenlocatie", pols)
    res.evidence["countryLocations"] = {locs[i].get("displayName"): locs[i].get("countriesAndRegions") for i in countries}
    return res


@check("5.2.2.16")
def token_protection(raw):
    pols = _policies(raw)
    m = [p for p in pols if ((p.get("sessionControls") or {}).get("secureSignInSession") or {}).get("isEnabled")]
    return _result(m, "Token Protection afgedwongen", "Geen beleid dat Token Protection afdwingt",
                   "CA-beleid met sessiebesturing 'Require token protection for sign-in sessions'", pols)
