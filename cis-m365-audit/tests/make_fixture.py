"""Genereert de voorbeeldrun in tests/fixtures/sample-run (fictieve tenant 'Contoso').
De data heeft dezelfde vorm als wat collector/Invoke-CisCollection.ps1 schrijft."""
import json
from pathlib import Path

OUT = Path(__file__).parent / "fixtures" / "sample-run"
T = "2026-11-23T09:00:00+00:00"
GA = "62e90394-69f5-4237-9190-012177145e10"
EXA = "29232cdf-9323-42fd-ade2-1d097af3e4de"
# De 15 beheerrollen uit CIS 5.2.2.1/5.2.2.4/5.2.2.5
CIS15 = [GA, "e8611ab8-c189-46e8-94e1-60213ab1f814", "7be44c8a-adaf-4e2a-84d6-ab2649e08a13", "194ae4cb-b126-40b2-bd5b-6091b380977d",
         "b1be1c3e-b65d-4f19-8427-f6fa0d97feb9", EXA, "f28a1f50-f6e7-4571-818b-6a12f2af6b6c", "fe930be7-5e62-47db-91af-98c3a49a38b1",
         "729827e3-9c14-49f7-bb1b-9608f156bbb8", "c4e39bd9-1100-46d3-8c65-fb160da0071f", "9b895d92-2cd3-44c7-9d02-a6ac2d5ea5c3",
         "158c047a-c907-4556-b7ef-446551a6b5f7", "b0f54661-2d74-4c50-afa3-1ec803f12efe", "f2ef992c-3afb-46b9-b7cf-a126ee74c451",
         "966707d0-3269-4727-9be2-8c3a10f19b9d"]


E5 = "06ebc4ee-1bb5-47dd-8120-11324bc54e06"
P2 = "eec0eb4f-6444-4f95-aba0-50c24d67f998"


def u(upn, synced=False, enabled=True, uid=None, lic=()):
    return {"@odata.type": "#microsoft.graph.user", "id": uid or upn, "userPrincipalName": upn,
            "onPremisesSyncEnabled": synced, "accountEnabled": enabled, "userType": "Member",
            "assignedLicenses": [{"skuId": s} for s in lic]}


