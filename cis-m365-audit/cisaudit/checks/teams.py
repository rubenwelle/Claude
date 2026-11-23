from ..model import failed, passed
from . import check, labelled, setting_check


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


def _meeting(raw, field, want, ok, bad):
    return setting_check(raw, "teams.meetingPolicies", {field: want}, ok + " (Global-beleid)", bad + " (Global-beleid)", policy="Global")


@check("8.1.1")
def teams_cloud_storage(raw):
    return setting_check(raw, "teams.clientConfiguration",
                         {k: False for k in ("AllowDropBox", "AllowBox", "AllowGoogleDrive", "AllowShareFile", "AllowEgnyte")},
                         "Externe cloudopslag in Teams is uitgeschakeld",
                         "Externe cloudopslag toegestaan; controleer of dit goedgekeurde diensten zijn")


@check("8.1.2")
def teams_email_into_channel(raw):
    return setting_check(raw, "teams.clientConfiguration", {"AllowEmailIntoChannel": False},
                         "E-mail naar kanalen staat uit", "E-mail naar kanalen staat aan")


@check("8.2.2")
def teams_unmanaged_users(raw):
    return setting_check(raw, "teams.federationConfiguration", {"AllowTeamsConsumer": False},
                         "Communicatie met onbeheerde Teams-gebruikers staat uit", "Communicatie met onbeheerde Teams-gebruikers staat aan")


@check("8.2.3")
def teams_unmanaged_inbound(raw):
    f = raw.get("teams.federationConfiguration")
    ev = {"AllowTeamsConsumer": f.get("AllowTeamsConsumer"), "AllowTeamsConsumerInbound": f.get("AllowTeamsConsumerInbound")}
    expected = "AllowTeamsConsumerInbound = False (of AllowTeamsConsumer = False)"
    if f.get("AllowTeamsConsumer") is False or f.get("AllowTeamsConsumerInbound") is False:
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
                    labelled("EnabledExceptAnonymous of Disabled", lambda v: v not in (None, "Enabled")),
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


@check("8.4.1")
def teams_app_permissions(raw):
    p = _global(raw, "teams.appPermissionPolicies")
    third = p.get("GlobalCatalogAppsType")
    custom = p.get("PrivateCatalogAppsType")
    allow_all = lambda t, n: t == "BlockedAppList" and not n  # noqa: E731  (blocklist zonder items = alles toegestaan)
    ev = {"policy": p.get("Identity"), "GlobalCatalogAppsType": third, "GlobalCatalogAppsCount": p.get("GlobalCatalogAppsCount"),
          "PrivateCatalogAppsType": custom, "PrivateCatalogAppsCount": p.get("PrivateCatalogAppsCount")}
    expected = "Apps van derden en aangepaste apps niet allemaal toegestaan (alleen goedgekeurde apps)"
    if not p:
        return failed("Global-beleid voor Teams-apps niet gevonden", expected=expected, actual=None, evidence=ev)
    open_ = [n for n, t, c in (("apps van derden", third, p.get("GlobalCatalogAppsCount")),
                                ("aangepaste apps", custom, p.get("PrivateCatalogAppsCount"))) if allow_all(t, c)]
    if open_:
        return failed(f"Alle {' en '.join(open_)} zijn toegestaan", expected=expected, actual=ev, evidence=ev)
    return passed("Alleen goedgekeurde apps van derden en aangepaste apps zijn toegestaan", expected=expected, actual=ev, evidence=ev)


@check("8.6.1")
def teams_security_reporting(raw):
    p = _global(raw, "teams.messagingPolicies")
    sub = raw.get("exo.reportSubmissionPolicy")
    sub = sub[0] if isinstance(sub, list) and sub else (sub or {})
    ev = {"AllowSecurityEndUserReporting": p.get("AllowSecurityEndUserReporting"),
          "ReportChatMessageEnabled": sub.get("ReportChatMessageEnabled"),
          "ReportChatMessageToCustomizedAddressEnabled": sub.get("ReportChatMessageToCustomizedAddressEnabled")}
    expected = "AllowSecurityEndUserReporting = True en meldingen van Teams-berichten ingeschakeld in Defender"
    if p.get("AllowSecurityEndUserReporting") and (sub.get("ReportChatMessageEnabled") or sub.get("ReportChatMessageToCustomizedAddressEnabled")):
        return passed("Gebruikers kunnen verdachte Teams-berichten melden", expected=expected, actual=ev, evidence=ev)
    return failed("Melden van verdachte Teams-berichten is niet volledig ingericht", expected=expected, actual=ev, evidence=ev)
