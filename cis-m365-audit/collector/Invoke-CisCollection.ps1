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
      Install-Module PnP.PowerShell -Scope CurrentUser                              (app-registratie)
      Install-Module Microsoft.Online.SharePoint.PowerShell -Scope CurrentUser      (interactief, Windows)
    Bij de start, vóór de eerste verbinding, wordt gecontroleerd of ze er zijn. Ontbreekt er een, dan
    toont het script de Install-Module-opdrachten en vraagt of ze nu geïnstalleerd mogen worden;
    daarna wordt elke module opnieuw gecontroleerd. Lukt dat niet, dan stopt het script.

    Draai eerst setup/Test-CisAuditAccess.ps1 om te controleren of de app alle rechten heeft.

    Interactieve modus (-Interactive, of "authMode": "interactive" in de tenantconfiguratie):
    geen app-registratie of certificaat. De auditor logt per dienst in het gewone
    Microsoft-inlogvenster in met een account van de klant (gebruikersnaam, wachtwoord, MFA).
    Er worden Microsofts eigen PowerShell-apps gebruikt (Microsoft Graph Command Line Tools,
    Exchange Online PowerShell, Teams PowerShell, SharePoint Online Management Shell).
    SharePoint gaat in deze modus via Microsoft.Online.SharePoint.PowerShell (alleen Windows) in
    plaats van PnP, omdat PnP voor interactief inloggen een eigen app-registratie nodig heeft.
    Zie docs/interactief-inloggen.md.

.EXAMPLE
    ./Invoke-CisCollection.ps1 -ConfigPath ../config/tenants/contoso-bv.json
.EXAMPLE
    ./Invoke-CisCollection.ps1 -Interactive -TenantDomain contoso.onmicrosoft.com -Customer "Contoso BV" -Account auditor@contoso.onmicrosoft.com
#>
[CmdletBinding(DefaultParameterSetName = 'Config')]
param(
    [Parameter(ParameterSetName = 'Config', Mandatory)] [string] $ConfigPath,
    [Parameter(ParameterSetName = 'Direct', Mandatory)] [string] $TenantDomain,
    [Parameter(ParameterSetName = 'Direct')] [string] $Customer,
    [switch] $Interactive,
    [string] $Account,
    [string] $OutputRoot = (Join-Path $PSScriptRoot '..' 'runs'),
    [string] $CertificatePassword,
    [switch] $SkipTeams,
    [switch] $SkipExchange,
    [switch] $SkipCompliance,
    [switch] $SkipSharePoint,
    # Intern: één onderdeel (Teams, SharePoint) in een eigen pwsh-proces draaien, in een bestaande runmap.
    # Voorkomt conflicten tussen de MSAL-versies die de modules van Graph, Exchange, Teams en SharePoint meebrengen.
    [ValidateSet('Exchange', 'Teams', 'SharePoint')] [string] $OnlySection,
    [string] $RunDirectory,
    [string] $TenantId,
    [string] $SpoAdminUrl,
    # Maximale duur per apart proces (Exchange, Teams, SharePoint); daarna wordt het gestopt en gaat de run door
    [int] $SectionTimeoutMinutes = 15,
    # Sla de controle op geïnstalleerde PowerShell-modules over (Start-CisAudit.ps1 heeft die al gedaan)
    [switch] $SkipModuleCheck
)

