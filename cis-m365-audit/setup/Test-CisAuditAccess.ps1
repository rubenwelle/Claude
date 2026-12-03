#Requires -Version 7.2
<#
.SYNOPSIS
    Pre-flight check: controleert vóór een run of de app-registratie van de klant alle
    benodigde rechten, toestemming (admin consent), rollen en een geldig certificaat heeft.

.DESCRIPTION
    Te draaien door de auditor, nadat de klant de app heeft aangemaakt (zie
    docs/klant-handleiding-app-registratie.md) en de tenantconfiguratie is ingevuld.
    Het script wijzigt niets in de tenant. Per onderdeel:

      - certificaat: aanwezig, met privésleutel, niet (bijna) verlopen
      - Microsoft Graph: token ophalen, iedere applicatierechten uit setup/permissions.json
        aanwezig in het token (= toegekend én admin consent gegeven)
      - Entra-rol Global Reader toegekend aan de service principal
      - Exchange Online / Security & Compliance / Teams / SharePoint: token-rechten en een
        echte leesopdracht per dienst (als de PowerShell-module aanwezig is)
      - Fabric (alleen als "fabric": true in de tenantconfiguratie): admin-API bereikbaar

    Uitkomst per regel: OK, ONTBREEKT, WAARSCHUWING of OVERGESLAGEN, met de controls die
    erdoor geraakt worden. Exitcode 1 als er iets ontbreekt.

.EXAMPLE
    ./setup/Test-CisAuditAccess.ps1 -ConfigPath ./config/tenants/contoso-bv.json
.EXAMPLE
    ./setup/Test-CisAuditAccess.ps1 -ConfigPath ./config/tenants/contoso-bv.json -GraphOnly -OutFile ./preflight.json
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $ConfigPath,
    [string] $CertificatePassword,
    [int] $MinCertificateDays = 14,
    [switch] $GraphOnly,
    [string] $OutFile
)

$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot '..' 'collector' 'CisAudit.Common.psm1') -Force

$results = [System.Collections.Generic.List[object]]::new()
function Add-Result([string] $Area, [string] $Item, [string] $Status, [string] $Detail, [string] $Controls = '') {
    $results.Add([pscustomobject]@{ Onderdeel = $Area; Controle = $Item; Status = $Status; Toelichting = $Detail; Controls = $Controls })
}
function Get-ErrorText($err) {
    $msg = $err.Exception.Message
    if ($err.ErrorDetails -and $err.ErrorDetails.Message) {
        try { $d = $err.ErrorDetails.Message | ConvertFrom-Json; $msg = $d.error_description ?? $d.error.message ?? $msg } catch { }
    }
    ($msg -split "`n")[0]
}
function Test-Module([string] $Name) { [bool](Get-Module -ListAvailable -Name $Name) }

# Welke controls raakt een dienst als hij niet werkt
$ServiceControls = [ordered]@{
    'Microsoft Graph'           = '1.1.x, 1.2.x, 1.3.x, 2.1.9-10, 4.x, 5.x, 7.2.1/7.2.3/7.2.5/7.2.6'
    'Exchange Online'           = '1.2.2, 1.3.3, 1.3.6, 2.1.x, 3.1.1, 6.x'
    'Security & Compliance'     = '3.2.1-3.2.3, 3.3.1'
    'Microsoft Teams'           = '8.x'
    'SharePoint Online'         = '7.2.2, 7.2.4, 7.2.7-7.2.11, 7.3.1, 7.3.3, 7.3.4'
    'Fabric / Power BI'         = '9.1.1-9.1.12'
}

$perms = Get-CisRequiredPermissions
$cfg = Get-CisAuditConfig -Path $ConfigPath
if ($cfg.authMode -eq 'interactive') {
    Write-Host "$($cfg.customer) gebruikt de interactieve modus (inloggen met een account van de klant); deze pre-flight geldt alleen voor de app-registratie." -ForegroundColor Yellow
    Write-Host 'Ontbrekende rechten staan na een run in collection-log.json (dataset auth.interactive).'
    exit 0
}
Write-Host "Pre-flight check voor $($cfg.customer) ($($cfg.tenantDomain)), app $($cfg.appId)" -ForegroundColor Cyan

