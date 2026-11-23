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
#>
[CmdletBinding(DefaultParameterSetName = 'Thumbprint')]
param(
    [Parameter(Mandatory)] [string] $Customer,
    [Parameter(Mandatory)] [ValidatePattern('^[0-9a-fA-F-]{36}$')] [string] $TenantId,
    [Parameter(Mandatory)] [ValidatePattern('\.onmicrosoft\.com$')] [string] $TenantDomain,
    [Parameter(Mandatory)] [ValidatePattern('^[0-9a-fA-F-]{36}$')] [string] $AppId,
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
    tenantId              = $TenantId
    tenantDomain          = $TenantDomain
    appId                 = $AppId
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
Write-Host "Volgende stap: ./setup/Test-CisAuditAccess.ps1 -ConfigPath `"$file`""