$ErrorActionPreference = 'Stop'
$CollectorVersion = '0.5.2'
Import-Module (Join-Path $PSScriptRoot 'CisAudit.Common.psm1') -Force
if ($PSCmdlet.ParameterSetName -eq 'Direct') {
    $cfg = New-CisInteractiveConfig -TenantDomain $TenantDomain -Customer $Customer -Account $Account
} else {
    $cfg = Get-CisAuditConfig -Path $ConfigPath -Interactive:$Interactive
    if ($Account) { $cfg.account = $Account }
}
$isInteractive = $cfg.authMode -eq 'interactive'
if (-not $OnlySection -and -not $SkipModuleCheck) {
    if (-not (Test-CisRequiredModules -Interactive:$isInteractive -SkipExchange:$SkipExchange -SkipCompliance:$SkipCompliance `
            -SkipTeams:$SkipTeams -SkipSharePoint:$SkipSharePoint)) {
        throw 'Gestopt: niet alle benodigde PowerShell-modules zijn geïnstalleerd (zie hierboven). Los dit handmatig op en start het script opnieuw.'
    }
}
if ($TenantId) { $cfg.tenantId = $TenantId }
if ($SpoAdminUrl) { $cfg.spoAdminUrl = $SpoAdminUrl }
$started = (Get-Date).ToUniversalTime()
$runName = '{0}_{1}' -f (($cfg.customer -replace '[^\w\-]', '-').ToLower()), $started.ToString('yyyyMMdd-HHmmss')
$runDir = if ($RunDirectory) { $RunDirectory } else { Join-Path $OutputRoot $runName }
$rawDir = Join-Path $runDir 'raw'
New-Item -ItemType Directory -Force -Path $rawDir | Out-Null
$log = [System.Collections.Generic.List[object]]::new()

function Get-IsoNow { (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ') }

function Get-CisErrorText($ErrorRecord) {
    <# Foutmelding met de uitleg uit het Graph-antwoord (code + message), en een Nederlandse hint bij bekende oorzaken. #>
    # Invoke-MgGraphRequest zet het hele HTTP-antwoord (verzoek, headers, body) in de melding; alleen de eerste
    # regel en de JSON-fout uit de body zijn nuttig.
    $full = "$($ErrorRecord.Exception.Message)`n$($ErrorRecord.ErrorDetails.Message)"
    $msg = ($ErrorRecord.Exception.Message -split "`r?`n")[0].Trim()
    $m = [regex]::Match($full, '(?s)\{\s*"error"\s*:.*\}')
    if ($m.Success) {
        try {
            $e = ($m.Value | ConvertFrom-Json -ErrorAction Stop).error
            if ($e.code -or $e.message) { $msg = "$msg $($e.code): $($e.message)" }
        } catch { }
    }
    if ($msg -match 'P2|Premium|Governance|license|licen') {
        $msg += ' [Waarschijnlijk ontbreekt de licentie Entra ID P2 / ID Governance in deze tenant; beoordeel handmatig.]'
    } elseif ($msg -match 'Forbidden|Authorization_RequestDenied') {
        $msg += ' [Geen toegang: ontbrekende scope of te beperkte rol van het account.]'
    }
    return $msg
}

function Skip-Dataset([string] $Name, [string] $Source, [string] $Reason) {
    $log.Add([ordered]@{ dataset = $Name; source = $Source; success = $false; skipped = $true; error = $Reason })
    Write-Host ("  [overgeslagen] {0}: {1}" -f $Name, $Reason) -ForegroundColor Yellow
}

function Remove-CisSession([string] $Command, [hashtable] $Arguments = @{}) {
    <# Afmelden zonder dat een mislukte of ontbrekende module de run laat stoppen. #>
    if (Get-Command $Command -ErrorAction SilentlyContinue) {
        try { & $Command @Arguments -ErrorAction SilentlyContinue | Out-Null } catch { }
    }
}

function Invoke-CisSectionProcess([string] $Section) {
    <# Draait een onderdeel in een eigen pwsh-proces en voegt het logboek daarvan samen met dit logboek. #>
    $partLog = Join-Path $runDir "collection-log.$($Section.ToLower()).json"
    $a = @('-NoLogo', '-NoProfile', '-File', $PSCommandPath, '-OnlySection', $Section, '-RunDirectory', $runDir)
    if ($cfg.tenantId) { $a += '-TenantId', $cfg.tenantId }
    if ($cfg.spoAdminUrl) { $a += '-SpoAdminUrl', $cfg.spoAdminUrl }
    if ($ConfigPath) { $a += '-ConfigPath', (Resolve-Path $ConfigPath).Path }
    else { $a += '-TenantDomain', $cfg.tenantDomain, '-Customer', $cfg.customer }
    if ($isInteractive) { $a += '-Interactive'; if ($cfg.account) { $a += '-Account', $cfg.account } }
    if ($SkipExchange) { $a += '-SkipExchange' }
    if ($SkipCompliance) { $a += '-SkipCompliance' }
    $sectionLog = Join-Path $runDir 'logs' "$($Section.ToLower()).log"
    $oldPw = $env:CIS_CERT_PASSWORD
    if ($CertificatePassword) { $env:CIS_CERT_PASSWORD = $CertificatePassword }
    try {
        $quoted = $a | ForEach-Object { if ("$_" -match '[\s"]') { '"' + ("$_" -replace '"', '\"') + '"' } else { "$_" } }
        $sp = @{ FilePath = (Get-Process -Id $PID).Path; ArgumentList = ($quoted -join ' '); PassThru = $true }
        if ($IsWindows) {
            # Eigen, zichtbaar PowerShell-venster: de aanmeldvensters hebben dan een echt bovenliggend venster (WAM)
            Write-Host "  Er opent een apart PowerShell-venster voor $Section. Log daar in; het venster sluit vanzelf." -ForegroundColor Cyan
        } else {
            $sp.NoNewWindow = $true
        }
        Write-Host "  Voortgang en fouten: $sectionLog (maximaal $SectionTimeoutMinutes minuten)"
        $p = Start-Process @sp
        if (-not $p.WaitForExit($SectionTimeoutMinutes * 60 * 1000)) {
            try { $p.Kill($true) } catch { }
            $log.Add([ordered]@{ dataset = "$($Section.ToLower()).*"; source = "apart pwsh-proces ($Section)"; success = $false
                error = "Gestopt na $SectionTimeoutMinutes minuten zonder resultaat (bleef hangen, bijv. op het inloggen). Zie $sectionLog" })
            Write-Host "  [fout] $Section gestopt na $SectionTimeoutMinutes minuten; zie $sectionLog" -ForegroundColor Red
            Remove-Item $partLog -Force -ErrorAction SilentlyContinue
            return
        }
    } finally { $env:CIS_CERT_PASSWORD = $oldPw }
    if ($IsWindows -and (Test-Path $sectionLog)) {
        # Uitvoer van het aparte venster ook hier tonen
        Get-Content $sectionLog | Where-Object { $_ -notmatch '^\*{10,}' -and $_ -notmatch '^(Start time|End time|Username|RunAs User|Configuration Name|Machine|Host Application|Process ID|PSVersion|PSEdition|GitCommitId|OS|Platform|PSCompatibleVersions|PSRemotingProtocolVersion|SerializationVersion|WSManStackVersion|PowerShell transcript start|PowerShell transcript end|Transcript started)' } |
            ForEach-Object { Write-Host "  | $_" }
    }
    if (Test-Path $partLog) {
        foreach ($e in (Get-Content $partLog -Raw | ConvertFrom-Json).datasets) { $log.Add($e) }
        Remove-Item $partLog -Force
    } else {
        $log.Add([ordered]@{ dataset = "$($Section.ToLower()).*"; source = "apart pwsh-proces ($Section)"; success = $false
            error = "Het $Section-proces gaf geen resultaat" })
    }
}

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
        $entry.error = Get-CisErrorText $_
        Write-Host ("  [fout] {0}: {1}" -f $Name, $entry.error) -ForegroundColor Red
    }
    $entry.durationMs = [int]((Get-Date) - $t0).TotalMilliseconds
    $log.Add($entry)
}

$cert = $null
if (-not $isInteractive) {
    if (-not $CertificatePassword -and $env:CIS_CERT_PASSWORD) { $CertificatePassword = $env:CIS_CERT_PASSWORD }
    if ($cfg.certificatePath -and -not $CertificatePassword) {
        $CertificatePassword = Read-Host -AsSecureString 'Wachtwoord van het PFX-bestand' | ConvertFrom-SecureString -AsPlainText
    }
    $cert = Get-CisAuditCertificate -Config $cfg -Password $CertificatePassword
}
$auditorAccount = $null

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

