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


def test_mfa_or_with_compliant_device_is_not_mfa(tmp_path):
    raw = make_raw(tmp_path, graph__conditionalAccessPolicies=[
        ca(grantControls={"operator": "OR", "builtInControls": ["mfa", "compliantDevice"]})])
    assert REGISTRY["5.2.2.2"](raw).status == "FAIL"


def test_mfa_auth_strength_counts(tmp_path):
    raw = make_raw(tmp_path, graph__conditionalAccessPolicies=[
        ca(grantControls={"operator": "OR", "builtInControls": [], "authenticationStrength": {"id": "x"}})])
    assert REGISTRY["5.2.2.2"](raw).status == "PASS"
    assert REGISTRY["5.2.2.1"](raw).status == "PASS"  # alle gebruikers dekt ook alle beheerrollen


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
                   dns__records={"x.nl": {"dmarc": ["v=DMARC1; p=quarantine; rua=mailto:a@x.nl"]}})
    assert REGISTRY["2.1.10"](raw).status == "PASS"


def test_forwarding_rule_detected(tmp_path):
    raw = make_raw(tmp_path,
                   exo__hostedOutboundSpamFilterPolicies=[{"Identity": "Default", "AutoForwardingMode": "Off"}],
                   exo__transportRules=[{"Name": "fwd", "State": "Enabled", "RedirectMessageTo": ["x@gmail.com"]}])
    assert REGISTRY["6.2.1"](raw).status == "FAIL"


def test_risk_based_mfa_is_not_mfa_for_all(tmp_path):
    raw = make_raw(tmp_path, graph__conditionalAccessPolicies=[
        ca(conditions={"users": {"includeUsers": ["All"]}, "applications": {"includeApplications": ["All"]},
                       "signInRiskLevels": ["high"]})])
    assert REGISTRY["5.2.2.2"](raw).status == "FAIL"
    assert REGISTRY["5.2.2.1"](raw).status == "FAIL"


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


AER = ca(displayName="Idle", grantControls=None, conditions={"applications": {"includeApplications": ["Office365"]}},
         sessionControls={"applicationEnforcedRestrictions": {"isEnabled": True}})


@pytest.mark.parametrize("timeout,policies,status", [
    ("03:00:00", [AER], "PASS"),
    ("1.00:00:00", [AER], "FAIL"),          # 24 uur
    ("01:00:00", [ca()], "FAIL"),           # geen CA-beleid met app enforced restrictions
    (None, [AER], "FAIL"),                  # geen timeoutbeleid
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


@pytest.mark.parametrize("enabled,vips,status", [
    (True, [{"UserPrincipalName": "ceo@x.nl"}], "PASS"),
    (True, [], "FAIL"),
    (False, [{"UserPrincipalName": "ceo@x.nl"}], "FAIL"),
])
def test_priority_account_protection(tmp_path, enabled, vips, status):
    raw = make_raw(tmp_path, exo__emailTenantSettings={"EnablePriorityAccountProtection": enabled}, exo__priorityAccounts=vips)
    assert REGISTRY["2.4.1"](raw).status == status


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
           "RecipientLimitPerDay": day, "ActionWhenThresholdReached": action}
    assert REGISTRY["2.1.15"](make_raw(tmp_path, exo__hostedOutboundSpamFilterPolicies=[pol])).status == status


@pytest.mark.parametrize("enabled,status", [(False, "PASS"), (True, "FAIL")])
def test_calendar_sharing_default_policy(tmp_path, enabled, status):
    pols = [{"Identity": "Default Sharing Policy", "Default": True, "Enabled": enabled, "Domains": ["partner.nl:CalendarSharingFreeBusySimple"]}]
    assert REGISTRY["1.3.3"](make_raw(tmp_path, exo__sharingPolicies=pols)).status == status


def test_admin_scope_ignores_reader_roles(tmp_path):
    roles = [{"roleDisplayName": "Message Center Reader", "roleTemplateId": "x", "members": [{"userPrincipalName": "a@x.nl", "onPremisesSyncEnabled": True}]}]
    assert REGISTRY["1.1.1"](make_raw(tmp_path, graph__privilegedRoleMembers=roles)).status == "PASS"


def test_device_quota_20_passes(tmp_path):
    assert REGISTRY["5.1.4.2"](make_raw(tmp_path, graph__deviceRegistrationPolicy={"userDeviceQuota": 20})).status == "PASS"


def test_dlp_copilot_location_as_string(tmp_path):
    """Sher (2026-12-03): Locations als één JSON-string i.p.v. een lijst."""
    pol = {"Name": "Default DLP policy - Protect sensitive M365 Copilot interactions", "Mode": "Enable", "Enabled": True,
           "Workload": "Exchange, SharePoint, OneDriveForBusiness, Applications",
           "Locations": '[{"Workload":"Applications","Location":"Copilot.M365"}]', "TeamsLocation": None}
    assert REGISTRY["3.2.3"](make_raw(tmp_path, ipps__dlpPolicies=[pol])).status == "PASS"


@pytest.mark.parametrize("zap,rules,status,word", [
    (True, [], "PASS", "zonder uitzonderingen"),
    (True, [{"ExceptIfSentToMemberOf": ["VIP"]}], "PASS", "1 uitzondering"),
    (False, [], "FAIL", "uit"),
])
def test_teams_zap_with_rule_exceptions(tmp_path, zap, rules, status, word):
    r = REGISTRY["2.4.4"](make_raw(tmp_path, exo__teamsProtectionPolicy={"ZapEnabled": zap}, exo__teamsProtectionPolicyRule=rules))
    assert r.status == status and word in r.summary
