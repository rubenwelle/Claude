#Requires -Version 7.2
<#
.SYNOPSIS
    Haalt met alleen-lezen-rechten de configuratie van een Microsoft 365-tenant op
    voor de CIS-audit en schrijft die als ruwe datasets naar een runmap.

.DESCRIPTION
    Per dataset wordt raw/<naam>.json geschreven met de bron (API-call of cmdlet),
    het tijdstip en de data. Mislukt een dataset, dan gaat de run door en wordt de
    fout vastgelegd in collection-log.json; de bijbehorende controls krijgen dan
    status 'Fout bij ophalen' en moeten handmatig worden beoordeeld.

    Benodigde modules (eenmalig):
      Install-Module Microsoft.Graph.Authentication, ExchangeOnlineManagement, MicrosoftTeams -Scope CurrentUser

.EXAMPLE
    ./Invoke-CisCollection.ps1 -ConfigPath ../config/tenants/contoso-bv.json
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $ConfigPath,
    [string] $OutputRoot = (Join-Path $PSScriptRoot '..' 'runs'),
    [string] $CertificatePassword,
    [switch] $SkipTeams,
    [switch] $SkipExchange
)

$ErrorActionPreference = 'Stop'
$CollectorVersion = '0.1.0'
$cfg = Get-Content $ConfigPath -Raw | ConvertFrom-Json
$started = (Get-Date).ToUniversalTime()
$runName = '{0}_{1}' -f (($cfg.customer -replace '[^\w\-]', '-').ToLower()), $started.ToString('yyyyMMdd-HHmmss')
$runDir = Join-Path $OutputRoot $runName
$rawDir = Join-Path $runDir 'raw'
New-Item -ItemType Directory -Force -Path $rawDir | Out-Null
$log = [System.Collections.Generic.List[object]]::new()