if ($OnlySection) {
    $logDir = Join-Path $runDir 'logs'
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    try { Start-Transcript -Path (Join-Path $logDir "$($OnlySection.ToLower()).log") -Force | Out-Null } catch { }
    $Host.UI.RawUI.WindowTitle = "CIS-audit: $OnlySection ($($cfg.tenantDomain))"
}
if (-not $OnlySection) {
Write-Host "CIS-collectie voor $($cfg.customer) ($($cfg.tenantDomain)) -> $runDir"

# ================================================================== Microsoft Graph
Write-Host 'Microsoft Graph'
Import-Module Microsoft.Graph.Authentication
if ($isInteractive) {
    # Inlogvenster van Microsoft (gebruikersnaam, wachtwoord, MFA) via de app Microsoft Graph Command Line Tools.
    # Rechten = deze scopes, maar nooit meer dan de rol van het account (Global Reader = alleen lezen).
    $scopes = Get-CisGraphDelegatedScopes
    $tenantArg = if ($cfg.tenantId) { $cfg.tenantId } else { $cfg.tenantDomain }
    Write-Host '  Log in met het account van de klant (er opent een Microsoft-inlogvenster)' -ForegroundColor Cyan
    Connect-MgGraph -TenantId $tenantArg -Scopes $scopes -ContextScope Process -NoWelcome
    $ctx = Get-MgContext
    $auditorAccount = $ctx.Account
    if ($cfg.tenantId -and "$($ctx.TenantId)" -ne "$($cfg.tenantId)") {
        throw "Ingelogd in tenant $($ctx.TenantId), maar de configuratie verwacht $($cfg.tenantId). Log in met een account van de klant."
    }
    $cfg.tenantId = $ctx.TenantId
    if (-not $cfg.account) { $cfg.account = $auditorAccount }
    $grantedScopes = @($ctx.Scopes)
    $missingScopes = @($scopes | Where-Object { $_ -notin $ctx.Scopes })
    if ($missingScopes) {
        Write-Host ("  [let op] geen toestemming voor: {0}. Laat een beheerder van de klant eenmalig toestemming geven, zie setup/Get-CisGraphConsentLink.ps1" -f ($missingScopes -join ', ')) -ForegroundColor Yellow
    }
    $log.Add([ordered]@{ dataset = 'auth.interactive'; source = 'Connect-MgGraph (gedelegeerd)'; success = $true
        account = $auditorAccount; tenantId = $ctx.TenantId; grantedScopes = @($ctx.Scopes); missingScopes = $missingScopes })
} else {
    Connect-MgGraph -TenantId $cfg.tenantId -ClientId $cfg.appId -Certificate $cert -NoWelcome
}

Save-Dataset 'graph.organization' 'GET /v1.0/organization' { Invoke-Graph '/v1.0/organization' }
Save-Dataset 'graph.domains' 'GET /v1.0/domains' { Invoke-Graph '/v1.0/domains' }
if ($isInteractive -and $cfg.tenantDomain -notlike '*.onmicrosoft.com') {
    # Bij een eigen domein: SharePoint-beheer-URL afleiden van het *.onmicrosoft.com-domein
    $initial = (Get-Content (Join-Path $rawDir 'graph.domains.json') -Raw | ConvertFrom-Json).data |
        Where-Object { $_.isInitial } | Select-Object -First 1
    if ($initial) { $cfg.spoAdminUrl = "https://$(($initial.id -split '\.')[0])-admin.sharepoint.com" }
}
Save-Dataset 'graph.users' 'GET /v1.0/users?$select=id,userPrincipalName,accountEnabled,onPremisesSyncEnabled,userType' {
    Invoke-Graph '/v1.0/users?$select=id,userPrincipalName,accountEnabled,onPremisesSyncEnabled,userType&$top=999'
}
Save-Dataset 'graph.privilegedRoleMembers' 'GET /v1.0/directoryRoles + /members (actieve toewijzingen)' {
    $roles = Invoke-Graph '/v1.0/directoryRoles'
    , @(foreach ($r in $roles) {
        [ordered]@{
            roleTemplateId  = $r.roleTemplateId
            roleDisplayName = $r.displayName
            members         = Invoke-Graph "/v1.0/directoryRoles/$($r.id)/members?`$select=id,displayName,userPrincipalName,onPremisesSyncEnabled,accountEnabled,assignedLicenses"
        }
    })
}
Save-Dataset 'graph.roleGroupMembers' 'GET /v1.0/groups/{id}/members voor groepen met een directoryrol (1.1.3)' {
    # CIS 1.1.3 telt ook de gebruikers in (role-assignable) groepen die de rol Global Administrator hebben
    $roles = Invoke-Graph '/v1.0/directoryRoles'
    $groupIds = [System.Collections.Generic.HashSet[string]]::new()
    foreach ($r in $roles) {
        $members = Invoke-Graph "/v1.0/directoryRoles/$($r.id)/members?`$select=id"
        foreach ($m in $members) { if ($m.'@odata.type' -eq '#microsoft.graph.group') { [void]$groupIds.Add($m.id) } }
    }
    , @(foreach ($g in $groupIds) {
        [ordered]@{
            groupId = $g
            members = Invoke-Graph "/v1.0/groups/$g/members?`$select=id,displayName,userPrincipalName"
        }
    })
}
# bèta: bevat ook sessiebesturing zoals Token Protection (secureSignInSession)
Save-Dataset 'graph.activityBasedTimeoutPolicies' 'GET /v1.0/policies/activityBasedTimeoutPolicies' {
    # Idle session timeout uit het M365 admin center (1.3.2); vereist Policy.Read.All
    Invoke-Graph '/v1.0/policies/activityBasedTimeoutPolicies'
}
Save-Dataset 'graph.conditionalAccessPolicies' 'GET /beta/identity/conditionalAccess/policies' {
    Invoke-Graph '/beta/identity/conditionalAccess/policies'
}
Save-Dataset 'graph.namedLocations' 'GET /v1.0/identity/conditionalAccess/namedLocations' {
    Invoke-Graph '/v1.0/identity/conditionalAccess/namedLocations'
}
Save-Dataset 'graph.authorizationPolicy' 'GET /v1.0/policies/authorizationPolicy' {
    Invoke-Graph '/v1.0/policies/authorizationPolicy' -Single
}
Save-Dataset 'graph.userRegistrationDetails' 'GET /v1.0/reports/authenticationMethods/userRegistrationDetails' {
    Invoke-Graph '/v1.0/reports/authenticationMethods/userRegistrationDetails'
}
if ($isInteractive -and 'SharePointTenantSettings.Read.All' -notin $grantedScopes) {
    Skip-Dataset 'graph.sharepointSettings' 'GET /v1.0/admin/sharepoint/settings' 'Niet opgevraagd in de interactieve modus (scope SharePointTenantSettings.Read.All wordt niet gevraagd); beoordeel handmatig'
} else {
    Save-Dataset 'graph.sharepointSettings' 'GET /v1.0/admin/sharepoint/settings' {
        Invoke-Graph '/v1.0/admin/sharepoint/settings' -Single
    }
}
Save-Dataset 'graph.securityDefaults' 'GET /v1.0/policies/identitySecurityDefaultsEnforcementPolicy' {
    Invoke-Graph '/v1.0/policies/identitySecurityDefaultsEnforcementPolicy' -Single
}
Save-Dataset 'graph.subscribedSkus' 'GET /v1.0/subscribedSkus' {
    # Invoke-Graph geeft de lijst als één object terug: eerst in een variabele, anders krijgt Select-Object de hele array
    $skus = Invoke-Graph '/v1.0/subscribedSkus'
    # servicePlans en prepaidUnits: nodig om vast te stellen of Entra ID P2 / ID Governance actief is (5.3.x)
    , @($skus | ForEach-Object {
        [pscustomobject]@{
            skuId            = $_.skuId
            skuPartNumber    = $_.skuPartNumber
            capabilityStatus = $_.capabilityStatus
            consumedUnits    = $_.consumedUnits
            prepaidUnits     = $_.prepaidUnits
            servicePlans     = @($_.servicePlans | ForEach-Object {
                [pscustomobject]@{ servicePlanName = $_.servicePlanName; provisioningStatus = $_.provisioningStatus }
            })
        }
    })
}
Save-Dataset 'graph.groups' 'GET /v1.0/groups (Microsoft 365-groepen)' {
    Invoke-Graph "/v1.0/groups?`$filter=groupTypes/any(c:c eq 'Unified')&`$select=id,displayName,visibility,createdDateTime&`$top=999"
}
Save-Dataset 'graph.thirdPartyStorage' 'GET /v1.0/servicePrincipals (appId c1f33bc0-..., Microsoft 365 on the web: opslag bij derden)' {
    # 1.3.7: de instelling in het admin center zet deze service principal aan/uit; ontbreekt hij, dan staat de optie aan
    Invoke-Graph "/v1.0/servicePrincipals?`$filter=appId eq 'c1f33bc0-bdb4-4248-ba9b-096807ddb43e'&`$select=id,appId,displayName,accountEnabled"
}
Save-Dataset 'graph.b2bManagementPolicy' 'GET /beta/legacy/policies (B2BManagementPolicy)' {
    # 5.1.6.1 toegestane/geblokkeerde domeinen voor gastuitnodigingen; geen gedocumenteerde API, alleen deze bèta-route
    $policies = Invoke-Graph '/beta/legacy/policies'
    $found = $null
    foreach ($p in $policies) {
        foreach ($d in @($p.definition)) {
            $obj = if ($d -is [string]) { $d | ConvertFrom-Json } else { $d }
            if ($obj.PSObject.Properties.Name -contains 'B2BManagementPolicy') { $found = [ordered]@{ id = $p.id; definition = $obj } }
        }
    }
    if (-not $found) {
        throw "B2BManagementPolicy niet gevonden in /beta/legacy/policies (wel: $((@($policies) | ForEach-Object { $_.displayName }) -join ', '))"
    }
    $found
}
Save-Dataset 'graph.adminConsentRequestPolicy' 'GET /v1.0/policies/adminConsentRequestPolicy' {
    Invoke-Graph '/v1.0/policies/adminConsentRequestPolicy' -Single
}
Save-Dataset 'graph.authenticationMethodsPolicy' 'GET /beta/policies/authenticationMethodsPolicy' {
    Invoke-Graph '/beta/policies/authenticationMethodsPolicy' -Single
}
Save-Dataset 'graph.directorySettings' 'GET /v1.0/groupSettings (o.a. Password Rule Settings, Group.Unified)' {
    $groupSettings = Invoke-Graph '/v1.0/groupSettings'
    , @($groupSettings | ForEach-Object {
        $vals = [ordered]@{}
        foreach ($v in $_.values) { $vals[$v.name] = $v.value }
        [ordered]@{ displayName = $_.displayName; templateId = $_.templateId; values = $vals }
    })
}
Save-Dataset 'graph.appManagementPolicy' 'GET /v1.0/policies/defaultAppManagementPolicy' {
    Invoke-Graph '/v1.0/policies/defaultAppManagementPolicy' -Single
}
Save-Dataset 'graph.perUserMfa' 'GET /beta/users/{id}/authentication/requirements (ingeschakelde member-gebruikers)' {
    $users = Invoke-Graph "/v1.0/users?`$filter=userType eq 'Member' and accountEnabled eq true&`$select=id,userPrincipalName&`$top=999"
    , @(foreach ($u in $users) {
        $r = Invoke-Graph "/beta/users/$($u.id)/authentication/requirements" -Single
        [ordered]@{ userPrincipalName = $u.userPrincipalName; perUserMfaState = $r.perUserMfaState }
    })
}
Save-Dataset 'graph.deviceRegistrationPolicy' 'GET /beta/policies/deviceRegistrationPolicy' {
    Invoke-Graph '/beta/policies/deviceRegistrationPolicy' -Single
}
Save-Dataset 'graph.pimRolePolicies' 'GET /v1.0/policies/roleManagementPolicyAssignments (Global Administrator, Privileged Role Administrator)' {
    $roles = @{ '62e90394-69f5-4237-9190-012177145e10' = 'Global Administrator'; 'e8611ab8-c189-46e8-94e1-60213ab1f814' = 'Privileged Role Administrator' }
    , @(foreach ($id in $roles.Keys) {
        $a = Invoke-Graph "/v1.0/policies/roleManagementPolicyAssignments?`$filter=scopeId eq '/' and scopeType eq 'DirectoryRole' and roleDefinitionId eq '$id'&`$expand=policy(`$expand=rules)"
        [ordered]@{ roleDefinitionId = $id; roleName = $roles[$id]; rules = @($a | Select-Object -First 1 | ForEach-Object { $_.policy.rules }) }
    })
}
Save-Dataset 'graph.roleAssignmentScheduleInstances' 'GET /v1.0/roleManagement/directory/roleAssignmentScheduleInstances' {
    Invoke-Graph '/v1.0/roleManagement/directory/roleAssignmentScheduleInstances?$expand=principal'
}
Save-Dataset 'graph.privilegedRoleDefinitions' 'GET /beta/roleManagement/directory/roleDefinitions?$filter=isPrivileged eq true' {
    # CIS 5.3.1: rollen met de markering 'Privileged' (ingebouwd en aangepast)
    Invoke-Graph '/beta/roleManagement/directory/roleDefinitions?$filter=isPrivileged eq true&$select=id,displayName,isPrivileged,isBuiltIn,isEnabled,templateId'
}
Save-Dataset 'graph.accessReviews' 'GET /v1.0/identityGovernance/accessReviews/definitions' {
    Invoke-Graph '/v1.0/identityGovernance/accessReviews/definitions'
}
Save-Dataset 'graph.intuneSettings' 'GET /v1.0/deviceManagement/settings' {
    (Invoke-Graph '/v1.0/deviceManagement?$select=settings' -Single).settings
}
Save-Dataset 'graph.enrollmentRestrictions' 'GET /beta/deviceManagement/deviceEnrollmentConfigurations' {
    # CIS 4.2 gebruikt beta: alleen daar staat androidForWorkRestriction in
    Invoke-Graph '/beta/deviceManagement/deviceEnrollmentConfigurations'
}
Save-Dataset 'graph.adminAppsAndServices' 'GET /beta/admin/appsAndServices' {
    Invoke-Graph '/beta/admin/appsAndServices' -Single
}
Save-Dataset 'graph.adminForms' 'GET /beta/admin/forms' {
    Invoke-Graph '/beta/admin/forms' -Single
}
if ($isInteractive -and 'OnPremDirectorySynchronization.Read.All' -notin $grantedScopes) {
    Skip-Dataset 'graph.onPremisesSynchronization' 'GET /v1.0/directory/onPremisesSynchronization' 'Geen toestemming voor scope OnPremDirectorySynchronization.Read.All (beheerder van de klant moet opnieuw toestemming geven, zie setup/Get-CisGraphConsentLink.ps1); beoordeel handmatig'
} else {
    Save-Dataset 'graph.onPremisesSynchronization' 'GET /v1.0/directory/onPremisesSynchronization' {
        Invoke-Graph '/v1.0/directory/onPremisesSynchronization'
    }
    # Microsoft staat dit endpoint gedelegeerd alleen toe voor de rol Global Administrator; met Global Reader
    # volgt Forbidden. Dat is geen fout van de run: 5.1.8.1 wordt dan handmatig (alleen relevant bij hybride).
    $last = $log[$log.Count - 1]
    if ($isInteractive -and -not $last.success -and "$($last.error)" -match 'Forbidden|Authorization_RequestDenied|403|Insufficient privileges') {
        $last.skipped = $true
        $last.error = "Geen toegang met dit account: Microsoft staat GET directory/onPremisesSynchronization alleen toe voor de rol Global Administrator ($($last.error)); beoordeel handmatig"
        Write-Host '  [let op] graph.onPremisesSynchronization: alleen leesbaar met Global Administrator; 5.1.8.1 wordt handmatig' -ForegroundColor Yellow
    }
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
    # Eigen domeinen plus het initiële *.onmicrosoft.com-domein (CIS 2.1.10 telt dat mee); niet *.mail.onmicrosoft.com
    foreach ($d in $domains.data | Where-Object { $_.isVerified -and ($_.id -notlike '*.onmicrosoft.com' -or ($_.isInitial -and $_.id -notlike '*.mail.onmicrosoft.com')) }) {
        $txt = @(Get-TxtRecord $d.id)
        $entry = [ordered]@{ txt = $txt; dmarc = @(Get-TxtRecord "_dmarc.$($d.id)") }
        # SPF met redirect=: CIS 2.1.8 toetst dan het record waarnaar verwezen wordt
        $spf = @($txt | Where-Object { $_ -like 'v=spf1*' })
        if ($spf.Count -eq 1 -and $spf[0] -match 'redirect=([^\s]+)') {
            $entry.spfRedirect = [ordered]@{ domain = $Matches[1]; txt = @(Get-TxtRecord $Matches[1]) }
        }
        # Subdomein: DMARC van het organisatiedomein (laatste twee labels) voor de terugval uit RFC 7489
        $labels = $d.id.Split('.')
        if ($labels.Count -gt 2) {
            $org = ($labels[-2..-1] -join '.')
            $entry.orgDomain = $org
            $entry.orgDmarc = @(Get-TxtRecord "_dmarc.$org")
        }
        $out[$d.id] = $entry
    }
    $out
}
Remove-CisSession Disconnect-MgGraph
}  # einde: niet -OnlySection

