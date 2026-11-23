from ..model import failed, passed
from . import check


def _global(raw, name):
    for p in raw.list(name):
        if p.get("Identity") in ("Global", "Tag:Global"):
            return p
    return {}


@check("8.2.1")
def teams_external_domains(raw):
    f = raw.get("teams.federationConfiguration")
    allow = f.get("AllowFederatedUsers")
    allow_all = f.get("AllowAllKnownDomains")
    domains = f.get("AllowedDomainsList") or []
    ev = {"AllowFederatedUsers": allow, "AllowAllKnownDomains": allow_all, "AllowedDomainsList": domains}
    expected = "Externe toegang uit, of alleen voor een expliciete lijst met domeinen"
    if allow is False:
        return passed("Externe toegang (federatie) staat uit", expected=expected, actual=ev, evidence=ev)
    if not allow_all and domains:
        return passed(f"Externe toegang beperkt tot {len(domains)} domein(en)", expected=expected, actual=ev, evidence=ev)
    return failed("Externe toegang staat open voor alle domeinen", expected=expected, actual=ev, evidence=ev)


@check("8.5.1")
def teams_anonymous_join(raw):
    p = _global(raw, "teams.meetingPolicies")
    val = p.get("AllowAnonymousUsersToJoinMeeting")
    ev = {"policy": p.get("Identity"), "AllowAnonymousUsersToJoinMeeting": val}
    if val is False:
        return passed("Anonieme deelname staat uit (Global-beleid)", expected="AllowAnonymousUsersToJoinMeeting = False", actual=val, evidence=ev)
    return failed("Anonieme deelname is toegestaan (Global-beleid)", expected="AllowAnonymousUsersToJoinMeeting = False", actual=val, evidence=ev)


@check("8.5.3")
def teams_lobby_bypass(raw):
    p = _global(raw, "teams.meetingPolicies")
    val = p.get("AutoAdmittedUsers")
    ok = val in ("EveryoneInCompanyExcludingGuests", "OrganizerOnly", "InvitedUsers")
    ev = {"policy": p.get("Identity"), "AutoAdmittedUsers": val}
    expected = "AutoAdmittedUsers = EveryoneInCompanyExcludingGuests (of strenger)"
    if ok:
        return passed(f"Lobby-bypass beperkt ({val})", expected=expected, actual=val, evidence=ev)
    return failed(f"Lobby-bypass te ruim ({val})", expected=expected, actual=val, evidence=ev)
