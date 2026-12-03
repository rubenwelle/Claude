"""Aanvullende Conditional Access-checks (sectie 5.2.2)."""
from ..model import failed, passed
from . import check
from .entra import CIS_ADMIN_ROLES, _all_apps, _all_users, _blocks, _cond, _enabled, _requires_mfa, _summary

GLOBAL_ADMIN = "62e90394-69f5-4237-9190-012177145e10"
PHISHING_RESISTANT = "00000000-0000-0000-0000-000000000004"


def _policies(raw):
    return [p for p in raw.list("graph.conditionalAccessPolicies") if _enabled(p)]


def _grant(p):
    return (p.get("grantControls") or {}).get("builtInControls") or []


def _admin_policies(pols, ok):
    """CIS: één beleid waarvan includeRoles de 15 beheerrollen bevat en dat aan ok(p) voldoet."""
    return [p for p in pols if ok(p) and set(CIS_ADMIN_ROLES) <= set(_cond(p, "users", "includeRoles"))]


def _builtin_is(p, value):
    """builtInControls is precies [value]."""
    return _grant(p) == [value]


def _every_time(p):
    f = (p.get("sessionControls") or {}).get("signInFrequency") or {}
    return bool(f.get("isEnabled")) and f.get("frequencyInterval") == "everyTime"


def _result(matches, ok_text, fail_text, expected, all_policies):
    ev = {"matchingPolicies": [_summary(p) for p in matches], "enabledPolicyCount": len(all_policies)}
    if matches:
        return passed(f"{ok_text}: {', '.join(str(p.get('displayName')) for p in matches)}", expected=expected,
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
        freq_ok = f.get("isEnabled") and (f.get("frequencyInterval") == "everyTime" or
                                          (f.get("frequencyInterval") == "timeBased" and 0 < hours <= 4))
        return _all_apps(p) and freq_ok and b.get("isEnabled") and b.get("mode") == "never"
    return _result(_admin_policies(pols, ok), "Sessiebeperking voor beheerders", "Geen beleid met aanmeldingsfrequentie (max. 4 uur) en niet-persistente browsersessie voor de 15 CIS-beheerrollen",
                   "CA-beleid: includeRoles bevat de 15 CIS-beheerrollen, alle resources, signInFrequency everyTime of maximaal 4 uur, persistentBrowser = never", pols)


@check("5.2.2.5")
def admin_phishing_resistant(raw):
    pols = _policies(raw)
    allowed = {"windowsHelloForBusiness", "fido2", "x509CertificateMultiFactor"}

    def ok(p):
        strength = (p.get("grantControls") or {}).get("authenticationStrength") or {}
        combos = set(strength.get("allowedCombinations") or [])
        if not combos and strength.get("id") == PHISHING_RESISTANT:
            combos = allowed  # ingebouwde sterkte 'Phishing-resistant MFA' (oudere runs zonder allowedCombinations)
        return _all_apps(p) and bool(strength.get("id")) and bool(combos) and combos <= allowed
    m = _admin_policies(pols, ok)
    return _result(m, "Phishingbestendige MFA voor beheerders", "Geen beleid dat phishingbestendige MFA afdwingt voor de 15 CIS-beheerrollen",
                   "CA-beleid: includeRoles bevat de 15 CIS-beheerrollen, alle resources, authenticatiesterkte met alleen "
                   "windowsHelloForBusiness, fido2 of x509CertificateMultiFactor", pols)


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
    m = [p for p in pols if _all_users(p) and _all_apps(p) and not _cond(p, "applications", "excludeApplications")
         and _builtin_is(p, "block") and {"high", "medium"} <= set((p.get("conditions") or {}).get("signInRiskLevels") or [])]
    return _result(m, "Aanmeldingen met gemiddeld/hoog risico worden geblokkeerd", "Geen beleid dat aanmeldrisico gemiddeld en hoog blokkeert",
                   "CA-beleid voor alle gebruikers, alle resources zonder uitsluitingen, signInRiskLevels medium + high, blokkeren", pols)


def _requires_managed(p):
    # CIS: compliantDevice vereist, verder alleen optioneel domainJoinedDevice, operator OR
    g = set(_grant(p))
    return "compliantDevice" in g and g <= {"compliantDevice", "domainJoinedDevice"} and \
        ((p.get("grantControls") or {}).get("operator") or "OR") == "OR"


@check("5.2.2.9")
def managed_device_required(raw):
    pols = _policies(raw)
    m = [p for p in pols if _all_users(p) and _all_apps(p) and _requires_managed(p)]
    return _result(m, "Beheerd apparaat vereist", "Geen beleid dat een beheerd apparaat vereist voor alle gebruikers",
                   "CA-beleid voor alle gebruikers en resources: compliantDevice vereist (optioneel ook domainJoinedDevice, operator OR)", pols)


@check("5.2.2.10")
def managed_device_register_security_info(raw):
    pols = _policies(raw)
    m = [p for p in pols if _all_users(p) and _requires_managed(p)
         and "urn:user:registersecurityinfo" in _cond(p, "applications", "includeUserActions")]
    return _result(m, "Beheerd apparaat vereist voor registratie van MFA-methoden",
                   "Geen beleid dat een beheerd apparaat vereist voor het registreren van beveiligingsgegevens",
                   "CA-beleid voor alle gebruikers op gebruikersactie 'registersecurityinfo': compliantDevice vereist (optioneel domainJoinedDevice, operator OR)", pols)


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
         and _requires_mfa(p) and _every_time(p)]
    return _result(m, "Herauthenticatie bij Intune-inschrijving", "Geen beleid met MFA en aanmeldingsfrequentie 'elke keer' voor Microsoft Intune Enrollment",
                   "CA-beleid voor alle gebruikers op Microsoft Intune Enrollment met MFA of authenticatiesterkte en signInFrequency = everyTime", pols)


