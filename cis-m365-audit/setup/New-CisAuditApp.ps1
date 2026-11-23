#Requires -Version 7.2
<#
.SYNOPSIS
    Maakt in de tenant van de klant een app-registratie met uitsluitend leesrechten
    voor de CIS-audit, met certificaatauthenticatie.

.DESCRIPTION
    Alternatief voor de handmatige route uit docs/klant-handleiding-app-registratie.md: hetzelfde
    resultaat, maar geautomatiseerd. Uit te voeren door (of samen met) een Global Administrator /
    Privileged Role Administrator van de klant. Het script:
      1. maakt (optioneel) een zelfondertekend certificaat aan;
      2. maakt de app-registratie + service principal aan met alleen het publieke certificaat;
      3. kent de applicatierechten uit setup/permissions.json toe (admin consent);
      4. kent de Entra-rol 'Global Reader' toe (nodig voor Exchange Online en Teams PowerShell);
      5. schrijft een tenantconfiguratie naar config/tenants/<klant>.json.

    Alle rechten zijn alleen-lezen, op één na: SharePoint Sites.FullControl.All. Daar bestaat
    geen alleen-lezen-variant van die de SharePoint-tenantinstellingen kan lezen; de collector
    voert uitsluitend Get-cmdlets uit. Met -SkipSharePoint wordt dit recht niet toegekend en
    worden de betreffende 7.x-controls handmatig beoordeeld.

    Fabric (9.1.x) is optioneel per klant en vergt stappen in de Fabric admin portal, zie de handleiding.

    Na de audit: setup/Remove-CisAuditApp.ps1 trekt alles weer in.

.EXAMPLE
    ./New-CisAuditApp.ps1 -TenantId contoso.onmicrosoft.com -Customer "Contoso BV" -CreateSelfSignedCertificate
.EXAMPLE
    ./New-CisAuditApp.ps1 -TenantId contoso.onmicrosoft.com -Customer "Contoso BV" -CertificatePath ./cis-audit.cer
#>
[CmdletBinding(DefaultParameterSetName = 'NewCert')]
param(
    [Parameter(Mandatory)] [string] $TenantId,
    [Parameter(Mandatory)] [string] $Customer,
    [string] $AppName = 'CIS Audit (read-only)',
    [Parameter(ParameterSetName = 'NewCert')] [switch] $CreateSelfSignedCertificate,
    [Parameter(ParameterSetName = 'ExistingCert', Mandatory)] [string] $CertificatePath,
    [int] $CertificateValidityDays = 90,
    [ValidateSet('L1', 'L2')] [string[]] $Levels = @('L1', 'L2'),
    [ValidateSet('E3', 'E5')] [string] $LicenseProfile = 'E5',
    [switch] $SkipSharePoint,
    [switch] $Fabric,
    [string] $ConfigDirectory = (Join-Path $PSScriptRoot '..' 'config' 'tenants')
)

$ErrorActionPreference = 'Stop'
Import-Module Microsoft.Graph.Authentication, Microsoft.Graph.Applications, Microsoft.Graph.Identity.Governance -ErrorAction Stop

Import-Module (Join-Path $PSScriptRoot '..' 'collector' 'CisAudit.Common.psm1') -Force
$perms = Get-CisRequiredPermissions
$resources = @($perms.resources | Where-Object { -not ($SkipSharePoint -and $_.name -eq 'Office 365 SharePoint Online') })
$GlobalReaderRoleId = ($perms.directoryRoles | Where-Object name -eq 'Global Reader').templateId

# ---------------------------------------------------------------- certificaat
if ($PSCmdlet.ParameterSetName -eq 'NewCert') {
    if (-not $CreateSelfSignedCertificate) { throw 'Geef -CreateSelfSignedCertificate of -CertificatePath op.' }
    if (-not $IsWindows -and $PSVersionTable.PSEdition -eq 'Core') {
        throw 'Zelfondertekend certificaat aanmaken werkt alleen op Windows. Maak op macOS/Linux een certificaat met openssl en gebruik -CertificatePath.'
    }
    $cert = New-SelfSignedCertificate -Subject "CN=CIS-Audit-$($Customer -replace '\s','')" `
        -CertStoreLocation 'Cert:\CurrentUser\My' -KeyExportPolicy NonExportable -KeySpec Signature `
        -KeyLength 3072 -KeyAlgorithm RSA -HashAlgorithm SHA256 -NotAfter (Get-Date).AddDays($CertificateValidityDays)
    Write-Host "Certificaat aangemaakt in CurrentUser\My, thumbprint $($cert.Thumbprint) (geldig tot $($cert.NotAfter))"
} else {
    $cert = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new((Resolve-Path $CertificatePath).Path)
}