function Get-IsoNow { (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ') }

function Save-Dataset {
    param([string] $Name, [string] $Source, [scriptblock] $Script)
    $t0 = Get-Date
    $entry = [ordered]@{ dataset = $Name; source = $Source; startedAt = Get-IsoNow; success = $false }
    try {
        $data = & $Script
        $envelope = [ordered]@{ dataset = $Name; source = $Source; collectedAt = Get-IsoNow; data = $data }
        $file = Join-Path $rawDir "$Name.json"
        $envelope | ConvertTo-Json -Depth 30 -EnumsAsStrings | Set-Content -Path $file -Encoding utf8
        $entry.success = $true
        $entry.sha256 = (Get-FileHash -Algorithm SHA256 -Path $file).Hash.ToLower()
        Write-Host ("  [ok]   {0}" -f $Name) -ForegroundColor Green
    } catch {
        $entry.error = $_.Exception.Message
        Write-Host ("  [fout] {0}: {1}" -f $Name, $_.Exception.Message) -ForegroundColor Red
    }
    $entry.durationMs = [int]((Get-Date) - $t0).TotalMilliseconds
    $log.Add($entry)
}

function Get-AuditCertificate {
    if ($cfg.certificatePath) {
        $pw = if ($CertificatePassword) { $CertificatePassword } else { Read-Host -AsSecureString 'Wachtwoord PFX' | ConvertFrom-SecureString -AsPlainText }
        return [System.Security.Cryptography.X509Certificates.X509Certificate2]::new((Resolve-Path $cfg.certificatePath).Path, $pw)
    }
    return $null
}
$cert = Get-AuditCertificate

# Graph-aanroep met paginering; retourneert altijd een array of één object
function Invoke-Graph([string] $Uri, [switch] $Single) {
    $resp = Invoke-MgGraphRequest -Method GET -Uri $Uri -OutputType PSObject
    if ($Single) { return $resp }
    $items = [System.Collections.Generic.List[object]]::new()
    while ($true) {
        foreach ($v in $resp.value) { $items.Add($v) }
        if (-not $resp.'@odata.nextLink') { break }
        $resp = Invoke-MgGraphRequest -Method GET -Uri $resp.'@odata.nextLink' -OutputType PSObject
    }
    return , $items.ToArray()
}

Write-Host "CIS-collectie voor $($cfg.customer) ($($cfg.tenantDomain)) -> $runDir"

# ================================================================== Microsoft Graph
Write-Host 'Microsoft Graph'
Import-Module Microsoft.Graph.Authentication
if ($cert) { Connect-MgGraph -TenantId $cfg.tenantId -ClientId $cfg.appId -Certificate $cert -NoWelcome }
else { Connect-MgGraph -TenantId $cfg.tenantId -ClientId $cfg.appId -CertificateThumbprint $cfg.certificateThumbprint -NoWelcome }

Save-Dataset 'graph.organization' 'GET /v1.0/organization' { Invoke-Graph '/v1.0/organization' }
Save-Dataset 'graph.domains' 'GET /v1.0/domains' { Invoke-Graph '/v1.0/domains' }
Save-Dataset 'graph.users' 'GET /v1.0/users?$select=id,userPrincipalName,accountEnabled,onPremisesSyncEnabled,userType' {
    Invoke-Graph '/v1.0/users?$select=id,userPrincipalName,accountEnabled,onPremisesSyncEnabled,userType&$top=999'
}
Save-Dataset 'graph.privilegedRoleMembers' 'GET /v1.0/directoryRoles + /members (actieve toewijzingen)' {
    $roles = Invoke-Graph '/v1.0/directoryRoles'
    , @(foreach ($r in $roles) {
        [ordered]@{
            roleTemplateId  = $r.roleTemplateId
            roleDisplayName = $r.displayName
            members         = Invoke-Graph "/v1.0/directoryRoles/$($r.id)/members?`$select=id,userPrincipalName,onPremisesSyncEnabled,accountEnabled,assignedLicenses"
        }
    })
}
Save-Dataset 'graph.conditionalAccessPolicies' 'GET /v1.0/identity/conditionalAccess/policies' {
    Invoke-Graph '/v1.0/identity/conditionalAccess/policies'
}
Save-Dataset 'graph.authorizationPolicy' 'GET /v1.0/policies/authorizationPolicy' {
    Invoke-Graph '/v1.0/policies/authorizationPolicy' -Single
}
Save-Dataset 'graph.userRegistrationDetails' 'GET /v1.0/reports/authenticationMethods/userRegistrationDetails' {
    Invoke-Graph '/v1.0/reports/authenticationMethods/userRegistrationDetails'
}
Save-Dataset 'graph.sharepointSettings' 'GET /v1.0/admin/sharepoint/settings' {
    Invoke-Graph '/v1.0/admin/sharepoint/settings' -Single
}
Save-Dataset 'graph.securityDefaults' 'GET /v1.0/policies/identitySecurityDefaultsEnforcementPolicy' {
    Invoke-Graph '/v1.0/policies/identitySecurityDefaultsEnforcementPolicy' -Single
}
Save-Dataset 'graph.subscribedSkus' 'GET /v1.0/subscribedSkus' {
    Invoke-Graph '/v1.0/subscribedSkus' | Select-Object skuId, skuPartNumber, capabilityStatus, consumedUnits
}
Save-Dataset 'graph.groups' 'GET /v1.0/groups (Microsoft 365-groepen)' {
    Invoke-Graph "/v1.0/groups?`$filter=groupTypes/any(c:c eq 'Unified')&`$select=id,displayName,visibility,createdDateTime&`$top=999"
}
Save-Dataset 'graph.adminConsentRequestPolicy' 'GET /v1.0/policies/adminConsentRequestPolicy' {
    Invoke-Graph '/v1.0/policies/adminConsentRequestPolicy' -Single
}
Save-Dataset 'graph.authenticationMethodsPolicy' 'GET /v1.0/policies/authenticationMethodsPolicy' {
    Invoke-Graph '/v1.0/policies/authenticationMethodsPolicy' -Single
}

# ================================================================== DNS (SPF / DMARC)
Write-Host 'DNS'
function Get-TxtRecord([string] $Name) {
    if (Get-Command Resolve-DnsName -ErrorAction SilentlyContinue) {
        return @(Resolve-DnsName -Name $Name -Type TXT -ErrorAction SilentlyContinue |
            Where-Object { $_.Type -eq 'TXT' } | ForEach-Object { ($_.Strings -join '') })
    }
    # Niet-Windows: DNS-over-HTTPS
    $r = Invoke-RestMethod -Uri "https://cloudflare-dns.com/dns-query?name=$Name&type=TXT" -Headers @{ accept = 'application/dns-json' }
    return @($r.Answer | Where-Object { $_.type -eq 16 } | ForEach-Object { $_.data.Trim('"') -replace '"\s*"', '' })
}
Save-Dataset 'dns.records' 'TXT <domein> en TXT _dmarc.<domein> (publieke DNS)' {
    $domains = Get-Content (Join-Path $rawDir 'graph.domains.json') -Raw | ConvertFrom-Json
    $out = [ordered]@{}
    foreach ($d in $domains.data | Where-Object { $_.isVerified -and $_.id -notlike '*.onmicrosoft.com' }) {
        $out[$d.id] = [ordered]@{ txt = Get-TxtRecord $d.id; dmarc = Get-TxtRecord "_dmarc.$($d.id)" }
    }
    $out
}
Disconnect-MgGraph | Out-Null

# ================================================================== Exchange Online
if (-not $SkipExchange) {
    Write-Host 'Exchange Online'
    try {
        Import-Module ExchangeOnlineManagement
        $p = @{ AppId = $cfg.appId; Organization = $cfg.tenantDomain; ShowBanner = $false }
        if ($cert) { $p.Certificate = $cert } else { $p.CertificateThumbPrint = $cfg.certificateThumbprint }
        Connect-ExchangeOnline @p

        Save-Dataset 'exo.organizationConfig' 'Get-OrganizationConfig' {
            Get-OrganizationConfig | Select-Object Name, AuditDisabled, CustomerLockBoxEnabled, OAuth2ClientProfileEnabled,
                MailTipsAllTipsEnabled, MailTipsExternalRecipientsTipsEnabled, MailTipsGroupMetricsEnabled, MailTipsLargeAudienceThreshold,
                RejectDirectSend, BookingsEnabled
        }
        Save-Dataset 'exo.transportConfig' 'Get-TransportConfig' {
            Get-TransportConfig | Select-Object SmtpClientAuthenticationDisabled
        }
        Save-Dataset 'exo.sharingPolicies' 'Get-SharingPolicy' {
            , @(Get-SharingPolicy | Select-Object Identity, Name, Enabled, Default, @{ n = 'Domains'; e = { @($_.Domains | ForEach-Object { "$_" }) } })
        }
        Save-Dataset 'exo.safeLinksPolicies' 'Get-SafeLinksPolicy' {
            , @(Get-SafeLinksPolicy | Select-Object Name, Identity, EnableSafeLinksForEmail, EnableSafeLinksForTeams, EnableSafeLinksForOffice,
                TrackClicks, AllowClickThrough, ScanUrls, EnableForInternalSenders, DeliverMessageAfterScan, DisableUrlRewrite)
        }
        Save-Dataset 'exo.safeAttachmentPolicies' 'Get-SafeAttachmentPolicy' {
            , @(Get-SafeAttachmentPolicy | Select-Object Name, Identity, Enable, Action)
        }
        Save-Dataset 'exo.atpPolicyForO365' 'Get-AtpPolicyForO365' {
            Get-AtpPolicyForO365 | Select-Object EnableATPForSPOTeamsODB, EnableSafeDocs, AllowSafeDocsOpen
        }
        Save-Dataset 'exo.antiPhishPolicies' 'Get-AntiPhishPolicy' {
            , @(Get-AntiPhishPolicy | Select-Object Identity, IsDefault, Enabled, PhishThresholdLevel, EnableMailboxIntelligence,
                EnableMailboxIntelligenceProtection, EnableSpoofIntelligence, EnableTargetedUserProtection, EnableOrganizationDomainsProtection,
                TargetedUserProtectionAction, MailboxIntelligenceProtectionAction)
        }
        Save-Dataset 'exo.hostedConnectionFilterPolicy' 'Get-HostedConnectionFilterPolicy' {
            , @(Get-HostedConnectionFilterPolicy | Select-Object Identity, EnableSafeList, @{ n = 'IPAllowList'; e = { @($_.IPAllowList | ForEach-Object { "$_" }) } })
        }
        Save-Dataset 'exo.hostedContentFilterPolicies' 'Get-HostedContentFilterPolicy' {
            , @(Get-HostedContentFilterPolicy | Select-Object Identity, IsDefault, @{ n = 'AllowedSenderDomains'; e = { @($_.AllowedSenderDomains | ForEach-Object { "$_" }) } })
        }
        Save-Dataset 'exo.teamsProtectionPolicy' 'Get-TeamsProtectionPolicy' {
            Get-TeamsProtectionPolicy | Select-Object Identity, ZapEnabled
        }
        Save-Dataset 'exo.mailboxAuditBypass' 'Get-MailboxAuditBypassAssociation (alleen AuditBypassEnabled = True)' {
            , @(Get-MailboxAuditBypassAssociation -ResultSize Unlimited | Where-Object { $_.AuditBypassEnabled } | Select-Object Name, AuditBypassEnabled)
        }
        Save-Dataset 'exo.externalInOutlook' 'Get-ExternalInOutlook' {
            Get-ExternalInOutlook | Select-Object Identity, Enabled, AllowList
        }
        Save-Dataset 'exo.roleAssignmentPolicies' 'Get-RoleAssignmentPolicy' {
            , @(Get-RoleAssignmentPolicy | Select-Object Identity, IsDefault, @{ n = 'AssignedRoles'; e = { @($_.AssignedRoles | ForEach-Object { "$_" }) } })
        }
        Save-Dataset 'exo.adminAuditLogConfig' 'Get-AdminAuditLogConfig' {
            Get-AdminAuditLogConfig | Select-Object UnifiedAuditLogIngestionEnabled, AdminAuditLogEnabled
        }
        Save-Dataset 'exo.sharedMailboxes' 'Get-EXOMailbox -RecipientTypeDetails SharedMailbox -ResultSize Unlimited' {
            , @(Get-EXOMailbox -RecipientTypeDetails SharedMailbox -ResultSize Unlimited -Properties ExternalDirectoryObjectId |
                Select-Object UserPrincipalName, PrimarySmtpAddress, ExternalDirectoryObjectId)
        }
        Save-Dataset 'exo.malwareFilterPolicies' 'Get-MalwareFilterPolicy' {
            , @(Get-MalwareFilterPolicy | Select-Object Identity, IsDefault, EnableFileFilter, FileTypes, ZapEnabled,
                EnableInternalSenderAdminNotifications, InternalSenderAdminAddress)
        }
        Save-Dataset 'exo.dkimSigningConfig' 'Get-DkimSigningConfig' {
            , @(Get-DkimSigningConfig | Select-Object Domain, Enabled, Status)
        }
        Save-Dataset 'exo.hostedOutboundSpamFilterPolicies' 'Get-HostedOutboundSpamFilterPolicy' {
            , @(Get-HostedOutboundSpamFilterPolicy | Select-Object Identity, IsDefault, AutoForwardingMode,
                BccSuspiciousOutboundMail, NotifyOutboundSpam,
                @{ n = 'NotifyOutboundSpamRecipients'; e = { @($_.NotifyOutboundSpamRecipients | ForEach-Object { "$_" }) } },
                @{ n = 'BccSuspiciousOutboundAdditionalRecipients'; e = { @($_.BccSuspiciousOutboundAdditionalRecipients | ForEach-Object { "$_" }) } },
                RecipientLimitExternalPerHour, RecipientLimitInternalPerHour, RecipientLimitPerDay, ActionWhenThresholdReached)
        }
        Save-Dataset 'exo.transportRules' 'Get-TransportRule' {
            , @(Get-TransportRule -ResultSize Unlimited | Select-Object Name, State, Priority, SentToScope, SetSCL,
                @{ n = 'SenderDomainIs'; e = { @($_.SenderDomainIs | ForEach-Object { "$_" }) } },
                @{ n = 'RedirectMessageTo'; e = { @($_.RedirectMessageTo | ForEach-Object { "$_" }) } },
                @{ n = 'BlindCopyTo'; e = { @($_.BlindCopyTo | ForEach-Object { "$_" }) } })
        }
        Save-Dataset 'exo.owaMailboxPolicies' 'Get-OwaMailboxPolicy' {
            , @(Get-OwaMailboxPolicy | Select-Object Identity, IsDefault, AdditionalStorageProvidersAvailable,
                PersonalAccountsEnabled, PersonalAccountCalendarsEnabled)
        }
    } catch {
        $log.Add([ordered]@{ dataset = 'exo.*'; source = 'Connect-ExchangeOnline'; success = $false; error = $_.Exception.Message })
        Write-Host "  [fout] verbinden met Exchange Online: $($_.Exception.Message)" -ForegroundColor Red
    } finally {
        Disconnect-ExchangeOnline -Confirm:$false -ErrorAction SilentlyContinue
    }
}

# ================================================================== Microsoft Teams
if (-not $SkipTeams) {
    Write-Host 'Microsoft Teams'
    try {
        Import-Module MicrosoftTeams
        $p = @{ TenantId = $cfg.tenantId; ApplicationId = $cfg.appId }
        if ($cert) { $p.Certificate = $cert } else { $p.CertificateThumbprint = $cfg.certificateThumbprint }
        Connect-MicrosoftTeams @p | Out-Null

        Save-Dataset 'teams.federationConfiguration' 'Get-CsTenantFederationConfiguration' {
            $f = Get-CsTenantFederationConfiguration
            $allowed = $f.AllowedDomains
            $list = @($allowed.AllowedDomain | ForEach-Object { $_.Domain } | Where-Object { $_ })
            [ordered]@{
                AllowFederatedUsers  = $f.AllowFederatedUsers
                AllowAllKnownDomains = ("$allowed" -match 'AllowAllKnownDomains') -or (-not $list -and $f.AllowFederatedUsers)
                AllowedDomainsList   = $list
                BlockedDomains       = @($f.BlockedDomains | ForEach-Object { "$_" })
                AllowTeamsConsumer   = $f.AllowTeamsConsumer
                AllowTeamsConsumerInbound      = $f.AllowTeamsConsumerInbound
                ExternalAccessWithTrialTenants = "$($f.ExternalAccessWithTrialTenants)"
                AllowPublicUsers     = $f.AllowPublicUsers
            }
        }
        Save-Dataset 'teams.meetingPolicies' 'Get-CsTeamsMeetingPolicy' {
            , @(Get-CsTeamsMeetingPolicy | Select-Object Identity, AllowAnonymousUsersToJoinMeeting, AllowAnonymousUsersToStartMeeting,
                AutoAdmittedUsers, AllowPSTNUsersToBypassLobby, AllowExternalParticipantGiveRequestControl,
                MeetingChatEnabledType, DesignatedPresenterRoleMode, AllowExternalNonTrustedMeetingChat, AllowCloudRecording)
        }
        Save-Dataset 'teams.clientConfiguration' 'Get-CsTeamsClientConfiguration' {
            Get-CsTeamsClientConfiguration | Select-Object AllowDropBox, AllowBox, AllowGoogleDrive, AllowShareFile, AllowEgnyte, AllowEmailIntoChannel
        }
    } catch {
        $log.Add([ordered]@{ dataset = 'teams.*'; source = 'Connect-MicrosoftTeams'; success = $false; error = $_.Exception.Message })
        Write-Host "  [fout] verbinden met Teams: $($_.Exception.Message)" -ForegroundColor Red
    } finally {
        Disconnect-MicrosoftTeams -ErrorAction SilentlyContinue | Out-Null
    }
}

# ================================================================== afronden
$run = [ordered]@{
    customer         = $cfg.customer
    tenantId         = $cfg.tenantId
    tenantDomain     = $cfg.tenantDomain
    levels           = $cfg.levels
    licenseProfile   = $cfg.licenseProfile
    startedAt        = $started.ToString('yyyy-MM-ddTHH:mm:ssZ')
    finishedAt       = Get-IsoNow
    operator         = "$([Environment]::UserName)@$([Environment]::MachineName)"
    appId            = $cfg.appId
    collectorVersion = $CollectorVersion
}
$run | ConvertTo-Json | Set-Content (Join-Path $runDir 'run.json') -Encoding utf8
[ordered]@{ datasets = $log } | ConvertTo-Json -Depth 5 | Set-Content (Join-Path $runDir 'collection-log.json') -Encoding utf8

$failed = @($log | Where-Object { -not $_.success })
Write-Host ("Klaar: {0} datasets opgehaald, {1} mislukt. Runmap: {2}" -f ($log.Count - $failed.Count), $failed.Count, $runDir)
return $runDir
