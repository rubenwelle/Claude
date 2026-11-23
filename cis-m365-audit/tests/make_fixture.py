"""Genereert de voorbeeldrun in tests/fixtures/sample-run (fictieve tenant 'Contoso').
De data heeft dezelfde vorm als wat collector/Invoke-CisCollection.ps1 schrijft."""
import json
from pathlib import Path

OUT = Path(__file__).parent / "fixtures" / "sample-run"
T = "2026-11-23T09:00:00+00:00"
GA = "62e90394-69f5-4237-9190-012177145e10"
EXA = "29232cdf-9323-42fd-ade2-1d097af3e4de"


def u(upn, synced=False, enabled=True, uid=None):
    return {"@odata.type": "#microsoft.graph.user", "id": uid or upn, "userPrincipalName": upn,
            "onPremisesSyncEnabled": synced, "accountEnabled": enabled, "userType": "Member"}


datasets = {
    "graph.privilegedRoleMembers": ("GET /v1.0/directoryRoles?$expand=members", [
        {"roleTemplateId": GA, "roleDisplayName": "Global Administrator",
         "members": [u("admin@contoso.onmicrosoft.com"), u("breakglass@contoso.onmicrosoft.com")]},
        {"roleTemplateId": EXA, "roleDisplayName": "Exchange Administrator",
         "members": [u("jan@contoso.nl", synced=True)]},
    ]),
    "graph.users": ("GET /v1.0/users", [
        u("admin@contoso.onmicrosoft.com"), u("breakglass@contoso.onmicrosoft.com"), u("jan@contoso.nl", True),
        u("info@contoso.nl", enabled=True, uid="sm-1"), u("sales@contoso.nl", enabled=False, uid="sm-2"),
    ]),
    "graph.domains": ("GET /v1.0/domains", [
        {"id": "contoso.onmicrosoft.com", "isVerified": True, "isDefault": False, "supportedServices": ["Email"],
         "passwordValidityPeriodInDays": 2147483647},
        {"id": "contoso.nl", "isVerified": True, "isDefault": True, "supportedServices": ["Email", "OfficeCommunicationsOnline"],
         "passwordValidityPeriodInDays": 2147483647},
        {"id": "contoso-marketing.nl", "isVerified": True, "isDefault": False, "supportedServices": ["Email"],
         "passwordValidityPeriodInDays": 90},
    ]),
    "graph.conditionalAccessPolicies": ("GET /v1.0/identity/conditionalAccess/policies", [
        {"id": "ca-1", "displayName": "CA001 MFA beheerders", "state": "enabled",
         "conditions": {"users": {"includeRoles": [GA, EXA], "excludeUsers": ["breakglass"]},
                        "applications": {"includeApplications": ["All"]}, "clientAppTypes": ["all"]},
         "grantControls": {"operator": "OR", "builtInControls": ["mfa"]}},
        {"id": "ca-2", "displayName": "CA002 MFA alle gebruikers", "state": "enabledForReportingButNotEnforced",
         "conditions": {"users": {"includeUsers": ["All"]}, "applications": {"includeApplications": ["All"]},
                        "clientAppTypes": ["all"]},
         "grantControls": {"operator": "OR", "builtInControls": ["mfa"]}},
        {"id": "ca-3", "displayName": "CA003 Blokkeer legacy auth", "state": "enabled",
         "conditions": {"users": {"includeUsers": ["All"], "excludeUsers": ["breakglass"]},
                        "applications": {"includeApplications": ["All"]},
                        "clientAppTypes": ["exchangeActiveSync", "other"]},
         "grantControls": {"operator": "OR", "builtInControls": ["block"]}},
    ]),
    "graph.authorizationPolicy": ("GET /v1.0/policies/authorizationPolicy", {
        "defaultUserRolePermissions": {"allowedToCreateTenants": False,
                                       "permissionGrantPoliciesAssigned": ["ManagePermissionGrantsForSelf.microsoft-user-default-low"]}}),
    "graph.userRegistrationDetails": ("GET /v1.0/reports/authenticationMethods/userRegistrationDetails", [
        {"userPrincipalName": "admin@contoso.onmicrosoft.com", "userType": "member", "isMfaCapable": True},
        {"userPrincipalName": "jan@contoso.nl", "userType": "member", "isMfaCapable": True},
        {"userPrincipalName": "piet@contoso.nl", "userType": "member", "isMfaCapable": False},
        {"userPrincipalName": "gast_ext#EXT#@contoso.onmicrosoft.com", "userType": "guest", "isMfaCapable": False},
    ]),
    "graph.sharepointSettings": ("GET /v1.0/admin/sharepoint/settings", {
        "sharingCapability": "externalUserAndGuestSharing", "isLegacyAuthProtocolsEnabled": False,
        "sharingDomainRestrictionMode": "none", "sharingAllowedDomainList": [], "sharingBlockedDomainList": []}),
    "exo.organizationConfig": ("Get-OrganizationConfig", {
        "CustomerLockBoxEnabled": False, "AuditDisabled": False, "OAuth2ClientProfileEnabled": True}),
    "exo.adminAuditLogConfig": ("Get-AdminAuditLogConfig", {"UnifiedAuditLogIngestionEnabled": True}),
    "exo.sharedMailboxes": ("Get-EXOMailbox -RecipientTypeDetails SharedMailbox", [
        {"UserPrincipalName": "info@contoso.nl", "PrimarySmtpAddress": "info@contoso.nl", "ExternalDirectoryObjectId": "sm-1"},
        {"UserPrincipalName": "sales@contoso.nl", "PrimarySmtpAddress": "sales@contoso.nl", "ExternalDirectoryObjectId": "sm-2"},
    ]),
    "exo.malwareFilterPolicies": ("Get-MalwareFilterPolicy", {"Identity": "Default", "EnableFileFilter": True}),
    "exo.dkimSigningConfig": ("Get-DkimSigningConfig", [
        {"Domain": "contoso.nl", "Enabled": True}, {"Domain": "contoso-marketing.nl", "Enabled": False}]),
    "exo.hostedOutboundSpamFilterPolicies": ("Get-HostedOutboundSpamFilterPolicy", [
        {"Identity": "Default", "AutoForwardingMode": "Off"}]),
    "exo.transportRules": ("Get-TransportRule", []),
    "exo.owaMailboxPolicies": ("Get-OwaMailboxPolicy", [
        {"Identity": "OwaMailboxPolicy-Default", "AdditionalStorageProvidersAvailable": True,
         "PersonalAccountsEnabled": False, "PersonalAccountCalendarsEnabled": False}]),
    "dns.records": ("Resolve-DnsName TXT <domein> en _dmarc.<domein>", {
        "contoso.nl": {"txt": ["v=spf1 include:spf.protection.outlook.com -all", "MS=ms123"],
                       "dmarc": ["v=DMARC1; p=reject; rua=mailto:dmarc@contoso.nl"]},
        "contoso-marketing.nl": {"txt": ["v=spf1 include:spf.protection.outlook.com include:mailchimp.com ~all"],
                                 "dmarc": ["v=DMARC1; p=none"]}}),
    "teams.meetingPolicies": ("Get-CsTeamsMeetingPolicy", [
        {"Identity": "Global", "AllowAnonymousUsersToJoinMeeting": True, "AutoAdmittedUsers": "EveryoneInCompanyExcludingGuests"}]),
}
# teams.federationConfiguration ontbreekt bewust: simuleert een fout bij het ophalen

