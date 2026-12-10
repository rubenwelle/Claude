"""Gerichte tests van checklogica met minimale data."""
import json

import pytest

from cisaudit.checks import REGISTRY
from cisaudit.rawdata import MissingDataset, RawData


def make_raw(tmp_path, **datasets):
    raw = tmp_path / "raw"
    raw.mkdir()
    for name, data in datasets.items():
        (raw / f"{name.replace('__', '.')}.json").write_text(json.dumps({"dataset": name, "data": data}))
    return RawData(raw)


def ca(**kw):
    p = {"displayName": "p", "state": "enabled",
         "conditions": {"users": {"includeUsers": ["All"]}, "applications": {"includeApplications": ["All"]},
                        "clientAppTypes": ["all"]},
         "grantControls": {"operator": "OR", "builtInControls": ["mfa"]}}
    p.update(kw)
    return p


def test_mfa_cis_criterion_is_contains_mfa(tmp_path):
    # CIS v7 5.2.2.2: 'BuiltInControls contains mfa' (operator wordt niet getoetst)
    raw = make_raw(tmp_path, graph__conditionalAccessPolicies=[
        ca(grantControls={"operator": "OR", "builtInControls": ["mfa", "compliantDevice"]})])
    assert REGISTRY["5.2.2.2"](raw).status == "PASS"
    (tmp_path / "b").mkdir()
    raw = make_raw(tmp_path / "b", graph__conditionalAccessPolicies=[
        ca(grantControls={"operator": "OR", "builtInControls": ["compliantDevice"]})])
    assert REGISTRY["5.2.2.2"](raw).status == "FAIL"


def test_mfa_auth_strength_counts(tmp_path):
    raw = make_raw(tmp_path, graph__conditionalAccessPolicies=[
        ca(grantControls={"operator": "OR", "builtInControls": [], "authenticationStrength": {"id": "x"}})])
    assert REGISTRY["5.2.2.2"](raw).status == "PASS"
    # CIS v7 5.2.2.1 vraagt includeRoles met de beheerrollen; 'alle gebruikers' telt daar niet voor
    assert REGISTRY["5.2.2.1"](raw).status == "FAIL"


def test_single_object_from_powershell_is_list(tmp_path):
    raw = make_raw(tmp_path, exo__owaMailboxPolicies={"Identity": "Default", "AdditionalStorageProvidersAvailable": False})
    assert REGISTRY["6.5.3"](raw).status == "PASS"


def test_missing_dataset_raises(tmp_path):
    raw = make_raw(tmp_path)
    with pytest.raises(MissingDataset):
        REGISTRY["3.1.1"](raw)


@pytest.mark.parametrize("n,status", [(1, "FAIL"), (2, "PASS"), (4, "PASS"), (5, "FAIL")])
def test_global_admin_count(tmp_path, n, status):
    members = [{"id": str(i), "userPrincipalName": f"a{i}@x"} for i in range(n)]
    raw = make_raw(tmp_path, graph__privilegedRoleMembers=[
        {"roleTemplateId": "62e90394-69f5-4237-9190-012177145e10", "members": members}])
    assert REGISTRY["1.1.3"](raw).status == status


def test_dmarc_quarantine_passes(tmp_path):
    raw = make_raw(tmp_path,
                   graph__domains=[{"id": "x.nl", "isVerified": True, "supportedServices": ["Email"]}],
                   dns__records={"x.nl": {"dmarc": "v=DMARC1; p=quarantine; rua=mailto:a@x.nl; ruf=mailto:f@x.nl"}})
    assert REGISTRY["2.1.10"](raw).status == "PASS"


@pytest.mark.parametrize("record,spf,status", [
    ("v=DMARC1; p=reject; rua=mailto:a@x.nl", "v=spf1 include:spf.protection.outlook.com -all", "FAIL"),  # geen ruf
    ("v=DMARC1; p=reject; pct=50; rua=mailto:a@x.nl; ruf=mailto:a@x.nl", "v=spf1 -all", "PASS"),  # geparkeerd: alleen p=reject
    ("v=DMARC1; p=quarantine; pct=50; rua=mailto:a@x.nl; ruf=mailto:a@x.nl", "v=spf1 mx -all", "FAIL"),
    ("v=DMARC1; p=none; rua=mailto:a@x.nl; ruf=mailto:a@x.nl", "v=spf1 mx -all", "FAIL"),
])
def test_dmarc_cis_tags(tmp_path, record, spf, status):
    raw = make_raw(tmp_path, graph__domains=[{"id": "x.nl", "isVerified": True, "supportedServices": ["Email"]}],
                   dns__records={"x.nl": {"txt": [spf], "dmarc": [record]}})
    assert REGISTRY["2.1.10"](raw).status == status


def test_dmarc_includes_moera_domain(tmp_path):
    doms = [{"id": "x.nl", "isVerified": True, "supportedServices": ["Email"]},
            {"id": "x.onmicrosoft.com", "isVerified": True, "isInitial": True, "supportedServices": ["Email"]}]
    ok = "v=DMARC1; p=reject; rua=mailto:a@x.nl; ruf=mailto:a@x.nl"
    raw = make_raw(tmp_path, graph__domains=doms, dns__records={"x.nl": {"dmarc": ok}, "x.onmicrosoft.com": {"dmarc": []}})
    res = REGISTRY["2.1.10"](raw)
    assert res.status == "FAIL" and "x.onmicrosoft.com" in res.summary
    (tmp_path / "b").mkdir()
    raw = make_raw(tmp_path / "b", graph__domains=doms, dns__records={"x.nl": {"dmarc": ok}})
    assert REGISTRY["2.1.10"](raw).status == "MANUAL"  # oudere run: MOERA-domein niet opgehaald


@pytest.mark.parametrize("txt,extra,status", [
    (["v=spf1 mx include:spf.protection.outlook.com -all"], {}, "PASS"),
    (["v=spf1 include:mail.other.com ~all"], {}, "PASS"),  # CIS toetst de include-domeinen niet
    (["v=spf1 include:spf.protection.outlook.com ?all"], {}, "FAIL"),
    (["v=spf1 redirect=spf.x.com"], {"spfRedirect": {"domain": "spf.x.com", "txt": ["v=spf1 ip4:1.2.3.4 -all"]}}, "PASS"),
    (["v=spf1 redirect=spf.x.com"], {"spfRedirect": {"domain": "spf.x.com", "txt": ["v=spf1 ip4:1.2.3.4 +all"]}}, "FAIL"),
    (["v=spf1 -all", "v=spf1 mx -all"], {}, "FAIL"),
])
def test_spf_cis_criteria(tmp_path, txt, extra, status):
    raw = make_raw(tmp_path, graph__domains=[{"id": "x.nl", "isVerified": True, "supportedServices": ["Email"]}],
                   dns__records={"x.nl": {"txt": txt, **extra}})
    assert REGISTRY["2.1.8"](raw).status == status