# Exchange Online en Security & Compliance in een eigen pwsh-proces: de Graph- en Exchange-modules laden
# verschillende MSAL-versies en zitten elkaar in één proces in de weg (Graph SDK issue #3576).
if (-not $OnlySection -and -not ($SkipExchange -and $SkipCompliance)) {
    Write-Host 'Exchange Online en Security & Compliance (apart proces)'
    Invoke-CisSectionProcess 'Exchange'
}
if ($OnlySection -eq 'Exchange' -and $isInteractive) {
    $exoModule = Get-Module ExchangeOnlineManagement -ListAvailable | Sort-Object Version -Descending | Select-Object -First 1
    Import-Module ExchangeOnlineManagement -ErrorAction SilentlyContinue
    $canDisableWam = [bool](Get-Command Connect-ExchangeOnline -ErrorAction SilentlyContinue) -and
        (Get-Command Connect-ExchangeOnline).Parameters.ContainsKey('DisableWAM')
    if ($exoModule -and -not $canDisableWam) {
        Write-Host ("  [let op] ExchangeOnlineManagement {0} kent -DisableWAM niet; inloggen gaat via WAM, wat in sommige terminals mislukt. " +
            "Update met: Update-Module ExchangeOnlineManagement") -f $exoModule.Version -ForegroundColor Yellow
    }
}