# ================================================================== certificaat
$cert = $null
try {
    if (-not $CertificatePassword -and $env:CIS_CERT_PASSWORD) { $CertificatePassword = $env:CIS_CERT_PASSWORD }
    if ($cfg.certificatePath -and -not $CertificatePassword) {
        $CertificatePassword = Read-Host -AsSecureString 'Wachtwoord van het PFX-bestand' | ConvertFrom-SecureString -AsPlainText
    }
    $cert = Get-CisAuditCertificate -Config $cfg -Password $CertificatePassword
    $days = [int]($cert.NotAfter - (Get-Date)).TotalDays
    if ($days -lt 0) { Add-Result 'Certificaat' $cert.Thumbprint 'ONTBREEKT' "Verlopen op $($cert.NotAfter)" 'alle' }
    elseif ($days -lt $MinCertificateDays) { Add-Result 'Certificaat' $cert.Thumbprint 'WAARSCHUWING' "Verloopt over $days dagen ($($cert.NotAfter))" }
    else { Add-Result 'Certificaat' $cert.Thumbprint 'OK' "Geldig tot $($cert.NotAfter) ($days dagen), privésleutel aanwezig" }
} catch {
    Add-Result 'Certificaat' 'certificaat laden' 'ONTBREEKT' (Get-ErrorText $_) 'alle'
}

function Get-Token([string] $Scope) {
    Get-CisAppToken -TenantId $cfg.tenantId -ClientId $cfg.appId -Certificate $cert -Scope $Scope
}

function Test-TokenRoles([string] $Area, [string] $Scope, [object[]] $Required) {
    <# Haalt een token op en controleert de claim 'roles' tegen de vereiste applicatierechten. #>
    try { $token = Get-Token $Scope } catch {
        $txt = Get-ErrorText $_
        $hint = switch -Regex ($txt) {
            'AADSTS700016' { 'App-ID niet gevonden in deze tenant: controleer tenantId en appId.' }
            'AADSTS700027|AADSTS700024' { 'Certificaat hoort niet bij de app: laat de klant het juiste .cer-bestand uploaden.' }
            'AADSTS7000215|AADSTS7000222' { 'Ongeldige of verlopen client-referentie.' }
            'AADSTS90002|AADSTS900023' { 'Tenant niet gevonden: controleer tenantId.' }
            default { '' }
        }
        Add-Result $Area 'token ophalen' 'ONTBREEKT' ("$txt $hint".Trim()) $ServiceControls[$Area]
        return $null
    }
    $claims = Get-CisTokenClaims $token
    $roles = @($claims.roles)
    foreach ($p in $Required) {
        if ($roles -contains $p.value) {
            Add-Result $Area $p.value 'OK' ($(if ($p.readOnly) { 'toegekend, admin consent gegeven' } else { 'toegekend, admin consent gegeven (geen alleen-lezen-variant beschikbaar)' }))
        } else {
            Add-Result $Area $p.value 'ONTBREEKT' 'Recht niet in het token: niet toegevoegd of geen admin consent gegeven' $p.for
        }
    }
    $extra = $roles | Where-Object { $_ -notin $Required.value }
    if ($extra) { Add-Result $Area 'extra rechten' 'WAARSCHUWING' "Niet nodig voor de audit, laat de klant ze verwijderen: $($extra -join ', ')" }
    return [pscustomobject]@{ Token = $token; Claims = $claims }
}

