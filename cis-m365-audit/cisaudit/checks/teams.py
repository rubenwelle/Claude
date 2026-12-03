from ..model import MANUAL, CheckResult, failed, passed
from ..rawdata import MissingDataset
from . import check, labelled, setting_check


def _global(raw, name):
    for p in raw.list(name):
        if p.get("Identity") in ("Global", "Tag:Global"):
            return p
    return {}


def _ext_policy(raw):
    try:
        p = raw.get("teams.externalAccessPolicy")
    except MissingDataset:
        return None
    return p[0] if isinstance(p, list) and p else (p or {})


@check("8.2.1")
def teams_external_domains(raw):
    # CIS: Global external access policy EnableFederationAccess = False, OF organisatie-instelling:
    # AllowFederatedUsers = False, of True met lege AllowedDomains (alles blokkeren), of True met alleen toegestane domeinen
    pol = _ext_policy(raw)
    f = raw.get("teams.federationConfiguration")
    allow, allow_all = f.get("AllowFederatedUsers"), f.get("AllowAllKnownDomains")
    domains = f.get("AllowedDomainsList") or []
    ev = {"EnableFederationAccess": (pol or {}).get("EnableFederationAccess", "niet opgehaald"), "AllowFederatedUsers": allow,
          "AllowAllKnownDomains": allow_all, "AllowedDomainsList": domains}
    expected = ("Global external access policy: EnableFederationAccess = False, of AllowFederatedUsers = False, of alleen "
                "specifieke (toegestane) domeinen, of alle externe domeinen geblokkeerd")
    if pol and pol.get("EnableFederationAccess") is False:
        return passed("Externe toegang staat uit in het Global-beleid", expected=expected, actual=ev, evidence=ev)
    if allow is False:
        return passed("Externe toegang (federatie) staat uit", expected=expected, actual=ev, evidence=ev)
    if not allow_all and domains:
        return passed(f"Externe toegang beperkt tot {len(domains)} domein(en); controleer of die toegestaan zijn",
                      expected=expected, actual=ev, evidence=ev)
    if not allow_all and "AllowedDomainsRaw" in f:
        return passed("Alle externe domeinen zijn geblokkeerd (AllowedDomains leeg)", expected=expected, actual=ev, evidence=ev)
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


def _meeting(raw, field, want, ok, bad):
    return setting_check(raw, "teams.meetingPolicies", {field: want}, ok + " (Global-beleid)", bad + " (Global-beleid)", policy="Global")


@check("8.1.1")
def teams_cloud_storage(raw):
    # CIS: alleen geautoriseerde diensten True. Alles uit = compliant; staat er iets aan, dan moet de auditor
    # beoordelen of die dienst geautoriseerd is.
    c = raw.get("teams.clientConfiguration")
    c = c[0] if isinstance(c, list) and c else c
    keys = ("AllowDropBox", "AllowBox", "AllowGoogleDrive", "AllowShareFile", "AllowEgnyte")
    ev = {k: c.get(k) for k in keys}
    expected = "Alleen geautoriseerde cloudopslagdiensten op True, de rest False"
    on = [k for k in keys if c.get(k) is not False]
    if not on:
        return passed("Externe cloudopslag in Teams is uitgeschakeld", expected=expected, actual=ev, evidence=ev)
    return CheckResult(MANUAL, f"Aan: {', '.join(on)}. Beoordeel of deze diensten door de organisatie zijn goedgekeurd",
                       expected=expected, actual=ev, evidence=ev)


@check("8.1.2")
def teams_email_into_channel(raw):
    return setting_check(raw, "teams.clientConfiguration", {"AllowEmailIntoChannel": False},
                         "E-mail naar kanalen staat uit", "E-mail naar kanalen staat aan")


@check("8.2.2")
def teams_unmanaged_users(raw):
    pol = _ext_policy(raw)
    f = raw.get("teams.federationConfiguration")
    ev = {"EnableTeamsConsumerAccess": (pol or {}).get("EnableTeamsConsumerAccess", "niet opgehaald"),
          "AllowTeamsConsumer": f.get("AllowTeamsConsumer")}
    expected = "Global external access policy: EnableTeamsConsumerAccess = False, of AllowTeamsConsumer = False"
    if (pol and pol.get("EnableTeamsConsumerAccess") is False) or f.get("AllowTeamsConsumer") is False:
        return passed("Communicatie met onbeheerde Teams-gebruikers staat uit", expected=expected, actual=ev, evidence=ev)
    return failed("Communicatie met onbeheerde Teams-gebruikers staat aan", expected=expected, actual=ev, evidence=ev)