# ================================================================== Exchange Online
if ($OnlySection -eq 'Exchange' -and -not $SkipExchange) {
    Write-Host 'Exchange Online'
    try {
        Import-Module ExchangeOnlineManagement
        if ($isInteractive) {
            # WAM (Windows-aanmeldbroker) geeft in sommige terminals een NullReferenceException; gewoon browservenster gebruiken
            $exoArgs = @{ UserPrincipalName = $cfg.account; ShowBanner = $false }
            if ((Get-Command Connect-ExchangeOnline).Parameters.ContainsKey('DisableWAM')) { $exoArgs.DisableWAM = $true }
            Write-Host '  Inloggen bij Exchange Online: er opent een browservenster of -tabblad (kijk ook achter andere vensters).' -ForegroundColor Cyan
            Connect-ExchangeOnline @exoArgs
        } else {
            Connect-ExchangeOnline -AppId $cfg.appId -Organization $cfg.tenantDomain -Certificate $cert -ShowBanner:$false
        }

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
            , @(Get-SafeAttachmentPolicy | Select-Object Name, Identity, Enable, Action, QuarantineTag)
        }
        Save-Dataset 'exo.safeAttachmentRules' 'Get-SafeAttachmentRule' {
            # CIS 2.1.4: prioriteit van aangepaste Safe Attachments-beleidsregels
            , @(Get-SafeAttachmentRule -ErrorAction SilentlyContinue | Select-Object Name, SafeAttachmentPolicy, State, Priority)
        }
        Save-Dataset 'exo.atpPolicyForO365' 'Get-AtpPolicyForO365' {
            Get-AtpPolicyForO365 | Select-Object EnableATPForSPOTeamsODB, EnableSafeDocs, AllowSafeDocsOpen
        }
        Save-Dataset 'exo.antiPhishPolicies' 'Get-AntiPhishPolicy' {
            , @(Get-AntiPhishPolicy | Select-Object Identity, IsDefault, Enabled, PhishThresholdLevel, EnableMailboxIntelligence,
                EnableMailboxIntelligenceProtection, EnableSpoofIntelligence, EnableTargetedUserProtection, EnableOrganizationDomainsProtection,
                TargetedUserProtectionAction, TargetedDomainProtectionAction, MailboxIntelligenceProtectionAction,
                EnableFirstContactSafetyTips, EnableSimilarUsersSafetyTips, EnableSimilarDomainsSafetyTips,
                EnableUnusualCharactersSafetyTips, HonorDmarcPolicy,
                @{ n = 'TargetedUsersToProtect'; e = { @($_.TargetedUsersToProtect | ForEach-Object { "$_" }) } })
        }
        Save-Dataset 'exo.antiPhishRules' 'Get-AntiPhishRule' {
            , @(Get-AntiPhishRule | Select-Object Name, AntiPhishPolicy, Priority, State,
                @{ n = 'SentTo'; e = { @($_.SentTo | ForEach-Object { "$_" }) } },
                @{ n = 'SentToMemberOf'; e = { @($_.SentToMemberOf | ForEach-Object { "$_" }) } },
                @{ n = 'RecipientDomainIs'; e = { @($_.RecipientDomainIs | ForEach-Object { "$_" }) } })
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
        Save-Dataset 'exo.teamsProtectionPolicyRule' 'Get-TeamsProtectionPolicyRule' {
            # 2.4.4: uitzonderingen op ZAP voor Teams (geen regel = geen uitzonderingen)
            , @(Get-TeamsProtectionPolicyRule -ErrorAction SilentlyContinue | Select-Object Identity, State,
                @{ n = 'ExceptIfSentTo'; e = { @($_.ExceptIfSentTo | ForEach-Object { "$_" }) } },
                @{ n = 'ExceptIfSentToMemberOf'; e = { @($_.ExceptIfSentToMemberOf | ForEach-Object { "$_" }) } },
                @{ n = 'ExceptIfRecipientDomainIs'; e = { @($_.ExceptIfRecipientDomainIs | ForEach-Object { "$_" }) } })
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
        Save-Dataset 'exo.malwareFilterRules' 'Get-MalwareFilterRule' {
            # CIS 2.1.11: het beleid moet een regel met State = Enabled hebben
            , @(Get-MalwareFilterRule | Select-Object Name, MalwareFilterPolicy, State, Priority)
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
                PersonalAccountsEnabled, PersonalAccountCalendarsEnabled, BookingsMailboxCreationEnabled)
        }
        Save-Dataset 'exo.presetPolicyRules' 'Get-EOPProtectionPolicyRule + Get-ATPProtectionPolicyRule' {
            $sel = { $_ | Select-Object Identity, Name, State, Priority,
                @{ n = 'SentTo'; e = { @($_.SentTo | ForEach-Object { "$_" }) } },
                @{ n = 'SentToMemberOf'; e = { @($_.SentToMemberOf | ForEach-Object { "$_" }) } },
                @{ n = 'RecipientDomainIs'; e = { @($_.RecipientDomainIs | ForEach-Object { "$_" }) } } }
            [ordered]@{
                eop = @(Get-EOPProtectionPolicyRule | ForEach-Object $sel)
                atp = @(Get-ATPProtectionPolicyRule -ErrorAction SilentlyContinue | ForEach-Object $sel)
            }
        }
        Save-Dataset 'exo.emailTenantSettings' 'Get-EmailTenantSettings' {
            # 2.4.1 Priority account protection
            Get-EmailTenantSettings | Select-Object Identity, EnablePriorityAccountProtection
        }
        Save-Dataset 'exo.mailboxAudit' 'Get-EXOMailbox -PropertySets Audit (gebruikersmailboxen)' {
            , @(Get-EXOMailbox -RecipientTypeDetails UserMailbox -ResultSize Unlimited -PropertySets Minimum, Audit |
                Select-Object UserPrincipalName, AuditEnabled,
                @{ n = 'AuditAdmin'; e = { @($_.AuditAdmin | ForEach-Object { "$_" }) } },
                @{ n = 'AuditDelegate'; e = { @($_.AuditDelegate | ForEach-Object { "$_" }) } },
                @{ n = 'AuditOwner'; e = { @($_.AuditOwner | ForEach-Object { "$_" }) } })
        }
        Save-Dataset 'exo.reportSubmissionPolicy' 'Get-ReportSubmissionPolicy' {
            Get-ReportSubmissionPolicy | Select-Object Identity, ReportChatMessageEnabled, ReportChatMessageToCustomizedAddressEnabled,
                EnableReportToMicrosoft, ReportJunkToCustomizedAddress, ReportNotJunkToCustomizedAddress, ReportPhishToCustomizedAddress,
                @{ n = 'ReportJunkAddresses'; e = { @($_.ReportJunkAddresses | ForEach-Object { "$_" }) } },
                @{ n = 'ReportNotJunkAddresses'; e = { @($_.ReportNotJunkAddresses | ForEach-Object { "$_" }) } },
                @{ n = 'ReportPhishAddresses'; e = { @($_.ReportPhishAddresses | ForEach-Object { "$_" }) } }
        }
    } catch {
        $log.Add([ordered]@{ dataset = 'exo.*'; source = 'Connect-ExchangeOnline'; success = $false; error = $_.Exception.Message })
        Write-Host "  [fout] verbinden met Exchange Online: $($_.Exception.Message)" -ForegroundColor Red
    } finally {
        Remove-CisSession Disconnect-ExchangeOnline @{ Confirm = $false }
    }
}