@check("5.2.2.13")
def periodic_reauth(raw):
    pols = _policies(raw)

    def hours(f):
        return (f.get("value") or 0) * (24 if f.get("type") == "days" else 1)
    m = []
    for p in pols:
        c = p.get("conditions") or {}
        f = (p.get("sessionControls") or {}).get("signInFrequency") or {}
        if not f.get("isEnabled") or c.get("signInRiskLevels") or c.get("userRiskLevels"):
            continue  # CIS: beleid met risiconiveaus telt niet mee
        if _all_users(p) and _all_apps(p) and f.get("frequencyInterval") == "timeBased" and 0 < hours(f) <= 7 * 24:
            m.append(p)
    res = _result(m, "Periodieke herauthenticatie", "Geen beleid met aanmeldingsfrequentie van maximaal 7 dagen voor alle gebruikers",
                  "CA-beleid voor alle gebruikers en resources met periodieke herauthenticatie van maximaal 7 dagen", pols)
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
    good = [l for l in locs.values() if "ipNamedLocation" in (l.get("@odata.type") or "") and l.get("isTrusted")
            and (l.get("ipRanges") or [])]
    ev = {"trustedIpLocations": [{"displayName": l.get("displayName"), "ipRanges": len(l.get("ipRanges") or [])} for l in good]}
    expected = "Minstens één benoemde IP-locatie met isTrusted = true en minstens één IP-bereik"
    if good:
        return passed(f"{len(good)} vertrouwde IP-locatie(s): {', '.join(str(l.get('displayName') or l.get('id')) for l in good)}",
                      expected=expected, actual=ev, evidence=ev)
    return failed("Geen vertrouwde benoemde IP-locatie met IP-bereiken", expected=expected, actual=ev, evidence=ev)


@check("5.2.2.15")
def geo_block(raw):
    locs = _locations(raw)
    trusted = {i for i, l in locs.items() if l.get("isTrusted")}
    untrusted = set(locs) - trusted
    pols = _policies(raw)
    m = []
    for p in pols:
        inc, exc = _loc_refs(p)
        if (_all_users(p) and _all_apps(p) and _builtin_is(p, "block") and inc & untrusted
                and ("AllTrusted" in exc or exc & trusted)):
            m.append(p)
    res = _result(m, "Toegang vanaf niet-vertrouwde locaties wordt geblokkeerd", "Geen beleid dat niet-vertrouwde locaties blokkeert met uitsluiting van vertrouwde locaties",
                  "CA-beleid voor alle gebruikers en resources: includeLocations bevat een niet-vertrouwde locatie, "
                  "excludeLocations = AllTrusted of een vertrouwde locatie, blokkeren", pols)
    res.evidence["locations"] = {l.get("displayName"): {"trusted": bool(l.get("isTrusted")), "type": l.get("@odata.type")} for l in locs.values()}
    return res


TOKEN_APPS = {"00000002-0000-0ff1-ce00-000000000000": "Office 365 Exchange Online",
              "00000003-0000-0ff1-ce00-000000000000": "Office 365 SharePoint Online",
              "cc15fd57-2c6c-4117-a88c-83b1d56b4bbe": "Microsoft Teams Services"}


@check("5.2.2.16")
def token_protection(raw):
    pols = _policies(raw)
    m = [p for p in pols if ((p.get("sessionControls") or {}).get("secureSignInSession") or {}).get("isEnabled")
         and _cond(p, "users", "includeUsers") not in ([], ["None"])
         and set(TOKEN_APPS) <= set(_cond(p, "applications", "includeApplications"))
         and "windows" in (((p.get("conditions") or {}).get("platforms") or {}).get("includePlatforms") or [])
         and (p.get("conditions") or {}).get("clientAppTypes") == ["mobileAppsAndDesktopClients"]]
    return _result(m, "Token Protection afgedwongen", "Geen beleid dat Token Protection afdwingt volgens CIS",
                   "CA-beleid met Token Protection voor Exchange Online, SharePoint Online en Teams Services, platform Windows, "
                   "client-apps alleen 'Mobile apps and desktop clients'", pols)