def test_forwarding_rule_detected(tmp_path):
    raw = make_raw(tmp_path,
                   exo__hostedOutboundSpamFilterPolicies=[{"Identity": "Default", "AutoForwardingMode": "Off"}],
                   graph__domains=[{"id": "x.nl", "isVerified": True}],
                   exo__transportRules=[{"Name": "fwd", "State": "Enabled", "RedirectMessageTo": ["x@gmail.com"]},
                                        {"Name": "intern", "State": "Enabled", "RedirectMessageTo": ["a@x.nl"]}])
    res = REGISTRY["6.2.1"](raw)
    assert res.status == "FAIL" and res.evidence["redirectTransportRules"][0]["Name"] == "fwd"
    assert len(res.evidence["redirectTransportRules"]) == 1  # omleiden naar een eigen domein mag


def test_setting_check_global_policy(tmp_path):
    raw = make_raw(tmp_path, teams__meetingPolicies=[
        {"Identity": "Tag:Strict", "AllowCloudRecording": False},
        {"Identity": "Global", "AllowCloudRecording": True}])
    assert REGISTRY["8.5.9"](raw).status == "FAIL"


def test_guest_role_ids(tmp_path):
    raw = make_raw(tmp_path, graph__authorizationPolicy={"guestUserRoleId": "a0b1b346-4d3e-4e8b-98f8-753987be4970"})
    assert REGISTRY["5.1.6.2"](raw).status == "FAIL"


def test_all_automated_checks_report_error_without_data(tmp_path):
    """Iedere check moet zonder data netjes MissingDataset opgooien (wordt status ERROR), niet crashen."""
    from cisaudit.catalog import load_catalog
    from cisaudit.engine import _run_control
    raw = make_raw(tmp_path)
    for c in load_catalog().controls:
        r = _run_control(c, raw)
        assert r.status in ("ERROR", "MANUAL", "NOT_APPLICABLE"), c.id
        if r.status == "ERROR":
            assert r.summary.startswith("Gegevens niet beschikbaar"), f"{c.id}: {r.summary}"


def test_fabric_restricted_to_group_passes(tmp_path):
    from cisaudit.params import param
    title = param("fabric_settings")["9.1.1"]["title"]
    raw = make_raw(tmp_path, fabric__tenantSettings=[
        {"title": title, "enabled": True, "enabledSecurityGroups": [{"name": "Fabric-gasten"}]}])
    assert REGISTRY["9.1.1"](raw).status == "PASS"


def test_fabric_enabled_for_everyone_fails(tmp_path):
    from cisaudit.params import param
    title = param("fabric_settings")["9.1.1"]["title"]
    raw = make_raw(tmp_path, fabric__tenantSettings=[{"title": title, "enabled": True}])
    assert REGISTRY["9.1.1"](raw).status == "FAIL"


def test_permanent_admin_roles_fail_pim(tmp_path):
    ga = "62e90394-69f5-4237-9190-012177145e10"
    raw = make_raw(tmp_path,
                   graph__roleAssignmentScheduleInstances=[
                       {"roleDefinitionId": ga, "assignmentType": "Assigned", "principal": {"userPrincipalName": f"a{i}@x"}}
                       for i in range(3)],
                   graph__roleEligibilitySchedules=[{"roleDefinitionId": ga}])
    assert REGISTRY["5.3.1"](raw).status == "FAIL"


def test_dlp_test_mode_is_not_enforced(tmp_path):
    raw = make_raw(tmp_path, ipps__dlpPolicies=[{"Name": "x", "Mode": "TestWithNotifications", "Workload": "Teams"}])
    assert REGISTRY["3.2.1"](raw).status == "FAIL"
    assert REGISTRY["3.2.2"](raw).status == "FAIL"


def test_spo_guest_expiration_too_long(tmp_path):
    raw = make_raw(tmp_path, spo__tenant={"ExternalUserExpirationRequired": True, "ExternalUserExpireInDays": 60})
    assert REGISTRY["7.2.9"](raw).status == "FAIL"


def test_permissions_file_covers_collector_needs():
    from pathlib import Path
    perms = json.loads((Path(__file__).parents[1] / "setup" / "permissions.json").read_text())
    graph = {p["value"] for api in perms["resources"] if api["name"] == "Microsoft Graph" for p in api["applicationPermissions"]}
    assert {"Directory.Read.All", "Policy.Read.All", "SharePointTenantSettings.Read.All"} <= graph


def test_client_guide_lists_all_permissions():
    """De klanthandleiding moet gelijk lopen met setup/permissions.json."""
    from pathlib import Path
    root = Path(__file__).parents[1]
    perms = json.loads((root / "setup" / "permissions.json").read_text())
    guide = (root / "docs" / "klant-handleiding-app-registratie.md").read_text(encoding="utf-8")
    for api in perms["resources"]:
        for p in api["applicationPermissions"]:
            assert f"`{p['value']}`" in guide, p["value"]
    for r in perms["directoryRoles"]:
        assert r["name"] in guide


def _abt(timeout):
    return [{"displayName": "DefaultTimeoutPolicy", "definition": [json.dumps(
        {"ActivityBasedTimeoutPolicy": {"Version": 1, "ApplicationPolicies": [
            {"ApplicationId": "default", "WebSessionIdleTimeout": timeout}]}})]}]


AER = ca(displayName="Idle", grantControls=None, conditions={"applications": {"includeApplications": ["Office365"]},
                                                              "clientAppTypes": ["browser"]},
         sessionControls={"applicationEnforcedRestrictions": {"isEnabled": True}})
AER_ALL_CLIENTS = ca(displayName="Idle2", grantControls=None, conditions={"applications": {"includeApplications": ["Office365"]},
                                                                       "clientAppTypes": ["browser", "mobileAppsAndDesktopClients"]},
                     sessionControls={"applicationEnforcedRestrictions": {"isEnabled": True}})


@pytest.mark.parametrize("timeout,policies,status", [
    ("03:00:00", [AER], "PASS"),
    ("1.00:00:00", [AER], "FAIL"),          # 24 uur
    ("01:00:00", [ca()], "FAIL"),           # geen CA-beleid met app enforced restrictions
    (None, [AER], "FAIL"),                  # geen timeoutbeleid
    ("01:00:00", [AER_ALL_CLIENTS], "FAIL"),  # CIS: alleen client-app Browser
])
def test_idle_session_timeout(tmp_path, timeout, policies, status):
    raw = make_raw(tmp_path, graph__activityBasedTimeoutPolicies=_abt(timeout) if timeout else [],
                   graph__conditionalAccessPolicies=policies)
    assert REGISTRY["1.3.2"](raw).status == status