@check("8.2.3")
def teams_unmanaged_inbound(raw):
    pol = _ext_policy(raw)
    f = raw.get("teams.federationConfiguration")
    ev = {"EnableTeamsConsumerInbound": (pol or {}).get("EnableTeamsConsumerInbound", "niet opgehaald"),
          "AllowTeamsConsumerInbound": f.get("AllowTeamsConsumerInbound")}
    expected = "Global external access policy: EnableTeamsConsumerInbound = False, of AllowTeamsConsumerInbound = False"
    if (pol and pol.get("EnableTeamsConsumerInbound") is False) or f.get("AllowTeamsConsumerInbound") is False:
        return passed("Onbeheerde Teams-gebruikers kunnen geen gesprek starten", expected=expected, actual=ev, evidence=ev)
    return failed("Onbeheerde Teams-gebruikers kunnen een gesprek starten", expected=expected, actual=ev, evidence=ev)


@check("8.2.4")
def teams_trial_tenants(raw):
    return setting_check(raw, "teams.federationConfiguration", {"ExternalAccessWithTrialTenants": "Blocked"},
                         "Communicatie met proeftenants is geblokkeerd", "Communicatie met proeftenants is niet geblokkeerd")


@check("8.5.2")
def teams_anonymous_start(raw):
    return _meeting(raw, "AllowAnonymousUsersToStartMeeting", False, "Anonieme gebruikers kunnen geen vergadering starten",
                    "Anonieme gebruikers kunnen een vergadering starten")


@check("8.5.4")
def teams_pstn_lobby(raw):
    return _meeting(raw, "AllowPSTNUsersToBypassLobby", False, "Inbellers wachten in de lobby", "Inbellers slaan de lobby over")


@check("8.5.5")
def teams_anonymous_chat(raw):
    return _meeting(raw, "MeetingChatEnabledType",
                    labelled("EnabledExceptAnonymous, EnabledInMeetingOnlyForAllExceptAnonymous of Disabled",
                             lambda v: v in ("EnabledExceptAnonymous", "EnabledInMeetingOnlyForAllExceptAnonymous", "Disabled")),
                    "Anonieme gebruikers kunnen niet chatten", "Anonieme gebruikers kunnen chatten")


@check("8.5.6")
def teams_presenters(raw):
    return _meeting(raw, "DesignatedPresenterRoleMode", "OrganizerOnlyUserOverride",
                    "Alleen organisatoren presenteren", "Ook andere deelnemers kunnen presenteren")


@check("8.5.7")
def teams_external_control(raw):
    return _meeting(raw, "AllowExternalParticipantGiveRequestControl", False,
                    "Externe deelnemers kunnen geen besturing geven of vragen", "Externe deelnemers kunnen besturing geven of vragen")


@check("8.5.8")
def teams_external_chat(raw):
    return _meeting(raw, "AllowExternalNonTrustedMeetingChat", False,
                    "Chat in niet-vertrouwde externe vergaderingen staat uit", "Chat in niet-vertrouwde externe vergaderingen staat aan")


@check("8.5.9")
def teams_recording(raw):
    return _meeting(raw, "AllowCloudRecording", False, "Opnemen staat standaard uit", "Opnemen staat standaard aan")


@check("8.6.1")
def teams_security_reporting(raw):
    p = _global(raw, "teams.messagingPolicies")
    sub = raw.get("exo.reportSubmissionPolicy")
    sub = sub[0] if isinstance(sub, list) and sub else (sub or {})
    want_true = ("ReportJunkToCustomizedAddress", "ReportNotJunkToCustomizedAddress", "ReportPhishToCustomizedAddress",
                 "ReportChatMessageToCustomizedAddressEnabled")
    lists = ("ReportJunkAddresses", "ReportNotJunkAddresses", "ReportPhishAddresses")
    ev = {"AllowSecurityEndUserReporting": p.get("AllowSecurityEndUserReporting"),
          **{k: sub.get(k, "niet opgehaald") for k in want_true + ("ReportChatMessageEnabled",) + lists}}
    problems = []
    if p.get("AllowSecurityEndUserReporting") is not True:
        problems.append("AllowSecurityEndUserReporting niet True")
    problems += [f"{k} niet True" for k in want_true if sub.get(k) is not True]
    problems += [f"{k} leeg" for k in lists if not [x for x in (sub.get(k) or []) if x]]
    if sub.get("ReportChatMessageEnabled") is not False:
        problems.append("ReportChatMessageEnabled niet False")
    expected = ("AllowSecurityEndUserReporting = True; Report(Junk|NotJunk|Phish)ToCustomizedAddress = True met een "
                "adres; ReportChatMessageEnabled = False; ReportChatMessageToCustomizedAddressEnabled = True")
    if problems:
        return failed("Melden van beveiligingsproblemen niet volgens CIS: " + "; ".join(problems), expected=expected,
                      actual=ev, evidence=ev)
    return passed("Gebruikers kunnen beveiligingsproblemen melden naar de eigen meldingsmailbox", expected=expected,
                  actual=ev, evidence=ev)