if ($cert) {
    $res = @{}; foreach ($r in $perms.resources) { $res[$r.name] = $r }

    # ============================================================== Microsoft Graph
    $graph = Test-TokenRoles 'Microsoft Graph' 'https://graph.microsoft.com/.default' $res['Microsoft Graph'].applicationPermissions
    if ($graph) {
        $h = @{ Authorization = "Bearer $($graph.Token)" }
        $spId = $graph.Claims.oid
        foreach ($role in $perms.directoryRoles) {
            try {
                $uri = "https://graph.microsoft.com/v1.0/roleManagement/directory/roleAssignments?`$filter=principalId eq '$spId' and roleDefinitionId eq '$($role.templateId)'"
                $a = (Invoke-RestMethod -Uri $uri -Headers $h).value
                if ($a) { Add-Result 'Entra-rol' $role.name 'OK' 'Toegekend aan de service principal (actief)' }
                else {
                    $uri = "https://graph.microsoft.com/v1.0/roleManagement/directory/roleEligibilitySchedules?`$filter=principalId eq '$spId' and roleDefinitionId eq '$($role.templateId)'"
                    $e = try { (Invoke-RestMethod -Uri $uri -Headers $h).value } catch { $null }
                    $why = if ($e) { 'Alleen eligible (PIM) toegekend; een service principal moet een actieve toewijzing hebben' } else { 'Niet toegekend aan de service principal' }
                    Add-Result 'Entra-rol' $role.name 'ONTBREEKT' $why $role.for
                }
            } catch { Add-Result 'Entra-rol' $role.name 'ONTBREEKT' "Kon roltoewijzing niet lezen: $(Get-ErrorText $_)" $role.for }
        }
        # Proef: één leesopdracht per groep rechten die in de praktijk vaak misgaat (licentie of beta-endpoint)
        $probes = [ordered]@{
            'Conditional Access lezen'      = @('/v1.0/identity/conditionalAccess/policies?$top=1', '5.2.2.x')
            'MFA-registratierapport lezen'  = @('/v1.0/reports/authenticationMethods/userRegistrationDetails?$top=1', '5.2.3.4, 5.2.3.10 (vereist Entra ID P1/P2)')
            'PIM-toewijzingen lezen'        = @('/v1.0/roleManagement/directory/roleEligibilitySchedules?$top=1', '5.3.1 (vereist Entra ID P2)')
            'Toegangsbeoordelingen lezen'   = @('/v1.0/identityGovernance/accessReviews/definitions?$top=1', '5.3.2, 5.3.3 (vereist Entra ID P2 / Governance)')
            'Intune-instellingen lezen'     = @('/v1.0/deviceManagement/settings', '4.1 (vereist Intune-licentie)')
            'SharePoint via Graph lezen'    = @('/v1.0/admin/sharepoint/settings', '7.2.1, 7.2.3, 7.2.5, 7.2.6')
        }
        foreach ($k in $probes.Keys) {
            try { Invoke-RestMethod -Uri ("https://graph.microsoft.com" + $probes[$k][0]) -Headers $h | Out-Null; Add-Result 'Graph-proef' $k 'OK' 'Leesopdracht gelukt' }
            catch { Add-Result 'Graph-proef' $k 'WAARSCHUWING' (Get-ErrorText $_) $probes[$k][1] }
        }
    }

    if (-not $GraphOnly) {
        # ========================================================== Exchange Online + Security & Compliance
        $exoReq = $res['Office 365 Exchange Online'].applicationPermissions
        $exoTok = Test-TokenRoles 'Exchange Online' 'https://outlook.office365.com/.default' $exoReq
        if ($exoTok) {
            if (Test-Module ExchangeOnlineManagement) {
                Import-Module ExchangeOnlineManagement
                try {
                    Connect-ExchangeOnline -AppId $cfg.appId -Organization $cfg.tenantDomain -Certificate $cert -ShowBanner:$false
                    Get-OrganizationConfig | Out-Null
                    Add-Result 'Exchange Online' 'Get-OrganizationConfig' 'OK' 'Verbonden en gelezen'
                } catch { Add-Result 'Exchange Online' 'verbinden en lezen' 'ONTBREEKT' "$(Get-ErrorText $_) (rol Global Reader toegekend?)" $ServiceControls['Exchange Online'] }
                try {
                    Connect-IPPSSession -AppId $cfg.appId -Organization $cfg.tenantDomain -Certificate $cert -ShowBanner:$false
                    Get-DlpCompliancePolicy | Out-Null
                    Add-Result 'Security & Compliance' 'Get-DlpCompliancePolicy' 'OK' 'Verbonden en gelezen'
                } catch { Add-Result 'Security & Compliance' 'verbinden en lezen' 'ONTBREEKT' (Get-ErrorText $_) $ServiceControls['Security & Compliance'] }
                Disconnect-ExchangeOnline -Confirm:$false -ErrorAction SilentlyContinue
            } else { Add-Result 'Exchange Online' 'module ExchangeOnlineManagement' 'OVERGESLAGEN' 'Module niet geïnstalleerd op deze computer; alleen het token is gecontroleerd' }
        }

        # ========================================================== Microsoft Teams
        if (Test-Module MicrosoftTeams) {
            Import-Module MicrosoftTeams
            try {
                Connect-MicrosoftTeams -TenantId $cfg.tenantId -ApplicationId $cfg.appId -Certificate $cert | Out-Null
                Get-CsTenantFederationConfiguration | Out-Null
                Add-Result 'Microsoft Teams' 'Get-CsTenantFederationConfiguration' 'OK' 'Verbonden en gelezen'
                Disconnect-MicrosoftTeams -ErrorAction SilentlyContinue | Out-Null
            } catch { Add-Result 'Microsoft Teams' 'verbinden en lezen' 'ONTBREEKT' "$(Get-ErrorText $_) (rol Global Reader toegekend?)" $ServiceControls['Microsoft Teams'] }
        } else { Add-Result 'Microsoft Teams' 'module MicrosoftTeams' 'OVERGESLAGEN' 'Module niet geïnstalleerd op deze computer' $ServiceControls['Microsoft Teams'] }

        # ========================================================== SharePoint Online
        $spoRoot = $cfg.spoAdminUrl -replace '-admin\.sharepoint\.com', '.sharepoint.com'
        $spoTok = Test-TokenRoles 'SharePoint Online' "$spoRoot/.default" $res['Office 365 SharePoint Online'].applicationPermissions
        if ($spoTok) {
            if (Test-Module PnP.PowerShell) {
                Import-Module PnP.PowerShell
                try {
                    if ($cfg.certificatePath) {
                        Connect-PnPOnline -Url $cfg.spoAdminUrl -ClientId $cfg.appId -Tenant $cfg.tenantDomain `
                            -CertificatePath (Resolve-Path $cfg.certificatePath).Path `
                            -CertificatePassword (ConvertTo-SecureString $CertificatePassword -AsPlainText -Force)
                    } else {
                        Connect-PnPOnline -Url $cfg.spoAdminUrl -ClientId $cfg.appId -Tenant $cfg.tenantDomain -Thumbprint $cfg.certificateThumbprint
                    }
                    Get-PnPTenant | Out-Null
                    Add-Result 'SharePoint Online' 'Get-PnPTenant' 'OK' "Verbonden met $($cfg.spoAdminUrl) en gelezen"
                    Disconnect-PnPOnline -ErrorAction SilentlyContinue
                } catch { Add-Result 'SharePoint Online' 'verbinden en lezen' 'ONTBREEKT' "$(Get-ErrorText $_) (klopt spoAdminUrl?)" $ServiceControls['SharePoint Online'] }
            } else { Add-Result 'SharePoint Online' 'module PnP.PowerShell' 'OVERGESLAGEN' 'Module niet geïnstalleerd op deze computer; alleen het token is gecontroleerd' }
        }

        # ========================================================== Fabric (optioneel)
        if ($cfg.fabric) {
            try {
                $ft = Get-Token 'https://api.fabric.microsoft.com/.default'
                $fr = @((Get-CisTokenClaims $ft).roles) | Where-Object { $_ }
                if ($fr) { Add-Result 'Fabric / Power BI' 'API-rechten op de app' 'ONTBREEKT' "De app heeft Power BI-rechten met admin consent ($($fr -join ', ')); de alleen-lezen-admin-API's weigeren dan. Laat de klant ze verwijderen." $ServiceControls['Fabric / Power BI'] }
                Invoke-RestMethod -Uri 'https://api.fabric.microsoft.com/v1/admin/tenantsettings' -Headers @{ Authorization = "Bearer $ft" } | Out-Null
                Add-Result 'Fabric / Power BI' 'admin-API tenantsettings' 'OK' 'Gelezen'
            } catch {
                Add-Result 'Fabric / Power BI' 'admin-API tenantsettings' 'ONTBREEKT' "$(Get-ErrorText $_) (service principal in de beveiligingsgroep en tenantinstelling 'Service principals can access read-only admin APIs' aan?)" $ServiceControls['Fabric / Power BI']
            }
        } else {
            Add-Result 'Fabric / Power BI' 'niet ingeschakeld' 'OVERGESLAGEN' 'fabric = false in de tenantconfiguratie; 9.1.x wordt handmatig beoordeeld' $ServiceControls['Fabric / Power BI']
        }
    }
}