# ---------------------------------------------------------------- verbinden (gedelegeerd, als beheerder van de klant)
Connect-MgGraph -TenantId $TenantId -NoWelcome -Scopes @(
    'Application.ReadWrite.All', 'AppRoleAssignment.ReadWrite.All', 'RoleManagement.ReadWrite.Directory')
$ctx = Get-MgContext
Write-Host "Verbonden met tenant $($ctx.TenantId) als $($ctx.Account)"

function Get-AppRoleIds([string] $ResourceAppId, [string[]] $Names) {
    $sp = Get-MgServicePrincipal -Filter "appId eq '$ResourceAppId'"
    if (-not $sp) { throw "Service principal voor $ResourceAppId niet gevonden in deze tenant" }
    $ids = foreach ($n in $Names) {
        $role = $sp.AppRoles | Where-Object { $_.Value -eq $n -and $_.AllowedMemberTypes -contains 'Application' }
        if (-not $role) { throw "Applicatierecht '$n' niet gevonden op $($sp.DisplayName)" }
        $role.Id
    }
    [pscustomobject]@{ ServicePrincipal = $sp; RoleIds = @($ids) }
}

$grants = foreach ($r in $resources) { Get-AppRoleIds $r.appId @($r.applicationPermissions.value) }

# ---------------------------------------------------------------- app-registratie
$app = New-MgApplication -DisplayName $AppName -SignInAudience 'AzureADMyOrg' `
    -Notes "Toegang voor CIS Microsoft 365 audit ($Customer). Aangemaakt $(Get-Date -Format s). Verwijderen na afronding van de audit." `
    -KeyCredentials @(@{ Type = 'AsymmetricX509Cert'; Usage = 'Verify'; Key = $cert.RawData; DisplayName = $cert.Subject }) `
    -RequiredResourceAccess @($grants | ForEach-Object {
        @{ ResourceAppId = $_.ServicePrincipal.AppId; ResourceAccess = @($_.RoleIds | ForEach-Object { @{ Id = $_; Type = 'Role' } }) } })
$sp = New-MgServicePrincipal -AppId $app.AppId
Write-Host "App-registratie aangemaakt: $($app.DisplayName) (AppId $($app.AppId))"

# ---------------------------------------------------------------- admin consent
foreach ($res in $grants) {
    foreach ($roleId in $res.RoleIds) {
        New-MgServicePrincipalAppRoleAssignment -ServicePrincipalId $sp.Id -PrincipalId $sp.Id `
            -ResourceId $res.ServicePrincipal.Id -AppRoleId $roleId | Out-Null
    }
}
Write-Host "Toestemming verleend voor: $(@($resources.applicationPermissions.value) -join ', ')"

# ---------------------------------------------------------------- Global Reader
New-MgRoleManagementDirectoryRoleAssignment -PrincipalId $sp.Id -RoleDefinitionId $GlobalReaderRoleId -DirectoryScopeId '/' | Out-Null
Write-Host 'Rol Global Reader toegekend aan de app.'

# ---------------------------------------------------------------- tenantconfiguratie
$initialDomain = (Invoke-MgGraphRequest -Method GET -Uri '/v1.0/domains').value |
    Where-Object { $_.isInitial } | Select-Object -First 1 -ExpandProperty id
$config = [ordered]@{
    customer              = $Customer
    tenantId              = $ctx.TenantId
    tenantDomain          = $initialDomain
    appId                 = $app.AppId
    certificateThumbprint = $cert.Thumbprint
    certificatePath       = $null
    spoAdminUrl           = "https://$(($initialDomain -split '\.')[0])-admin.sharepoint.com"
    fabric                = [bool]$Fabric
    levels                = $Levels
    licenseProfile        = $LicenseProfile
    createdAt             = (Get-Date).ToUniversalTime().ToString('s') + 'Z'
    certificateExpires    = $cert.NotAfter.ToUniversalTime().ToString('s') + 'Z'
}
New-Item -ItemType Directory -Force -Path $ConfigDirectory | Out-Null
$file = Join-Path $ConfigDirectory (($Customer -replace '[^\w\-]', '-').ToLower() + '.json')
$config | ConvertTo-Json | Set-Content -Path $file -Encoding utf8
Write-Host "Tenantconfiguratie opgeslagen: $file"
Write-Host 'Let op: het kan enkele minuten duren voordat de rechten actief zijn. Controleer daarna met ./setup/Test-CisAuditAccess.ps1.'
if ($Fabric) { Write-Host 'Fabric: voer nog de stappen in de Fabric admin portal uit (zie docs/klant-handleiding-app-registratie.md, stap 7).' -ForegroundColor Yellow }
Disconnect-MgGraph | Out-Null