OUT.mkdir(parents=True, exist_ok=True)
for name, (source, data) in datasets.items():
    (OUT / "raw" / f"{name}.json").parent.mkdir(exist_ok=True)
    (OUT / "raw" / f"{name}.json").write_text(json.dumps(
        {"dataset": name, "source": source, "collectedAt": T, "data": data}, indent=2) + "\n", encoding="utf-8")
log = {"datasets": [{"dataset": n, "source": s, "success": True, "startedAt": T, "durationMs": 120}
                    for n, (s, _) in datasets.items()]}
log["datasets"].append({"dataset": "teams.federationConfiguration", "source": "Get-CsTenantFederationConfiguration",
                        "success": False, "startedAt": T, "durationMs": 30000,
                        "error": "Connect-MicrosoftTeams: rol ontbreekt voor de app-registratie"})
(OUT / "collection-log.json").write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8")
(OUT / "run.json").write_text(json.dumps({
    "customer": "Contoso BV", "tenantId": "00000000-0000-0000-0000-000000000000", "tenantDomain": "contoso.onmicrosoft.com",
    "levels": ["L1", "L2"], "licenseProfile": "E5", "startedAt": T, "finishedAt": "2026-11-23T09:04:12+00:00",
    "operator": "auditor@voorbeeld.nl", "collectorVersion": "0.1.0"}, indent=2) + "\n", encoding="utf-8")
print(f"Voorbeeldrun geschreven naar {OUT}")