datasets = {
    "graph.privilegedRoleMembers": ("GET /v1.0/directoryRoles?$expand=members", [
        {"roleTemplateId": GA, "roleDisplayName": "Global Administrator",
         "members": [u("admin@contoso.onmicrosoft.com", lic=[P2]), u("breakglass@contoso.onmicrosoft.com")]},
        {"roleTemplateId": EXA, "roleDisplayName": "Exchange Administrator",
         "members": [u("jan@contoso.nl", synced=True, lic=[E5])]},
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
    "graph.activityBasedTimeoutPolicies": ("GET /v1.0/policies/activityBasedTimeoutPolicies", [
        {"id": "abt-1", "displayName": "DefaultTimeoutPolicy", "isOrganizationDefault": True,
         "definition": ['{"ActivityBasedTimeoutPolicy":{"Version":1,"ApplicationPolicies":[{"ApplicationId":"default","WebSessionIdleTimeout":"01:00:00"}]}}']}]),
    "graph.conditionalAccessPolicies": ("GET /v1.0/identity/conditionalAccess/policies", [
        {"id": "ca-1", "displayName": "CA001 MFA beheerders", "state": "enabled",
         "conditions": {"users": {"includeRoles": [GA, EXA], "excludeUsers": ["breakglass"]},
                        "applications": {"includeApplications": ["All"]}, "clientAppTypes": ["all"]},
         "grantControls": {"operator": "OR", "builtInControls": ["mfa"]}},
        {"id": "ca-2", "displayName": "CA002 MFA alle gebruikers", "state": "enabledForReportingButNotEnforced",
         "conditions": {"users": {"includeUsers": ["All"]}, "applications": {"includeApplications": ["All"]},
                        "clientAppTypes": ["all"]},
         "grantControls": {"operator": "OR", "builtInControls": ["mfa"]}},
        {"id": "ca-4", "displayName": "CA004 Phishingbestendige MFA beheerders", "state": "enabled",
         "conditions": {"users": {"includeRoles": CIS15}, "applications": {"includeApplications": ["All"]}},
         "grantControls": {"operator": "OR", "builtInControls": [],
                           "authenticationStrength": {"id": "00000000-0000-0000-0000-000000000004"}},
         "sessionControls": {"signInFrequency": {"isEnabled": True, "type": "hours", "value": 4, "frequencyInterval": "timeBased"},
                             "persistentBrowser": {"isEnabled": True, "mode": "never"}}},
        {"id": "ca-5", "displayName": "CA005 Blokkeer device code flow", "state": "enabled",
         "conditions": {"users": {"includeUsers": ["All"]}, "applications": {"includeApplications": ["All"]},
                        "authenticationFlows": {"transferMethods": "deviceCodeFlow,authenticationTransfer"}},
         "grantControls": {"operator": "OR", "builtInControls": ["block"]}},
        {"id": "ca-6", "displayName": "CA006 Aanmeldrisico", "state": "enabled",
         "conditions": {"users": {"includeUsers": ["All"]}, "applications": {"includeApplications": ["All"], "excludeApplications": ["app-x"]},
                        "signInRiskLevels": ["high", "medium"]},
         "grantControls": {"operator": "OR", "builtInControls": ["mfa"]},
         "sessionControls": {"signInFrequency": {"isEnabled": True, "frequencyInterval": "everyTime"}}},
        {"id": "ca-3", "displayName": "CA003 Blokkeer legacy auth", "state": "enabled",
         "conditions": {"users": {"includeUsers": ["All"], "excludeUsers": ["breakglass"]},
                        "applications": {"includeApplications": ["All"]},
                        "clientAppTypes": ["exchangeActiveSync", "other"]},
         "grantControls": {"operator": "OR", "builtInControls": ["block"]}},
        {"id": "ca-10", "displayName": "CA010 Idle timeout onbeheerde apparaten", "state": "enabled",
         "conditions": {"users": {"includeUsers": ["All"]}, "applications": {"includeApplications": ["Office365"]},
                        "clientAppTypes": ["browser"]},
         "sessionControls": {"applicationEnforcedRestrictions": {"isEnabled": True}}},
    ]),
    "graph.authorizationPolicy": ("GET /v1.0/policies/authorizationPolicy", {
        "guestUserRoleId": "10dae51f-b6af-4016-8d66-8c2a99b929b3", "allowInvitesFrom": "everyone",
        "defaultUserRolePermissions": {"allowedToCreateTenants": False, "allowedToCreateApps": True,
                                       "allowedToReadBitlockerKeysForOwnedDevice": False,
                                       "permissionGrantPoliciesAssigned": ["ManagePermissionGrantsForSelf.microsoft-user-default-low"]}}),
    "graph.userRegistrationDetails": ("GET /v1.0/reports/authenticationMethods/userRegistrationDetails", [
        {"userPrincipalName": "admin@contoso.onmicrosoft.com", "userType": "member", "isMfaCapable": True, "isSsprEnabled": True},
        {"userPrincipalName": "jan@contoso.nl", "userType": "member", "isMfaCapable": True, "isSsprEnabled": True},
        {"userPrincipalName": "piet@contoso.nl", "userType": "member", "isMfaCapable": False, "isSsprEnabled": False},
        {"userPrincipalName": "gast_ext#EXT#@contoso.onmicrosoft.com", "userType": "guest", "isMfaCapable": False},
    ]),
    "graph.sharepointSettings": ("GET /v1.0/admin/sharepoint/settings", {
        "sharingCapability": "externalUserAndGuestSharing", "isLegacyAuthProtocolsEnabled": False,
        "sharingDomainRestrictionMode": "none", "sharingAllowedDomainList": [], "sharingBlockedDomainList": [],
        "isResharingByExternalUsersEnabled": False,
        "idleSessionSignOut": {"isEnabled": True, "signOutAfterInSeconds": 3600, "warnAfterInSeconds": 3300}}),
    "graph.thirdPartyStorage": ("GET /v1.0/servicePrincipals?$filter=appId eq 'c1f33bc0-...'", [
        {"id": "sp1", "appId": "c1f33bc0-bdb4-4248-ba9b-096807ddb43e", "displayName": "Microsoft 365 on the web", "accountEnabled": False}]),
    "graph.b2bManagementPolicy": ("GET /beta/legacy/policies (B2BManagementPolicy)", {
        "id": "b2b1", "definition": {"B2BManagementPolicy": {"InvitationsAllowedAndBlockedDomainsPolicy": {"AllowedDomains": ["partner.nl"]}}}}),
    "graph.subscribedSkus": ("GET /v1.0/subscribedSkus", [
        {"skuId": E5, "skuPartNumber": "SPE_E5"}, {"skuId": P2, "skuPartNumber": "AAD_PREMIUM_P2"}]),
    "graph.groups": ("GET /v1.0/groups", [
        {"id": "g1", "displayName": "Marketing", "visibility": "Private"},
        {"id": "g2", "displayName": "Iedereen", "visibility": "Public"}]),
    "graph.adminConsentRequestPolicy": ("GET /v1.0/policies/adminConsentRequestPolicy", {
        "isEnabled": True, "reviewers": [{"query": "/v1.0/users/admin"}]}),
    "graph.authenticationMethodsPolicy": ("GET /v1.0/policies/authenticationMethodsPolicy", {
        "authenticationMethodConfigurations": [{"id": "Sms", "state": "enabled"}, {"id": "Voice", "state": "disabled"},
                                               {"id": "Email", "state": "disabled"}, {"id": "Fido2", "state": "enabled"}],
        "systemCredentialPreferences": {"state": "enabled", "includeTargets": [{"id": "all_users"}]}}),
    "exo.organizationConfig": ("Get-OrganizationConfig", {
        "CustomerLockBoxEnabled": False, "AuditDisabled": False, "OAuth2ClientProfileEnabled": True,
        "MailTipsAllTipsEnabled": True, "MailTipsExternalRecipientsTipsEnabled": True, "MailTipsGroupMetricsEnabled": True,
        "MailTipsLargeAudienceThreshold": 25, "RejectDirectSend": False}),
    "exo.transportConfig": ("Get-TransportConfig", {"SmtpClientAuthenticationDisabled": True}),
    "exo.sharingPolicies": ("Get-SharingPolicy", [
        {"Identity": "Default Sharing Policy", "Enabled": True, "Default": True, "Domains": ["Anonymous:CalendarSharingFreeBusySimple"]}]),
    "exo.safeLinksPolicies": ("Get-SafeLinksPolicy", []),
    "exo.safeAttachmentPolicies": ("Get-SafeAttachmentPolicy", [{"Name": "Built-In Protection Policy", "Enable": True, "Action": "Block"}]),
    "exo.atpPolicyForO365": ("Get-AtpPolicyForO365", {"EnableATPForSPOTeamsODB": True, "EnableSafeDocs": True, "AllowSafeDocsOpen": False}),
    "exo.antiPhishPolicies": ("Get-AntiPhishPolicy", [{"Identity": "Office365 AntiPhish Default", "Enabled": True, "PhishThresholdLevel": 1,
        "EnableMailboxIntelligence": True, "EnableMailboxIntelligenceProtection": False, "EnableSpoofIntelligence": True,
        "EnableTargetedUserProtection": False, "EnableOrganizationDomainsProtection": False}]),
    "exo.hostedConnectionFilterPolicy": ("Get-HostedConnectionFilterPolicy", {"Identity": "Default", "IPAllowList": ["203.0.113.10"], "EnableSafeList": False}),
    "exo.hostedContentFilterPolicies": ("Get-HostedContentFilterPolicy", [{"Identity": "Default", "AllowedSenderDomains": []}]),
    "exo.teamsProtectionPolicy": ("Get-TeamsProtectionPolicy", {"Identity": "Teams Protection Policy", "ZapEnabled": True}),
    "exo.mailboxAuditBypass": ("Get-MailboxAuditBypassAssociation", []),
    "exo.externalInOutlook": ("Get-ExternalInOutlook", {"Identity": "contoso", "Enabled": False}),
    "exo.roleAssignmentPolicies": ("Get-RoleAssignmentPolicy", [{"Identity": "Default Role Assignment Policy", "IsDefault": True,
        "AssignedRoles": ["MyBaseOptions", "My Marketplace Apps", "My Custom Apps"]}]),
    "exo.adminAuditLogConfig": ("Get-AdminAuditLogConfig", {"UnifiedAuditLogIngestionEnabled": True}),
    "exo.sharedMailboxes": ("Get-EXOMailbox -RecipientTypeDetails SharedMailbox", [
        {"UserPrincipalName": "info@contoso.nl", "PrimarySmtpAddress": "info@contoso.nl", "ExternalDirectoryObjectId": "sm-1"},
        {"UserPrincipalName": "sales@contoso.nl", "PrimarySmtpAddress": "sales@contoso.nl", "ExternalDirectoryObjectId": "sm-2"},
    ]),
    "exo.malwareFilterPolicies": ("Get-MalwareFilterPolicy", {"Identity": "Default", "IsDefault": True, "EnableFileFilter": True,
        "EnableInternalSenderAdminNotifications": True, "InternalSenderAdminAddress": "security@contoso.nl"}),
    "exo.dkimSigningConfig": ("Get-DkimSigningConfig", [
        {"Domain": "contoso.nl", "Enabled": True}, {"Domain": "contoso-marketing.nl", "Enabled": False}]),
    "exo.hostedOutboundSpamFilterPolicies": ("Get-HostedOutboundSpamFilterPolicy", [
        {"Identity": "Default", "IsDefault": True, "AutoForwardingMode": "Off", "BccSuspiciousOutboundMail": False,
         "NotifyOutboundSpam": True, "RecipientLimitExternalPerHour": 0, "RecipientLimitInternalPerHour": 0,
         "RecipientLimitPerDay": 0, "ActionWhenThresholdReached": "BlockUserForToday"}]),
    "exo.transportRules": ("Get-TransportRule", [
        {"Name": "Partner allowlist", "State": "Enabled", "SetSCL": -1, "SenderDomainIs": ["partner.nl"], "RedirectMessageTo": []}]),
    "exo.owaMailboxPolicies": ("Get-OwaMailboxPolicy", [
        {"Identity": "OwaMailboxPolicy-Default", "AdditionalStorageProvidersAvailable": True,
         "PersonalAccountsEnabled": False, "PersonalAccountCalendarsEnabled": False}]),
    "dns.records": ("Resolve-DnsName TXT <domein> en _dmarc.<domein>", {
        "contoso.nl": {"txt": ["v=spf1 include:spf.protection.outlook.com -all", "MS=ms123"],
                       "dmarc": ["v=DMARC1; p=reject; rua=mailto:dmarc@contoso.nl"]},
        "contoso-marketing.nl": {"txt": ["v=spf1 include:spf.protection.outlook.com include:mailchimp.com ~all"],
                                 "dmarc": ["v=DMARC1; p=none"]}}),
    "teams.meetingPolicies": ("Get-CsTeamsMeetingPolicy", [
        {"Identity": "Global", "AllowAnonymousUsersToJoinMeeting": True, "AutoAdmittedUsers": "EveryoneInCompanyExcludingGuests",
         "AllowAnonymousUsersToStartMeeting": False, "AllowPSTNUsersToBypassLobby": False, "MeetingChatEnabledType": "Enabled",
         "DesignatedPresenterRoleMode": "EveryoneUserOverride", "AllowExternalParticipantGiveRequestControl": False,
         "AllowExternalNonTrustedMeetingChat": True, "AllowCloudRecording": True}]),
    "teams.clientConfiguration": ("Get-CsTeamsClientConfiguration", {"Identity": "Global", "AllowDropBox": False, "AllowBox": False,
        "AllowGoogleDrive": True, "AllowShareFile": False, "AllowEgnyte": False, "AllowEmailIntoChannel": True}),
    # --- uitbreiding: Purview, Intune, PIM, SharePoint (PnP)
    "graph.organization": ("GET /v1.0/organization", [{"id": "org", "onPremisesSyncEnabled": None}]),
    "ipps.dlpPolicies": ("Get-DlpCompliancePolicy", [
        {"Name": "DLP Financieel", "Mode": "Enable", "Enabled": True, "Workload": "Exchange, SharePoint, OneDriveForBusiness, Teams",
         "TeamsLocation": ["All"]},
        {"Name": "DLP Copilot test", "Mode": "TestWithoutNotifications", "Enabled": True, "Workload": "Applications",
         "Locations": ["Microsoft 365 Copilot"]}]),
    "ipps.labelPolicies": ("Get-LabelPolicy", [
        {"Name": "Standaardlabels", "Enabled": True, "Labels": ["Openbaar", "Intern", "Vertrouwelijk"], "ExchangeLocation": ["All"]}]),
    "graph.intuneSettings": ("GET /v1.0/deviceManagement/settings", {"secureByDefault": False, "deviceComplianceCheckinThresholdDays": 30}),
    "graph.enrollmentRestrictions": ("GET /v1.0/deviceManagement/deviceEnrollmentConfigurations", [
        {"@odata.type": "#microsoft.graph.deviceEnrollmentPlatformRestrictionsConfiguration", "priority": 0,
         "androidRestriction": {"platformBlocked": False, "personalDeviceEnrollmentBlocked": True},
         "androidForWorkRestriction": {"platformBlocked": False, "personalDeviceEnrollmentBlocked": True},
         "iosRestriction": {"platformBlocked": False, "personalDeviceEnrollmentBlocked": True},
         "macOSRestriction": {"platformBlocked": True},
         "windowsRestriction": {"platformBlocked": False, "personalDeviceEnrollmentBlocked": False}}]),
    "graph.roleAssignmentScheduleInstances": ("GET /v1.0/roleManagement/directory/roleAssignmentScheduleInstances", [
        {"roleDefinitionId": GA, "assignmentType": "Assigned", "endDateTime": None,
         "principal": {"userPrincipalName": "breakglass@contoso.onmicrosoft.com"}},
        {"roleDefinitionId": GA, "assignmentType": "Activated", "endDateTime": "2026-11-23T13:00:00Z",
         "principal": {"userPrincipalName": "admin@contoso.onmicrosoft.com"}}]),
    "graph.roleEligibilitySchedules": ("GET /v1.0/roleManagement/directory/roleEligibilitySchedules", [
        {"roleDefinitionId": GA, "principalId": "admin"}, {"roleDefinitionId": EXA, "principalId": "jan"}]),
    "graph.pimRolePolicies": ("GET /v1.0/policies/roleManagementPolicyAssignments (GA, PRA)", [
        {"roleDefinitionId": GA, "rules": [{"id": "Approval_EndUser_Assignment", "setting": {
            "isApprovalRequired": True, "approvalStages": [{"primaryApprovers": [{"@odata.type": "#microsoft.graph.singleUser"}]}]}}]},
        {"roleDefinitionId": "e8611ab8-c189-46e8-94e1-60213ab1f814", "rules": [
            {"id": "Approval_EndUser_Assignment", "setting": {"isApprovalRequired": False, "approvalStages": []}}]}]),
    "graph.accessReviews": ("GET /v1.0/identityGovernance/accessReviews/definitions", [
        {"displayName": "Kwartaalreview gasten", "status": "InProgress",
         "scope": {"query": "/groups/g1/transitiveMembers/microsoft.graph.user/?$filter=(userType eq 'Guest')"},
         "settings": {"recurrence": {"pattern": {"type": "absoluteMonthly", "interval": 3}}, "autoApplyDecisionsEnabled": True}}]),
    "spo.tenant": ("Get-PnPTenant", {
        "EnableAzureADB2BIntegration": True, "OneDriveSharingCapability": "ExternalUserSharingOnly",
        "DefaultSharingLinkType": "Internal", "DefaultLinkPermission": "View",
        "GuestSharingGroupAllowListInTenantByPrincipalIdentity": [], "WhoCanShareAllowListInTenant": "",
        "ExternalUserExpirationRequired": True, "ExternalUserExpireInDays": 30,
        "EmailAttestationRequired": True, "EmailAttestationReAuthDays": 30, "DisallowInfectedFileDownload": True}),
    "exo.emailTenantSettings": ("Get-EmailTenantSettings", {"Identity": "Default", "EnablePriorityAccountProtection": True}),
    "exo.priorityAccounts": ("Get-User -IsVIP", [{"UserPrincipalName": "ceo@contoso.nl", "WindowsEmailAddress": "ceo@contoso.nl"}]),
    "spo.sites": ("Get-PnPTenantSite -IncludeOneDriveSites", [
        {"Url": "https://contoso.sharepoint.com/sites/intranet", "Template": "SITEPAGEPUBLISHING#0", "DenyAddAndCustomizePages": "Enabled"},
        {"Url": "https://contoso.sharepoint.com/sites/oud-project", "Template": "STS#0", "DenyAddAndCustomizePages": "Disabled"},
        {"Url": "https://contoso-my.sharepoint.com/personal/jan_contoso_nl", "Template": "SPSPERS#10", "DenyAddAndCustomizePages": "Enabled"}]),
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
log["datasets"].append({"dataset": "fabric.tenantSettings", "source": "Fabric admin API", "success": False,
                        "startedAt": T, "durationMs": 0,
                        "error": "Fabric niet ingeschakeld voor deze klant (fabric = false in de tenantconfiguratie)"})
(OUT / "collection-log.json").write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8")
(OUT / "run.json").write_text(json.dumps({
    "customer": "Contoso BV", "tenantId": "00000000-0000-0000-0000-000000000000", "tenantDomain": "contoso.onmicrosoft.com",
    "levels": ["L1", "L2"], "licenseProfile": "E5", "startedAt": T, "finishedAt": "2026-11-23T09:04:12+00:00",
    "operator": "auditor@voorbeeld.nl", "collectorVersion": "0.2.0"}, indent=2) + "\n", encoding="utf-8")
print(f"Voorbeeldrun geschreven naar {OUT}")