def test_idle_session_timeout_falls_back_to_sharepoint(tmp_path):
    raw = make_raw(tmp_path, graph__sharepointSettings={"idleSessionSignOut": {"isEnabled": True, "signOutAfterInSeconds": 3600}})
    assert REGISTRY["1.3.2"](raw).status == "PASS"


@pytest.mark.parametrize("sps,status", [
    ([{"displayName": "Microsoft 365 on the web", "accountEnabled": False}], "PASS"),
    ([{"displayName": "Microsoft 365 on the web", "accountEnabled": True}], "FAIL"),
    ([], "FAIL"),                           # service principal ontbreekt = standaard aan
])
def test_third_party_storage(tmp_path, sps, status):
    assert REGISTRY["1.3.7"](make_raw(tmp_path, graph__thirdPartyStorage=sps)).status == status


def _b2b(dom):
    return {"id": "x", "definition": {"B2BManagementPolicy": {"InvitationsAllowedAndBlockedDomainsPolicy": dom}}}


@pytest.mark.parametrize("data,status", [
    (_b2b({"AllowedDomains": ["partner.nl"]}), "PASS"),
    (_b2b({"BlockedDomains": ["gmail.com"]}), "FAIL"),
    (_b2b({}), "FAIL"),
    ({"id": "x", "definition": json.dumps({"B2BManagementPolicy": {"InvitationsAllowedAndBlockedDomainsPolicy": {"AllowedDomains": ["a.nl"]}}})}, "PASS"),
])
def test_invitations_allowed_domains(tmp_path, data, status):
    assert REGISTRY["5.1.6.1"](make_raw(tmp_path, graph__b2bManagementPolicy=data)).status == status


def test_invitations_allowed_domains_fetch_error_is_manual(tmp_path):
    raw = RawData(tmp_path, {"datasets": [{"dataset": "graph.b2bManagementPolicy", "success": False, "error": "BadRequest"}]})
    assert REGISTRY["5.1.6.1"](raw).status == "MANUAL"


@pytest.mark.parametrize("flags,status", [([True, True], "PASS"), ([True, False], "FAIL"), ([False, False], "FAIL")])
def test_sspr_all_users(tmp_path, flags, status):
    users = [{"userPrincipalName": f"u{i}@x.nl", "userType": "member", "isSsprEnabled": f} for i, f in enumerate(flags)]
    users.append({"userPrincipalName": "gast#EXT#@x.nl", "userType": "guest", "isSsprEnabled": False})
    assert REGISTRY["5.2.4.1"](make_raw(tmp_path, graph__userRegistrationDetails=users)).status == status


def _alert(threat, **kw):
    a = {"Name": f"{threat} VIP", "ThreatType": threat, "Severity": "High", "Filter": "(Mail.Direction -eq 'Inbound')",
         "RecipientTags": ["Priority account"], "NotificationEnabled": True, "NotifyUser": ["soc@x.nl"], "Disabled": False}
    a.update(kw)
    return a


@pytest.mark.parametrize("enabled,alerts,status", [
    (True, [_alert("Phish"), _alert("Malware")], "PASS"),
    (True, [_alert("Phish")], "FAIL"),                                   # geen malware-waarschuwing
    (True, [_alert("Phish"), _alert("Malware", Severity="Medium")], "FAIL"),
    (True, [_alert("Phish"), _alert("Malware", Disabled=True)], "FAIL"),
    (False, [_alert("Phish"), _alert("Malware")], "FAIL"),
])
def test_priority_account_protection(tmp_path, enabled, alerts, status):
    raw = make_raw(tmp_path, exo__emailTenantSettings={"EnablePriorityAccountProtection": enabled}, ipps__protectionAlerts=alerts)
    assert REGISTRY["2.4.1"](raw).status == status


def test_priority_account_protection_without_alerts_dataset_is_manual(tmp_path):
    raw = make_raw(tmp_path, exo__emailTenantSettings={"EnablePriorityAccountProtection": True})
    assert REGISTRY["2.4.1"](raw).status == "MANUAL"


def test_spo_checks_fall_back_to_spo_tenant(tmp_path):
    raw = RawData(tmp_path, {"datasets": [{"dataset": "graph.sharepointSettings", "success": False, "skipped": True,
                                           "error": "scope niet gevraagd"}]})
    (tmp_path / "spo.tenant.json").write_text(json.dumps({"data": {
        "LegacyAuthProtocolsEnabled": False, "SharingCapability": "ExternalUserAndGuestSharing",
        "SharingDomainRestrictionMode": "AllowList", "SharingAllowedDomainList": "partner.nl",
        "SharingBlockedDomainList": "", "PreventExternalUsersFromResharing": True}}))
    assert REGISTRY["7.2.1"](raw).status == "PASS"
    assert REGISTRY["7.2.3"](raw).status == "FAIL"
    assert REGISTRY["7.2.5"](raw).status == "PASS"
    assert REGISTRY["7.2.6"](raw).status == "PASS"


def test_spo_checks_manual_when_both_missing(tmp_path):
    from cisaudit.catalog import load_catalog
    from cisaudit.engine import _run_control
    raw = RawData(tmp_path, {"datasets": [{"dataset": "graph.sharepointSettings", "success": False, "skipped": True,
                                           "error": "scope niet gevraagd"}]})
    ctl = next(c for c in load_catalog().controls if c.id == "7.2.1")
    assert _run_control(ctl, raw).status == "MANUAL"


def test_nested_powershell_array_is_unwrapped(tmp_path):
    """Zip van Sher (2026-12-03): graph.thirdPartyStorage als [[{...}]]."""
    sp = [[{"appId": "c1f33bc0-bdb4-4248-ba9b-096807ddb43e", "displayName": "Office Online Third Party Storage",
            "accountEnabled": False}]]
    assert REGISTRY["1.3.7"](make_raw(tmp_path, graph__thirdPartyStorage=sp)).status == "PASS"


def test_invitations_wrong_legacy_policy_is_manual(tmp_path):
    data = {"id": ["a", "b"], "definition": {"OnPremAuthenticationFlowPolicy": {"Version": 2}}}
    assert REGISTRY["5.1.6.1"](make_raw(tmp_path, graph__b2bManagementPolicy=data)).status == "MANUAL"


@pytest.mark.parametrize("sms,voice,email,status", [
    ("disabled", "disabled", "enabled", "PASS"),   # e-mail telt hier niet mee (aparte control 5.2.3.7)
    ("enabled", "disabled", "disabled", "FAIL"),
    ("disabled", "enabled", "disabled", "FAIL"),
])
def test_weak_methods_only_sms_and_voice(tmp_path, sms, voice, email, status):
    pol = {"authenticationMethodConfigurations": [{"id": "Sms", "state": sms}, {"id": "Voice", "state": voice},
                                                  {"id": "Email", "state": email}]}
    assert REGISTRY["5.2.3.5"](make_raw(tmp_path, graph__authenticationMethodsPolicy=pol)).status == status