# ================================================================== uitkomst
$color = @{ OK = 'Green'; ONTBREEKT = 'Red'; WAARSCHUWING = 'Yellow'; OVERGESLAGEN = 'DarkGray' }
foreach ($r in $results) {
    $line = '{0,-13} {1,-22} {2}' -f $r.Status, $r.Onderdeel, $r.Controle
    if ($r.Status -ne 'OK') { $line += " - $($r.Toelichting)"; if ($r.Controls) { $line += " [raakt: $($r.Controls)]" } }
    Write-Host $line -ForegroundColor $color[$r.Status]
}
$missing = @($results | Where-Object Status -eq 'ONTBREEKT')
$warn = @($results | Where-Object Status -eq 'WAARSCHUWING')
Write-Host ''
if ($missing) {
    Write-Host "$($missing.Count) onderdeel/onderdelen ontbreken. Stuur de klant de ontbrekende punten (zie docs/klant-handleiding-app-registratie.md). Controls die erdoor geraakt worden krijgen in de run de status ERROR." -ForegroundColor Red
} elseif ($warn) {
    Write-Host "Alles aanwezig, met $($warn.Count) waarschuwing(en). De run kan starten." -ForegroundColor Yellow
} else {
    Write-Host 'Alles aanwezig. De run kan starten.' -ForegroundColor Green
}
if ($OutFile) {
    [ordered]@{
        customer = $cfg.customer; tenantId = $cfg.tenantId; appId = $cfg.appId
        checkedAt = (Get-Date).ToUniversalTime().ToString('s') + 'Z'; results = $results
    } | ConvertTo-Json -Depth 5 | Set-Content -Path $OutFile -Encoding utf8
    Write-Host "Resultaat opgeslagen: $OutFile"
}
exit ([int][bool]$missing)