# ================================================================== Security & Compliance (Purview)
if ($OnlySection -eq 'Exchange' -and -not $SkipCompliance) {
    Write-Host 'Security & Compliance (Purview)'
    try {
        Import-Module ExchangeOnlineManagement
        if ($isInteractive) {
            $ippsArgs = @{ UserPrincipalName = $cfg.account; ShowBanner = $false }
            if ((Get-Command Connect-IPPSSession).Parameters.ContainsKey('DisableWAM')) { $ippsArgs.DisableWAM = $true }
            Write-Host '  Inloggen bij Security & Compliance: er opent een browservenster of -tabblad.' -ForegroundColor Cyan
            Connect-IPPSSession @ippsArgs
        } else {
            Connect-IPPSSession -AppId $cfg.appId -Organization $cfg.tenantDomain -Certificate $cert -ShowBanner:$false
        }
        Save-Dataset 'ipps.dlpPolicies' 'Get-DlpCompliancePolicy' {
            , @(Get-DlpCompliancePolicy | Select-Object Name, Mode, Enabled, Workload,
                @{ n = 'Locations'; e = { @($_.Locations | ForEach-Object { "$_" }) } },
                @{ n = 'ExchangeLocation'; e = { @($_.ExchangeLocation | ForEach-Object { "$_" }) } },
                @{ n = 'SharePointLocation'; e = { @($_.SharePointLocation | ForEach-Object { "$_" }) } },
                @{ n = 'OneDriveLocation'; e = { @($_.OneDriveLocation | ForEach-Object { "$_" }) } },
                @{ n = 'TeamsLocation'; e = { @($_.TeamsLocation | ForEach-Object { "$_" }) } },
                @{ n = 'TeamsLocationException'; e = { @($_.TeamsLocationException | ForEach-Object { "$_" }) } },
                @{ n = 'EnforcementPlanes'; e = { @($_.EnforcementPlanes | ForEach-Object { "$_" }) } },
                @{ n = 'LocationInclusions'; e = { @($_.LocationInclusions | ForEach-Object { "$_" }) } },
                @{ n = 'LocationExclusions'; e = { @($_.LocationExclusions | ForEach-Object { "$_" }) } })
        }
        Save-Dataset 'ipps.labelPolicies' 'Get-LabelPolicy' {
            , @(Get-LabelPolicy -WarningAction Ignore | Select-Object Name, Enabled, Mode, Type,
                @{ n = 'Labels'; e = { @($_.Labels | ForEach-Object { "$_" }) } },
                @{ n = 'ExchangeLocation'; e = { @($_.ExchangeLocation | ForEach-Object { "$_" }) } })
        }
        Save-Dataset 'ipps.protectionAlerts' 'Get-ProtectionAlert (RecipientTags Priority account)' {
            # CIS 2.4.1: waarschuwingsbeleid voor prioriteitsaccounts (Phish en Malware)
            , @(Get-ProtectionAlert | Where-Object { "$($_.RecipientTags)" -match 'Priority account' } |
                Select-Object Name, ThreatType, Severity, Filter, NotificationEnabled, Disabled,
                @{ n = 'RecipientTags'; e = { @($_.RecipientTags | ForEach-Object { "$_" }) } },
                @{ n = 'NotifyUser'; e = { @($_.NotifyUser | ForEach-Object { "$_" }) } })
        }
    } catch {
        $log.Add([ordered]@{ dataset = 'ipps.*'; source = 'Connect-IPPSSession'; success = $false; error = $_.Exception.Message })
        Write-Host "  [fout] verbinden met Security & Compliance: $($_.Exception.Message)" -ForegroundColor Red
    } finally {
        Remove-CisSession Disconnect-ExchangeOnline @{ Confirm = $false }
    }
}