CIS15 = ["62e90394-69f5-4237-9190-012177145e10", "e8611ab8-c189-46e8-94e1-60213ab1f814", "7be44c8a-adaf-4e2a-84d6-ab2649e08a13",
         "194ae4cb-b126-40b2-bd5b-6091b380977d", "b1be1c3e-b65d-4f19-8427-f6fa0d97feb9", "29232cdf-9323-42fd-ade2-1d097af3e4de",
         "f28a1f50-f6e7-4571-818b-6a12f2af6b6c", "fe930be7-5e62-47db-91af-98c3a49a38b1", "729827e3-9c14-49f7-bb1b-9608f156bbb8",
         "c4e39bd9-1100-46d3-8c65-fb160da0071f", "9b895d92-2cd3-44c7-9d02-a6ac2d5ea5c3", "158c047a-c907-4556-b7ef-446551a6b5f7",
         "b0f54661-2d74-4c50-afa3-1ec803f12efe", "f2ef992c-3afb-46b9-b7cf-a126ee74c451", "966707d0-3269-4727-9be2-8c3a10f19b9d"]


@pytest.mark.parametrize("roles,status", [(CIS15, "PASS"), (CIS15[:13], "FAIL")])  # zonder Global Reader / Password Admin
def test_admin_mfa_needs_all_15_cis_roles(tmp_path, roles, status):
    p = ca(conditions={"users": {"includeRoles": roles}, "applications": {"includeApplications": ["All"]}, "clientAppTypes": ["all"]})
    assert REGISTRY["5.2.2.1"](make_raw(tmp_path, graph__conditionalAccessPolicies=[p])).status == status


@pytest.mark.parametrize("freq,status", [({"isEnabled": True, "frequencyInterval": "everyTime"}, "PASS"), (None, "FAIL")])
def test_user_risk_requires_every_time(tmp_path, freq, status):
    p = ca(conditions={"users": {"includeUsers": ["All"]}, "applications": {"includeApplications": ["All"]}, "userRiskLevels": ["high"]},
           grantControls={"operator": "AND", "builtInControls": ["mfa", "passwordChange"]},
           sessionControls={"signInFrequency": freq} if freq else {})
    assert REGISTRY["5.2.2.6"](make_raw(tmp_path, graph__conditionalAccessPolicies=[p])).status == status


@pytest.mark.parametrize("ext,intl,day,action,status", [
    (500, 1000, 1000, "BlockUser", "PASS"), (100, 500, 500, "BlockUser", "PASS"),
    (0, 0, 0, "BlockUser", "FAIL"), (1000, 1000, 1000, "BlockUser", "FAIL"), (500, 1000, 1000, "BlockUserForToday", "FAIL")])
def test_outbound_limits_cis_values(tmp_path, ext, intl, day, action, status):
    pol = {"Identity": "Default", "IsDefault": True, "RecipientLimitExternalPerHour": ext, "RecipientLimitInternalPerHour": intl,
           "RecipientLimitPerDay": day, "ActionWhenThresholdReached": action, "NotifyOutboundSpamRecipients": ["soc@x.nl"]}
    assert REGISTRY["2.1.15"](make_raw(tmp_path, exo__hostedOutboundSpamFilterPolicies=[pol])).status == status


@pytest.mark.parametrize("enabled,status", [(False, "PASS"), (True, "FAIL")])
def test_calendar_sharing_default_policy(tmp_path, enabled, status):
    pols = [{"Identity": "Default Sharing Policy", "Default": True, "Enabled": enabled, "Domains": ["partner.nl:CalendarSharingFreeBusySimple"]}]
    assert REGISTRY["1.3.3"](make_raw(tmp_path, exo__sharingPolicies=pols)).status == status


def test_admin_scope_ignores_reader_roles(tmp_path):
    roles = [{"roleDisplayName": "Message Center Reader", "roleTemplateId": "x", "members": [{"userPrincipalName": "a@x.nl", "onPremisesSyncEnabled": True}]}]
    assert REGISTRY["1.1.1"](make_raw(tmp_path, graph__privilegedRoleMembers=roles)).status == "PASS"


@pytest.mark.parametrize("quota,status", [(10, "PASS"), (5, "PASS"), (11, "FAIL"), (20, "FAIL"), (50, "FAIL")])
def test_device_quota_cis_v7(tmp_path, quota, status):
    # CIS v7.0.0: 10 of minder
    assert REGISTRY["5.1.4.2"](make_raw(tmp_path, graph__deviceRegistrationPolicy={"userDeviceQuota": quota})).status == status


def test_dlp_copilot_location_as_string(tmp_path):
    """Sher (2026-12-03): Locations als één JSON-string i.p.v. een lijst."""
    pol = {"Name": "Default DLP policy - Protect sensitive M365 Copilot interactions", "Mode": "Enable", "Enabled": True,
           "Workload": "Exchange, SharePoint, OneDriveForBusiness, Applications",
           "Locations": '[{"Workload":"Applications","Location":"Copilot.M365","Inclusions":[{"Type":"Tenant","Identity":"All"}]}]',
           "ExchangeLocation": None, "TeamsLocation": None}
    raw = make_raw(tmp_path, ipps__dlpPolicies=[pol])
    assert REGISTRY["3.2.3"](raw).status == "PASS"
    # CIS 3.2.1: een locatie Exchange/SharePoint/OneDrive/Teams moet gedefinieerd zijn; alleen Copilot is niet genoeg
    assert REGISTRY["3.2.1"](raw).status == "FAIL"


@pytest.mark.parametrize("zap,rules,status,word", [
    (True, [], "PASS", "zonder uitzonderingen"),
    (True, [{"ExceptIfSentToMemberOf": ["VIP"]}], "PASS", "1 uitzondering"),
    (False, [], "FAIL", "uit"),
])
def test_teams_zap_with_rule_exceptions(tmp_path, zap, rules, status, word):
    r = REGISTRY["2.4.4"](make_raw(tmp_path, exo__teamsProtectionPolicy={"ZapEnabled": zap}, exo__teamsProtectionPolicyRule=rules))
    assert r.status == status and word in r.summary


# ------------------------------------------------------------- CIS v7.0.0-audits (3 december 2026)
@pytest.mark.parametrize("val,status", [(False, "PASS"), (True, "FAIL")])
def test_users_cannot_create_security_groups(tmp_path, val, status):
    raw = make_raw(tmp_path, graph__authorizationPolicy={"defaultUserRolePermissions": {"allowedToCreateSecurityGroups": val}})
    assert REGISTRY["5.1.3.1"](raw).status == status


