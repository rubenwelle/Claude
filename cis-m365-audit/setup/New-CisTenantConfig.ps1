#Requires -Version 7.2
<#
.SYNOPSIS
    Schrijft de tenantconfiguratie (config/tenants/<klant>.json) met de gegevens die de klant
    na het aanmaken van de app terugstuurt.

.EXAMPLE
    ./setup/New-CisTenantConfig.ps1 -Customer "Contoso BV" -TenantId 0000... -TenantDomain contoso.onmicrosoft.com `
        -AppId 1111... -CertificateThumbprint ABCDEF...
.EXAMPLE
    ./setup/New-CisTenantConfig.ps1 -Customer "Contoso BV" -TenantId 0000... -TenantDomain contoso.onmicrosoft.com `
        -AppId 1111... -CertificatePath ./out/contoso-bv.pfx -Fabric
.EXAMPLE
    # Zonder app-registratie: de auditor logt zelf in met een account van de klant (zie docs/interactief-inloggen.md)
    ./setup/New-CisTenantConfig.ps1 -Customer "Contoso BV" -TenantDomain contoso.onmicrosoft.com -Interactive -Account auditor@contoso.onmicrosoft.com
#>
[CmdletBinding(DefaultParameterSetName = 'Thumbprint')]
param(
    [Parameter(Mandatory)] [string] $Customer,
    [Parameter(ParameterSetName = 'Thumbprint', Mandatory)] [Parameter(ParameterSetName = 'Pfx', Mandatory)]
    [Parameter(ParameterSetName = 'Interactive')]
    [ValidatePattern('^[0-9a-fA-F-]{36}$')] [string] $TenantId,
    [Parameter(Mandatory)] [ValidatePattern('\.onmicrosoft\.com$')] [string] $TenantDomain,
    [Parameter(ParameterSetName = 'Thumbprint', Mandatory)] [Parameter(ParameterSetName = 'Pfx', Mandatory)]
    [ValidatePattern('^[0-9a-fA-F-]{36}$')] [string] $AppId,
    [Parameter(ParameterSetName = 'Interactive', Mandatory)] [switch] $Interactive,
    [Parameter(ParameterSetName = 'Interactive')] [string] $Account,
    [Parameter(ParameterSetName = 'Thumbprint', Mandatory)] [string] $CertificateThumbprint,
    [Parameter(ParameterSetName = 'Pfx', Mandatory)] [string] $CertificatePath,
    [string] $SpoAdminUrl,
    [switch] $Fabric,
    [ValidateSet('L1', 'L2')] [string[]] $Levels = @('L1', 'L2'),
    [ValidateSet('E3', 'E5')] [string] $LicenseProfile = 'E5',
    [string] $ConfigDirectory = (Join-Path $PSScriptRoot '..' 'config' 'tenants'),
    [switch] $Force
)
$ErrorActionPreference = 'Stop'
if (-not $SpoAdminUrl) { $SpoAdminUrl = "https://$(($TenantDomain -split '\.')[0])-admin.sharepoint.com" }

$config = [ordered]@{
    customer              = $Customer
    tenantId              = $(if ($TenantId) { $TenantId } else { $null })
    tenantDomain          = $TenantDomain
    authMode              = $(if ($Interactive) { 'interactive' } else { 'app' })
    account               = $(if ($Account) { $Account } else { $null })
    appId                 = $(if ($AppId) { $AppId } else { $null })
    certificateThumbprint = $(if ($CertificateThumbprint) { $CertificateThumbprint.ToUpper() -replace '\s', '' } else { $null })
    certificatePath       = $(if ($CertificatePath) { $CertificatePath } else { $null })
    spoAdminUrl           = $SpoAdminUrl
    fabric                = [bool]$Fabric
    levels                = $Levels
    licenseProfile        = $LicenseProfile
    createdAt             = (Get-Date).ToUniversalTime().ToString('s') + 'Z'
}
New-Item -ItemType Directory -Force -Path $ConfigDirectory | Out-Null
$file = Join-Path $ConfigDirectory (($Customer -replace '[^\w\-]', '-').ToLower() + '.json')
if ((Test-Path $file) -and -not $Force) { throw "$file bestaat al; gebruik -Force om te overschrijven." }
$config | ConvertTo-Json | Set-Content -Path $file -Encoding utf8
Write-Host "Tenantconfiguratie opgeslagen: $file" -ForegroundColor Green
if ($Interactive) {
    Write-Host "Volgende stap: ./Start-CisAudit.ps1 -ConfigPath `"$file`" (eenmalig toestemming nodig: ./setup/Get-CisGraphConsentLink.ps1 -TenantDomain $TenantDomain)"
} else {
    Write-Host "Volgende stap: ./setup/Test-CisAuditAccess.ps1 -ConfigPath `"$file`""
}