# ================================================================== Microsoft Teams (eigen pwsh-proces)
if (-not $SkipTeams -and -not $OnlySection) {
    Write-Host 'Microsoft Teams (apart proces)'
    Invoke-CisSectionProcess 'Teams'
}
if ($OnlySection -eq 'Teams') {
    Write-Host 'Microsoft Teams'
    try {
        Import-Module MicrosoftTeams
        if ($isInteractive) {
            # Vanaf MicrosoftTeams 7.9 is WAM standaard; met -DisableWAM wordt het een gewoon browservenster
            $teamsArgs = @{ TenantId = $cfg.tenantId; AccountId = $cfg.account }
            $teamsVersion = (Get-Module MicrosoftTeams).Version
            Write-Host "  MicrosoftTeams-module: versie $teamsVersion"
            if ((Get-Command Connect-MicrosoftTeams).Parameters.ContainsKey('DisableWAM')) {
                $teamsArgs.DisableWAM = $true
                # Met -AccountId probeert de module eerst stil in te loggen via WAM met het Windows-account van deze pc
                # (AADSTS50020 als dat een ander tenant is). Zonder -AccountId volgt direct het browservenster.
                $teamsArgs.Remove('AccountId')
                Write-Host "  Inloggen bij Teams (-DisableWAM): er opent een browservenster of -tabblad. Kies daar $($cfg.account)." -ForegroundColor Cyan
            } else {
                Write-Host "  [let op] MicrosoftTeams $teamsVersion kent -DisableWAM niet; inloggen gaat via WAM, wat vaak mislukt (WAM Error 3399614467)." -ForegroundColor Yellow
                Write-Host '  Installeer een nieuwere versie: Install-Module MicrosoftTeams -Scope CurrentUser -Force -AllowClobber' -ForegroundColor Yellow
            }
            try {
                Connect-MicrosoftTeams @teamsArgs | Out-Null
            } catch {
                if ("$($_.Exception.Message)" -match 'AADSTS50020') {
                    throw "Teams logde in met een ander account dan $($cfg.account) (waarschijnlijk het Windows-account van deze pc, via WAM). Oorspronkelijke fout: $($_.Exception.Message)"
                }
                if (-not $teamsArgs.DisableWAM -and "$($_.Exception.Message)" -match 'WAM') {
                    throw "MicrosoftTeams $teamsVersion logt in via WAM en dat mislukt hier. Installeer een versie met -DisableWAM (7.9 of nieuwer): Install-Module MicrosoftTeams -Scope CurrentUser -Force -AllowClobber. Oorspronkelijke fout: $($_.Exception.Message)"
                }
                throw
            }
        } else {
            Connect-MicrosoftTeams -TenantId $cfg.tenantId -ApplicationId $cfg.appId -Certificate $cert | Out-Null
        }

        Save-Dataset 'teams.federationConfiguration' 'Get-CsTenantFederationConfiguration' {
            $f = Get-CsTenantFederationConfiguration
            $allowed = $f.AllowedDomains
            $list = @($allowed.AllowedDomain | ForEach-Object { $_.Domain } | Where-Object { $_ })
            [ordered]@{
                AllowFederatedUsers  = $f.AllowFederatedUsers
                AllowAllKnownDomains = ("$allowed" -match 'AllowAllKnownDomains')
                AllowedDomainsRaw    = "$allowed"
                AllowedDomainsList   = $list
                BlockedDomains       = @($f.BlockedDomains | ForEach-Object { "$_" })
                AllowTeamsConsumer   = $f.AllowTeamsConsumer
                AllowTeamsConsumerInbound      = $f.AllowTeamsConsumerInbound
                ExternalAccessWithTrialTenants = "$($f.ExternalAccessWithTrialTenants)"
                AllowPublicUsers     = $f.AllowPublicUsers
            }
        }
        Save-Dataset 'teams.externalAccessPolicy' 'Get-CsExternalAccessPolicy -Identity Global' {
            # CIS 8.2.1-8.2.3: het Global-beleid is de eerste manier om te slagen
            Get-CsExternalAccessPolicy -Identity Global | Select-Object Identity, EnableFederationAccess, EnableTeamsConsumerAccess,
                EnableTeamsConsumerInbound
        }
        Save-Dataset 'teams.meetingPolicies' 'Get-CsTeamsMeetingPolicy' {
            , @(Get-CsTeamsMeetingPolicy | Select-Object Identity, AllowAnonymousUsersToJoinMeeting, AllowAnonymousUsersToStartMeeting,
                AutoAdmittedUsers, AllowPSTNUsersToBypassLobby, AllowExternalParticipantGiveRequestControl,
                MeetingChatEnabledType, DesignatedPresenterRoleMode, AllowExternalNonTrustedMeetingChat, AllowCloudRecording)
        }
        Save-Dataset 'teams.clientConfiguration' 'Get-CsTeamsClientConfiguration' {
            Get-CsTeamsClientConfiguration | Select-Object AllowDropBox, AllowBox, AllowGoogleDrive, AllowShareFile, AllowEgnyte, AllowEmailIntoChannel
        }
        Save-Dataset 'teams.appPermissionPolicies' 'Get-CsTeamsAppPermissionPolicy' {
            , @(Get-CsTeamsAppPermissionPolicy | Select-Object Identity, DefaultCatalogAppsType, GlobalCatalogAppsType, PrivateCatalogAppsType,
                @{ n = 'GlobalCatalogAppsCount'; e = { @($_.GlobalCatalogApps).Count } },
                @{ n = 'PrivateCatalogAppsCount'; e = { @($_.PrivateCatalogApps).Count } })
        }
        Save-Dataset 'teams.messagingPolicies' 'Get-CsTeamsMessagingPolicy' {
            , @(Get-CsTeamsMessagingPolicy | Select-Object Identity, AllowSecurityEndUserReporting)
        }
    } catch {
        $log.Add([ordered]@{ dataset = 'teams.*'; source = 'Connect-MicrosoftTeams'; success = $false; error = $_.Exception.Message })
        Write-Host "  [fout] verbinden met Teams: $($_.Exception.Message)" -ForegroundColor Red
    } finally {
        Remove-CisSession Disconnect-MicrosoftTeams
    }
}