@pytest.mark.parametrize("grants,status", [
    (["ManagePermissionGrantsForSelf.microsoft-user-default-low"], "FAIL"),
    (["ManagePermissionGrantsForSelf.microsoft-user-default-legacy"], "FAIL"),
    (["ManagePermissionGrantsForSelf.custom-policy"], "PASS"),      # CIS faalt alleen op low en legacy
    ([], "PASS"),
])
def test_user_consent_cis_values(tmp_path, grants, status):
    raw = make_raw(tmp_path, graph__authorizationPolicy={"defaultUserRolePermissions": {"permissionGrantPoliciesAssigned": grants}})
    assert REGISTRY["5.1.5.1"](raw).status == status


def test_admin_consent_only_is_enabled(tmp_path):
    raw = make_raw(tmp_path, graph__adminConsentRequestPolicy={"isEnabled": True, "reviewers": []})
    assert REGISTRY["5.1.5.2"](raw).status == "PASS"


def _amp(app, sp, enabled=True):
    return {"isEnabled": enabled, "applicationRestrictions": {"passwordCredentials": app},
            "servicePrincipalRestrictions": {"passwordCredentials": sp}}


R_OK = {"restrictionType": "passwordLifetime", "state": "enabled", "maxLifetime": "P90D",
        "restrictForAppsCreatedAfterDateTime": "0001-01-01T00:00:00Z"}


@pytest.mark.parametrize("app,sp,status", [
    ([R_OK], [R_OK], "PASS"),
    ([R_OK], [], "FAIL"),                                               # service principals niet beperkt
    ([{**R_OK, "maxLifetime": "P365D"}], [R_OK], "FAIL"),
    ([{**R_OK, "restrictForAppsCreatedAfterDateTime": "2099-01-01T00:00:00Z"}], [R_OK], "FAIL"),
    ([{**R_OK, "restrictForAppsCreatedAfterDateTime": "2020-01-01T00:00:00Z"}], [R_OK], "PASS"),
])
def test_app_password_lifetime_both_parts(tmp_path, app, sp, status):
    assert REGISTRY["5.1.5.4"](make_raw(tmp_path, graph__appManagementPolicy=_amp(app, sp))).status == status


def test_b2b_empty_allowed_domains_is_compliant(tmp_path):
    assert REGISTRY["5.1.6.1"](make_raw(tmp_path, graph__b2bManagementPolicy=_b2b({"AllowedDomains": []}))).status == "PASS"


def _ga_member(kind, i):
    return {"@odata.type": f"#microsoft.graph.{kind}", "id": f"{kind}{i}", "userPrincipalName": f"u{i}@x.nl", "displayName": f"g{i}"}


def test_global_admin_count_includes_group_members(tmp_path):
    raw = make_raw(tmp_path, graph__privilegedRoleMembers=[{"roleTemplateId": "62e90394-69f5-4237-9190-012177145e10",
                                                            "members": [_ga_member("user", 1), _ga_member("group", 9)]}],
                   graph__roleGroupMembers=[{"groupId": "group9", "members": [_ga_member("user", i) for i in range(2, 6)]}])
    res = REGISTRY["1.1.3"](raw)
    assert res.status == "FAIL" and res.evidence["count"] == 5


def _assign(role, kind, atype, end=None, who="a@x.nl"):
    return {"roleDefinitionId": role, "assignmentType": atype, "endDateTime": end,
            "principal": {"@odata.type": f"#microsoft.graph.{kind}", "userPrincipalName": who, "displayName": who}}


GA_ID = "62e90394-69f5-4237-9190-012177145e10"
EXA_ID = "29232cdf-9323-42fd-ade2-1d097af3e4de"


@pytest.mark.parametrize("assignments,status", [
    ([_assign(GA_ID, "user", "Assigned", who="bg1"), _assign(GA_ID, "user", "Assigned", who="bg2"),
      _assign(EXA_ID, "user", "Activated")], "PASS"),
    ([_assign(GA_ID, "user", "Assigned", who=f"bg{i}") for i in range(3)], "FAIL"),   # meer dan 2 permanente GA
    ([_assign(EXA_ID, "user", "Assigned")], "FAIL"),
    ([_assign(EXA_ID, "servicePrincipal", "Assigned")], "FAIL"),                        # geen einddatum
    ([_assign(EXA_ID, "servicePrincipal", "Assigned", end="2027-01-01T00:00:00Z")], "PASS"),
])
def test_privileged_assignments_activated(tmp_path, assignments, status):
    raw = make_raw(tmp_path, graph__roleAssignmentScheduleInstances=assignments,
                   graph__privilegedRoleDefinitions=[{"id": GA_ID, "displayName": "Global Administrator"},
                                                     {"id": EXA_ID, "displayName": "Exchange Administrator"}])
    assert REGISTRY["5.3.1"](raw).status == status


def _review(query, decision="Deny", **settings):
    st = {"mailNotificationsEnabled": True, "reminderNotificationsEnabled": True, "justificationRequiredOnApproval": True,
          "autoApplyDecisionsEnabled": True, "defaultDecision": decision, "instanceDurationInDays": 14,
          "recurrence": {"pattern": {"type": "absoluteMonthly"}, "range": {"type": "noEnd", "startDate": "2026-01-01"}}}
    st.update(settings)
    return {"displayName": "r", "reviewers": [{"query": "/users/x"}], "settings": st,
            "scope": {"principalScopes": [{"query": "/v1.0/users"}, {"query": "/v1.0/groups"}],
                      "resourceScopes": [{"query": query}]}}


@pytest.mark.parametrize("review,status", [
    (_review("/users?$filter=(userType eq 'Guest')"), "PASS"),
    (_review("/users?$filter=(userType eq 'Guest')", instanceDurationInDays=30), "FAIL"),
    (_review("/users?$filter=(userType eq 'Guest')", decision="None"), "FAIL"),
])
def test_guest_access_reviews_cis(tmp_path, review, status):
    assert REGISTRY["5.3.2"](make_raw(tmp_path, graph__accessReviews=[review])).status == status


def test_role_access_reviews_need_all_six(tmp_path):
    from cisaudit.checks.pim import REVIEW_ROLES
    reviews = [_review(f"/roleManagement/directory/roleDefinitions/{r}", decision="None") for r in REVIEW_ROLES]
    assert REGISTRY["5.3.3"](make_raw(tmp_path, graph__accessReviews=reviews)).status == "PASS"
    (tmp_path / "b").mkdir()
    assert REGISTRY["5.3.3"](make_raw(tmp_path / "b", graph__accessReviews=reviews[:5])).status == "FAIL"


def _phish(**kw):
    p = {"Identity": "CIS", "Enabled": True, "PhishThresholdLevel": 3, "TargetedUsersToProtect": ["ceo;ceo@x.nl"],
         **{k: v for k, v in __import__("cisaudit.checks.defender", fromlist=["x"]).ANTIPHISH_WANT.items()}}
    p.update(kw)
    return p