# ================================================================== SharePoint Online
# App-only via PnP: vereist Sites.FullControl.All (er is geen alleen-lezen-variant). Er worden uitsluitend Get-cmdlets uitgevoerd.
# Interactief via de SharePoint Online Management Shell (Microsofts eigen app, alleen Windows); het account moet
# SharePoint Administrator zijn, Global Reader is voor deze cmdlets niet genoeg.
$spoTenantProps = @('SharingCapability', 'OneDriveSharingCapability', 'DefaultSharingLinkType', 'DefaultLinkPermission',
    'EnableAzureADB2BIntegration', 'ExternalUserExpirationRequired', 'ExternalUserExpireInDays', 'EmailAttestationRequired',
    'EmailAttestationReAuthDays', 'DisallowInfectedFileDownload', 'PreventExternalUsersFromResharing',
    'LegacyAuthProtocolsEnabled', 'SharingDomainRestrictionMode',
    @{ n = 'SharingAllowedDomainList'; e = { "$($_.SharingAllowedDomainList)" } },
    @{ n = 'SharingBlockedDomainList'; e = { "$($_.SharingBlockedDomainList)" } },
    @{ n = 'WhoCanShareAllowListInTenant'; e = { "$($_.WhoCanShareAllowListInTenant)" } },
    @{ n = 'WhoCanShareAuthenticatedGuestAllowList'; e = { @($_.WhoCanShareAuthenticatedGuestAllowList | ForEach-Object { "$_" }) } },
    @{ n = 'GuestSharingGroupAllowListInTenantByPrincipalIdentity'; e = { @($_.GuestSharingGroupAllowListInTenantByPrincipalIdentity | ForEach-Object { "$_" }) } })
if (-not $SkipSharePoint -and -not $OnlySection) {
    Write-Host 'SharePoint Online (apart proces)'
    Invoke-CisSectionProcess 'SharePoint'
}
if ($OnlySection -eq 'SharePoint' -and $isInteractive) {
    Write-Host 'SharePoint Online (interactief)'
    try {
        if (-not $IsWindows) {
            throw 'SharePoint in de interactieve modus werkt alleen op Windows (module Microsoft.Online.SharePoint.PowerShell). De SharePoint-controls worden handmatig.'
        }
        try { Import-Module Microsoft.Online.SharePoint.PowerShell -DisableNameChecking -ErrorAction Stop }
        catch { Import-Module Microsoft.Online.SharePoint.PowerShell -DisableNameChecking -UseWindowsPowerShell -ErrorAction Stop }
        Connect-SPOService -Url $cfg.spoAdminUrl
        Save-Dataset 'spo.tenant' 'Get-SPOTenant' { Get-SPOTenant | Select-Object $spoTenantProps }
    } catch {
        $log.Add([ordered]@{ dataset = 'spo.*'; source = 'Connect-SPOService'; success = $false; error = $_.Exception.Message })
        Write-Host "  [fout] verbinden met SharePoint Online: $($_.Exception.Message)" -ForegroundColor Red
        Write-Host "  (SharePoint-beheer-URL: $($cfg.spoAdminUrl))"
    } finally {
        if (Get-Command Disconnect-SPOService -ErrorAction SilentlyContinue) { Disconnect-SPOService -ErrorAction SilentlyContinue }
    }
} elseif ($OnlySection -eq 'SharePoint') {
    Write-Host 'SharePoint Online'
    try {
        Import-Module PnP.PowerShell
        if ($cfg.certificatePath) {
            Connect-PnPOnline -Url $cfg.spoAdminUrl -ClientId $cfg.appId -Tenant $cfg.tenantDomain `
                -CertificatePath $cfg.certificatePath -CertificatePassword (ConvertTo-SecureString $CertificatePassword -AsPlainText -Force)
        } else {
            Connect-PnPOnline -Url $cfg.spoAdminUrl -ClientId $cfg.appId -Tenant $cfg.tenantDomain -Thumbprint $cfg.certificateThumbprint
        }
        Save-Dataset 'spo.tenant' 'Get-PnPTenant' { Get-PnPTenant | Select-Object $spoTenantProps }
    } catch {
        $log.Add([ordered]@{ dataset = 'spo.*'; source = 'Connect-PnPOnline'; success = $false; error = $_.Exception.Message })
        Write-Host "  [fout] verbinden met SharePoint Online: $($_.Exception.Message)" -ForegroundColor Red
        Write-Host "  (SharePoint-beheer-URL: $($cfg.spoAdminUrl))"
    } finally {
        if (Get-Command Disconnect-PnPOnline -ErrorAction SilentlyContinue) { Disconnect-PnPOnline -ErrorAction SilentlyContinue }
    }
}

if ($OnlySection) {
    # Kindproces: alleen het logboek van dit onderdeel teruggeven aan het hoofdproces
    [ordered]@{ datasets = $log } | ConvertTo-Json -Depth 5 |
        Set-Content (Join-Path $runDir "collection-log.$($OnlySection.ToLower()).json") -Encoding utf8
    try { Stop-Transcript | Out-Null } catch { }
    exit 0
}

# ================================================================== Fabric / Power BI (optioneel per klant)
if ($cfg.fabric -and $isInteractive) {
    $log.Add([ordered]@{ dataset = 'fabric.tenantSettings'; source = 'Fabric admin-API'; success = $false; skipped = $true
        error = 'Fabric wordt in de interactieve modus niet opgehaald (vereist een Fabric-beheerder); beoordeel 9.1.x handmatig' })
} elseif ($cfg.fabric) {
    Write-Host 'Fabric / Power BI'
    Save-Dataset 'fabric.tenantSettings' 'GET https://api.fabric.microsoft.com/v1/admin/tenantsettings' {
        $token = Get-CisAppToken -TenantId $cfg.tenantId -ClientId $cfg.appId -Certificate $cert -Scope 'https://api.fabric.microsoft.com/.default'
        (Invoke-RestMethod -Uri 'https://api.fabric.microsoft.com/v1/admin/tenantsettings' -Headers @{ Authorization = "Bearer $token" }).tenantSettings
    }
} else {
    $log.Add([ordered]@{ dataset = 'fabric.tenantSettings'; source = 'Fabric admin-API'; success = $false; skipped = $true
        error = 'Fabric niet ingeschakeld voor deze klant (fabric = false in de tenantconfiguratie)' })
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
    authMode         = $cfg.authMode
    account          = $(if ($isInteractive) { $cfg.account } else { $null })
    appId            = $(if ($isInteractive) { $null } else { $cfg.appId })
    collectorVersion = $CollectorVersion
}
$run | ConvertTo-Json | Set-Content (Join-Path $runDir 'run.json') -Encoding utf8
[ordered]@{ datasets = $log } | ConvertTo-Json -Depth 5 | Set-Content (Join-Path $runDir 'collection-log.json') -Encoding utf8

$failed = @($log | Where-Object { -not $_.success })
Write-Host ("Klaar: {0} datasets opgehaald, {1} mislukt. Runmap: {2}" -f ($log.Count - $failed.Count), $failed.Count, $runDir)
return $runDir