@pytest.mark.parametrize("pol,rules,status", [
    (_phish(), [{"AntiPhishPolicy": "CIS", "State": "Enabled", "RecipientDomainIs": ["x.nl"]}], "PASS"),
    (_phish(), [{"AntiPhishPolicy": "CIS", "State": "Disabled", "RecipientDomainIs": ["x.nl"]}], "FAIL"),
    (_phish(), [], "FAIL"),                                               # geen regel
    (_phish(HonorDmarcPolicy=False), [{"AntiPhishPolicy": "CIS", "State": "Enabled", "RecipientDomainIs": ["x.nl"]}], "FAIL"),
    (_phish(TargetedUsersToProtect=[]), [{"AntiPhishPolicy": "CIS", "State": "Enabled", "RecipientDomainIs": ["x.nl"]}], "FAIL"),
])
def test_anti_phishing_cis_fields(tmp_path, pol, rules, status):
    raw = make_raw(tmp_path, exo__antiPhishPolicies=[pol], exo__antiPhishRules=rules)
    assert REGISTRY["2.1.7"](raw).status == status


def test_common_attachment_filter_needs_53_types(tmp_path):
    from cisaudit.params import param
    types = list(param("common_attachment_types"))
    raw = make_raw(tmp_path, exo__malwareFilterPolicies=[{"Identity": "Default", "EnableFileFilter": True, "FileTypes": types}])
    assert REGISTRY["2.1.2"](raw).status == "PASS"
    (tmp_path / "b").mkdir()
    raw = make_raw(tmp_path / "b", exo__malwareFilterPolicies=[{"Identity": "Default", "EnableFileFilter": True, "FileTypes": types[1:]}])
    assert REGISTRY["2.1.2"](raw).status == "FAIL"


@pytest.mark.parametrize("missing,state,status", [(0, "Enabled", "PASS"), (18, "Enabled", "PASS"), (19, "Enabled", "FAIL"),
                                                  (0, "Disabled", "FAIL")])
def test_comprehensive_attachment_filter_90_percent(tmp_path, missing, state, status):
    from cisaudit.params import param
    types = list(param("comprehensive_attachment_types"))[missing:]
    raw = make_raw(tmp_path, exo__malwareFilterPolicies=[{"Identity": "CIS", "EnableFileFilter": True, "FileTypes": types}],
                   exo__malwareFilterRules=[{"MalwareFilterPolicy": "CIS", "State": state}])
    assert REGISTRY["2.1.11"](raw).status == status


@pytest.mark.parametrize("presets,rules,status", [
    # Strict preset heeft voorrang op een aangepast beleid dat niet voldoet
    ([{"Identity": "Strict Preset Security Policy", "State": "Enabled"}], [{"SafeAttachmentPolicy": "Custom", "State": "Enabled", "Priority": 0}], "PASS"),
    ([], [{"SafeAttachmentPolicy": "Custom", "State": "Enabled", "Priority": 0}], "FAIL"),
    ([], [], "PASS"),                                                       # alleen het ingebouwde beleid
])
def test_safe_attachments_highest_priority(tmp_path, presets, rules, status):
    pols = [{"Name": "Strict Preset Security Policy1", "Enable": True, "Action": "Block", "QuarantineTag": "AdminOnlyAccessPolicy"},
            {"Name": "Custom", "Enable": True, "Action": "DynamicDelivery", "QuarantineTag": "AdminOnlyAccessPolicy"},
            {"Name": "Built-In Protection Policy", "Enable": True, "Action": "Block", "QuarantineTag": "AdminOnlyAccessPolicy"}]
    raw = make_raw(tmp_path, exo__safeAttachmentPolicies=pols, exo__safeAttachmentRules=rules,
                   exo__presetPolicyRules={"eop": [], "atp": presets})
    assert REGISTRY["2.1.4"](raw).status == status


@pytest.mark.parametrize("eop,atp,status", [
    ({"Identity": "Strict Preset Security Policy", "State": "Enabled", "SentToMemberOf": ["VIP"]},
     {"Identity": "Strict Preset Security Policy", "State": "Enabled", "SentTo": ["ceo@x.nl"]}, "PASS"),
    ({"Identity": "Strict Preset Security Policy", "State": "Enabled", "SentToMemberOf": ["VIP"]}, None, "FAIL"),
    ({"Identity": "Strict Preset Security Policy", "State": "Enabled"},
     {"Identity": "Strict Preset Security Policy", "State": "Enabled", "SentTo": ["ceo@x.nl"]}, "FAIL"),
])
def test_strict_preset_rules(tmp_path, eop, atp, status):
    raw = make_raw(tmp_path, exo__presetPolicyRules={"eop": [eop], "atp": [atp] if atp else []})
    assert REGISTRY["2.4.2"](raw).status == status


def test_security_reporting_all_fields(tmp_path):
    sub = {"ReportJunkToCustomizedAddress": True, "ReportNotJunkToCustomizedAddress": True, "ReportPhishToCustomizedAddress": True,
           "ReportJunkAddresses": ["soc@x.nl"], "ReportNotJunkAddresses": ["soc@x.nl"], "ReportPhishAddresses": ["soc@x.nl"],
           "ReportChatMessageEnabled": False, "ReportChatMessageToCustomizedAddressEnabled": True}
    msg = [{"Identity": "Global", "AllowSecurityEndUserReporting": True}]
    assert REGISTRY["8.6.1"](make_raw(tmp_path, teams__messagingPolicies=msg, exo__reportSubmissionPolicy=sub)).status == "PASS"
    (tmp_path / "b").mkdir()
    sub["ReportChatMessageEnabled"] = True
    assert REGISTRY["8.6.1"](make_raw(tmp_path / "b", teams__messagingPolicies=msg, exo__reportSubmissionPolicy=sub)).status == "FAIL"


@pytest.mark.parametrize("pol,fed,status", [
    ({"EnableFederationAccess": False}, {"AllowFederatedUsers": True, "AllowAllKnownDomains": True}, "PASS"),
    ({"EnableFederationAccess": True}, {"AllowFederatedUsers": True, "AllowAllKnownDomains": True}, "FAIL"),
    ({"EnableFederationAccess": True}, {"AllowFederatedUsers": True, "AllowAllKnownDomains": False,
                                        "AllowedDomainsList": [], "AllowedDomainsRaw": ""}, "PASS"),   # alles geblokkeerd
])
def test_teams_external_domains_cis(tmp_path, pol, fed, status):
    raw = make_raw(tmp_path, teams__externalAccessPolicy=pol, teams__federationConfiguration=fed)
    assert REGISTRY["8.2.1"](raw).status == status


def test_teams_inbound_needs_inbound_flag(tmp_path):
    raw = make_raw(tmp_path, teams__externalAccessPolicy={"EnableTeamsConsumerInbound": True},
                   teams__federationConfiguration={"AllowTeamsConsumer": False, "AllowTeamsConsumerInbound": True})
    assert REGISTRY["8.2.3"](raw).status == "FAIL"


@pytest.mark.parametrize("val,status", [("EnabledExceptAnonymous", "PASS"), ("EnabledInMeetingOnlyForAllExceptAnonymous", "PASS"),
                                        ("Disabled", "PASS"), ("Enabled", "FAIL"), ("EnabledInMeetingOnlyForAll", "FAIL")])
def test_teams_meeting_chat_values(tmp_path, val, status):
    raw = make_raw(tmp_path, teams__meetingPolicies=[{"Identity": "Global", "MeetingChatEnabledType": val}])
    assert REGISTRY["8.5.5"](raw).status == status


@pytest.mark.parametrize("cap,mode,domains,status", [
    ("Disabled", "None", "", "PASS"), ("ExternalUserSharingOnly", "AllowList", "partner.nl", "PASS"),
    ("ExternalUserSharingOnly", "AllowList", "", "FAIL"), ("ExternalUserSharingOnly", "BlockList", "gmail.com", "FAIL")])
def test_spo_external_sharing_restricted(tmp_path, cap, mode, domains, status):
    raw = make_raw(tmp_path, graph__sharepointSettings={"sharingCapability": cap, "sharingDomainRestrictionMode": mode,
                                                        "sharingAllowedDomainList": domains.split()})
    assert REGISTRY["7.2.6"](raw).status == status


@pytest.mark.parametrize("tenant,status", [
    ({"SharingCapability": "Disabled"}, "PASS"),
    ({"SharingCapability": "ExternalUserSharingOnly", "WhoCanShareAuthenticatedGuestAllowList": ["c0ffee00-0000-0000-0000-000000000001"]}, "PASS"),
    ({"SharingCapability": "ExternalUserSharingOnly", "WhoCanShareAuthenticatedGuestAllowList": []}, "FAIL"),
    ({"SharingCapability": "ExternalUserSharingOnly"}, "MANUAL"),          # oudere run
])
def test_spo_sharing_security_group(tmp_path, tenant, status):
    assert REGISTRY["7.2.8"](make_raw(tmp_path, spo__tenant=tenant)).status == status


def _locs():
    return [{"id": "office", "@odata.type": "#microsoft.graph.ipNamedLocation", "isTrusted": True, "ipRanges": [{"cidrAddress": "1.2.3.4/32"}]},
            {"id": "bad", "@odata.type": "#microsoft.graph.countryNamedLocation", "isTrusted": False, "countriesAndRegions": ["KP"]}]


def test_named_location_and_geo_block(tmp_path):
    p = ca(displayName="geo", grantControls={"operator": "OR", "builtInControls": ["block"]},
           conditions={"users": {"includeUsers": ["All"]}, "applications": {"includeApplications": ["All"]},
                       "locations": {"includeLocations": ["bad"], "excludeLocations": ["AllTrusted"]}})
    raw = make_raw(tmp_path, graph__namedLocations=_locs(), graph__conditionalAccessPolicies=[p])
    assert REGISTRY["5.2.2.14"](raw).status == "PASS"   # geen beleid nodig dat de locatie gebruikt
    assert REGISTRY["5.2.2.15"](raw).status == "PASS"


@pytest.mark.parametrize("freq,status", [({"isEnabled": True, "frequencyInterval": "timeBased", "type": "days", "value": 7}, "PASS"),
                                         ({"isEnabled": True, "frequencyInterval": "timeBased", "type": "hours", "value": 20}, "PASS"),
                                         ({"isEnabled": True, "frequencyInterval": "timeBased", "type": "days", "value": 14}, "FAIL")])
def test_periodic_reauth_max_7_days(tmp_path, freq, status):
    p = ca(sessionControls={"signInFrequency": freq})
    assert REGISTRY["5.2.2.13"](make_raw(tmp_path, graph__conditionalAccessPolicies=[p])).status == status


@pytest.mark.parametrize("controls,operator,status", [(["compliantDevice"], "OR", "PASS"),
                                                      (["compliantDevice", "domainJoinedDevice"], "OR", "PASS"),
                                                      (["domainJoinedDevice"], "OR", "FAIL"),
                                                      (["compliantDevice", "mfa"], "OR", "FAIL"),
                                                      (["compliantDevice", "domainJoinedDevice"], "AND", "FAIL")])
def test_managed_device_cis(tmp_path, controls, operator, status):
    p = ca(grantControls={"operator": operator, "builtInControls": controls})
    assert REGISTRY["5.2.2.9"](make_raw(tmp_path, graph__conditionalAccessPolicies=[p])).status == status


def test_token_protection_cis(tmp_path):
    p = ca(sessionControls={"secureSignInSession": {"isEnabled": True}},
           conditions={"users": {"includeUsers": ["All"]},
                       "applications": {"includeApplications": ["00000002-0000-0ff1-ce00-000000000000",
                                                                "00000003-0000-0ff1-ce00-000000000000",
                                                                "cc15fd57-2c6c-4117-a88c-83b1d56b4bbe"]},
                       "platforms": {"includePlatforms": ["windows"]}, "clientAppTypes": ["mobileAppsAndDesktopClients"]})
    assert REGISTRY["5.2.2.16"](make_raw(tmp_path, graph__conditionalAccessPolicies=[p])).status == "PASS"
    (tmp_path / "b").mkdir()
    p["conditions"]["clientAppTypes"] = ["all"]
    assert REGISTRY["5.2.2.16"](make_raw(tmp_path / "b", graph__conditionalAccessPolicies=[p])).status == "FAIL"


def test_enrollment_restrictions_cis_platforms(tmp_path):
    blocked = {"personalDeviceEnrollmentBlocked": True}
    cfg = {"id": "x_DefaultPlatformRestrictions", "priority": 0,
           **{k: blocked for k in ("windowsRestriction", "iosRestriction", "androidForWorkRestriction", "macOSRestriction", "androidRestriction")}}
    assert REGISTRY["4.2"](make_raw(tmp_path, graph__enrollmentRestrictions=[cfg])).status == "PASS"
    (tmp_path / "b").mkdir()
    cfg["iosRestriction"] = {"personalDeviceEnrollmentBlocked": False, "platformBlocked": True}  # platform geblokkeerd telt ook
    del cfg["androidForWorkRestriction"]                                                       # v1.0-run
    assert REGISTRY["4.2"](make_raw(tmp_path / "b", graph__enrollmentRestrictions=[cfg])).status == "MANUAL"


def test_outlook_addins_only_default_policy(tmp_path):
    pols = [{"Identity": "Default Role Assignment Policy", "IsDefault": True, "AssignedRoles": ["MyBaseOptions"]},
            {"Identity": "Extra", "IsDefault": False, "AssignedRoles": ["My Custom Apps"]}]
    assert REGISTRY["6.3.1"](make_raw(tmp_path, exo__roleAssignmentPolicies=pols)).status == "PASS"


def test_mfa_all_users_with_platform_condition_is_manual(tmp_path):
    p = ca(conditions={"users": {"includeUsers": ["All"]}, "applications": {"includeApplications": ["All"]},
                       "platforms": {"includePlatforms": ["android"]}})
    assert REGISTRY["5.2.2.2"](make_raw(tmp_path, graph__conditionalAccessPolicies=[p])).status == "MANUAL"


# ------------------------------------------------------------- 5.3.x licentie
def _sku(part, plans, status="Enabled", enabled=10):
    return {"skuId": part + "-id", "skuPartNumber": part, "capabilityStatus": status,
            "prepaidUnits": {"enabled": enabled},
            "servicePlans": [{"servicePlanName": n, "provisioningStatus": "Success"} for n in plans]}


@pytest.mark.parametrize("cid", ["5.3.1", "5.3.2", "5.3.3", "5.3.4", "5.3.5"])
def test_pim_without_p2_is_fail(tmp_path, cid):
    """Alleen Entra ID P1: Voldoet niet met feitelijke reden, en de SKU-data is de bron (dus bewijs)."""
    raw = make_raw(tmp_path, graph__subscribedSkus=[_sku("O365_BUSINESS_PREMIUM", ["AAD_PREMIUM", "EXCHANGE_S_STANDARD"])])
    r = REGISTRY[cid](raw)
    assert r.status == "FAIL" and "Geen Entra ID P2- of ID Governance-licentie" in r.summary
    assert raw.accessed == ["graph.subscribedSkus"]


@pytest.mark.parametrize("skus", [
    [_sku("SPE_E5", ["AAD_PREMIUM", "AAD_PREMIUM_P2"])],
    [_sku("Microsoft_Entra_ID_Governance", ["Entra_Identity_Governance"])],
])
def test_pim_with_p2_runs_check(tmp_path, skus):
    raw = make_raw(tmp_path, graph__subscribedSkus=skus)
    with pytest.raises(MissingDataset):  # licentie aanwezig: de echte check draait (en mist hier PIM-data)
        REGISTRY["5.3.4"](raw)


def test_pim_p2_inactive_counts_as_absent(tmp_path):
    raw = make_raw(tmp_path, graph__subscribedSkus=[
        _sku("AAD_PREMIUM_P2", ["AAD_PREMIUM_P2"], status="Suspended"),
        _sku("EMSPREMIUM", ["AAD_PREMIUM_P2"], enabled=0)])
    assert REGISTRY["5.3.2"](raw).status == "FAIL"


@pytest.mark.parametrize("skus", [None, [{"skuId": "x", "skuPartNumber": "SPE_E3"}],
                                  {"skuId": None, "skuPartNumber": None}])
def test_pim_licence_unknown_keeps_behaviour(tmp_path, skus):
    """Geen SKU-data, of een oude run zonder servicePlans: gedrag blijft zoals het was."""
    raw = make_raw(tmp_path) if skus is None else make_raw(tmp_path, graph__subscribedSkus=skus)
    with pytest.raises(MissingDataset):
        REGISTRY["5.3.4"](raw)
    assert "graph.subscribedSkus" not in raw.accessed


# ------------------------------------------------------------- 9.1.x geen Fabric
NO_SIGNUP = {"allowedToSignUpEmailBasedSubscriptions": False}


def test_fabric_absent_is_not_applicable(tmp_path):
    raw = make_raw(tmp_path, graph__authorizationPolicy=NO_SIGNUP,
                   graph__subscribedSkus=[_sku("SPE_E3", ["AAD_PREMIUM", "EXCHANGE_S_ENTERPRISE"])])
    r = REGISTRY["9.1.4"](raw)
    assert r.status == "NOT_APPLICABLE" and "Geen Power BI- of Fabric-licentie" in r.summary
    assert set(raw.accessed) == {"graph.subscribedSkus", "graph.authorizationPolicy"}


@pytest.mark.parametrize("plans", [["BI_AZURE_P0"], ["BI_AZURE_P2"], ["POWER_BI_STANDARD"], ["PBI_PREMIUM_P1_ADDON"]])
def test_fabric_licence_present_keeps_behaviour(tmp_path, plans):
    raw = make_raw(tmp_path, graph__authorizationPolicy=NO_SIGNUP, graph__subscribedSkus=[_sku("X", plans)])
    with pytest.raises(MissingDataset):  # Fabric-data ontbreekt: gedrag zoals voorheen
        REGISTRY["9.1.1"](raw)


@pytest.mark.parametrize("policy", [{"allowedToSignUpEmailBasedSubscriptions": True}, {}])
def test_fabric_self_signup_keeps_behaviour(tmp_path, policy):
    """Zelfaanmelding aan (of onbekend): iedereen kan een gratis Fabric-licentie nemen, dus niet N.v.t."""
    raw = make_raw(tmp_path, graph__authorizationPolicy=policy, graph__subscribedSkus=[_sku("SPE_E3", ["AAD_PREMIUM"])])
    with pytest.raises(MissingDataset):
        REGISTRY["9.1.1"](raw)
    assert raw.accessed == []


def test_password_hash_sync_hybrid(tmp_path):
    # CIS v7 5.1.8.1: GET directory/onPremisesSynchronization, features.passwordSyncEnabled is true (alleen hybride)
    org = [{"onPremisesSyncEnabled": True}]
    raw = make_raw(tmp_path, graph__organization=org,
                   graph__onPremisesSynchronization=[{"features": {"passwordSyncEnabled": True}}])
    assert REGISTRY["5.1.8.1"](raw).status == "PASS"
    (tmp_path / "b").mkdir()
    raw = make_raw(tmp_path / "b", graph__organization=org,
                   graph__onPremisesSynchronization=[{"features": {"passwordSyncEnabled": False}}])
    assert REGISTRY["5.1.8.1"](raw).status == "FAIL"
    (tmp_path / "c").mkdir()
    raw = make_raw(tmp_path / "c", graph__organization=[{"onPremisesSyncEnabled": None}])
    assert REGISTRY["5.1.8.1"](raw).status == "NOT_APPLICABLE"


def test_password_hash_sync_skipped_is_manual(tmp_path):
    # Interactief met Global Reader: Microsoft geeft Forbidden, collector markeert de dataset als overgeslagen
    from cisaudit.catalog import load_catalog
    from cisaudit.engine import _run_control
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "graph.organization.json").write_text(json.dumps({"data": [{"onPremisesSyncEnabled": True}]}))
    log = {"datasets": [{"dataset": "graph.onPremisesSynchronization", "success": False, "skipped": True,
                         "error": "alleen Global Administrator"}]}
    control = load_catalog().get("5.1.8.1")
    res = _run_control(control, RawData(raw_dir, log))
    assert res.status == "MANUAL" and "Global Administrator" in res.summary
