#Requires -Version 7.2
<#
.SYNOPSIS
    Maakt in JULLIE EIGEN tenant de ene multi-tenant app-registratie waarmee de webapp alle klanten leest,
    en optioneel een tweede app voor het inloggen op de webapp met Microsoft (SSO).

.DESCRIPTION
    Eenmalig uit te voeren door een beheerder van jullie eigen tenant (Application Administrator of hoger).

    Audit-app (multi-tenant):
      - signInAudience AzureADMultipleOrgs, zodat klanten via de toestemmingslink admin consent kunnen geven;
      - de applicatierechten uit setup/permissions.json (Graph, Exchange Online, SharePoint);
      - het publieke certificaat dat deploy/install.sh op de VM heeft gemaakt (secrets/cis-audit.cer);
      - redirect-URI <BaseUrl>/consent/callback voor de terugkeer na toestemming.
      Er wordt GEEN admin consent in jullie eigen tenant gegeven: de app leest alleen klanttenants.

    SSO-app (optioneel, -CreateSsoApp): single-tenant, redirect-URI <BaseUrl>/login/entra/callback,
    alleen de rechten openid/profile/email, en een client secret (12 maanden) voor de webapp.

.EXAMPLE
    ./setup/New-CisAuditMultiTenantApp.ps1 -BaseUrl https://audit.voorbeeld.nl -CertificatePath ./deploy/secrets/cis-audit.cer
.EXAMPLE
    ./setup/New-CisAuditMultiTenantApp.ps1 -BaseUrl https://audit.voorbeeld.nl -CertificatePath ./cis-audit.cer -CreateSsoApp
.EXAMPLE
    # Lokaal testen (docs/webapp-lokaal-testen.md), vanuit de container:
    ./setup/New-CisAuditMultiTenantApp.ps1 -BaseUrl http://localhost:8001 -CertificatePath /certs/cis-audit.cer -UseDeviceCode
#>
[CmdletBinding()]
param(
    # https, of http://localhost voor lokaal testen (Microsoft staat http alleen toe voor localhost)
    [Parameter(Mandatory)] [ValidatePattern('^(https://|http://localhost(:\d+)?/?$)')] [string] $BaseUrl,
    [Parameter(Mandatory)] [string] $CertificatePath,
    [string] $AppName = 'CIS Audit',
    [switch] $SkipSharePoint,
    [switch] $CreateSsoApp,
    [string] $SsoAppName = 'CIS Audit webapp (inloggen)',
    # Inloggen met een code op https://microsoft.com/devicelogin (bijv. in een container zonder browser)
    [switch] $UseDeviceCode
)
$ErrorActionPreference = 'Stop'
Import-Module Microsoft.Graph.Authentication, Microsoft.Graph.Applications
Import-Module (Join-Path $PSScriptRoot '..' 'collector' 'CisAudit.Common.psm1') -Force
$BaseUrl = $BaseUrl.TrimEnd('/')
$perms = Get-CisRequiredPermissions
$cert = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new((Resolve-Path $CertificatePath).Path)

Connect-MgGraph -NoWelcome -Scopes 'Application.ReadWrite.All' -UseDeviceCode:$UseDeviceCode
$ctx = Get-MgContext
Write-Host "Verbonden met jullie tenant $($ctx.TenantId) als $($ctx.Account)"

$rra = foreach ($r in $perms.resources) {
    if ($SkipSharePoint -and $r.name -eq 'Office 365 SharePoint Online') { continue }
    $sp = Get-MgServicePrincipal -Filter "appId eq '$($r.appId)'"
    if (-not $sp) { throw "Service principal voor $($r.name) niet gevonden" }
    @{ ResourceAppId = $r.appId; ResourceAccess = @(foreach ($p in $r.applicationPermissions) {
        $role = $sp.AppRoles | Where-Object { $_.Value -eq $p.value -and $_.AllowedMemberTypes -contains 'Application' }
        if (-not $role) { throw "Recht $($p.value) niet gevonden op $($r.name)" }
        @{ Id = $role.Id; Type = 'Role' }
    }) }
}

$app = New-MgApplication -DisplayName $AppName -SignInAudience 'AzureADMultipleOrgs' `
    -Notes 'Leest de beveiligingsinstellingen van klanttenants voor de CIS Microsoft 365-audit. Klanten geven toestemming via de webapp.' `
    -Web @{ RedirectUris = @("$BaseUrl/consent/callback") } `
    -KeyCredentials @(@{ Type = 'AsymmetricX509Cert'; Usage = 'Verify'; Key = $cert.RawData; DisplayName = $cert.Subject }) `
    -RequiredResourceAccess @($rra)
New-MgServicePrincipal -AppId $app.AppId | Out-Null
Write-Host ''
Write-Host "Audit-app aangemaakt: $AppName" -ForegroundColor Green
Write-Host "  Zet in deploy/.env:  CIS_APP_ID=$($app.AppId)"
Write-Host "  Certificaat geldig tot $($cert.NotAfter); vervang het tijdig (nieuw certificaat uploaden, daarna oude verwijderen)."
Write-Host '  Tip: zet in de app bij Branding een herkenbare naam, logo en de URL van jullie bureau; klanten zien die bij de toestemming.'

if ($CreateSsoApp) {
    $graph = Get-MgServicePrincipal -Filter "appId eq '00000003-0000-0000-c000-000000000000'"
    $scopes = foreach ($n in 'openid', 'profile', 'email') { @{ Id = ($graph.Oauth2PermissionScopes | Where-Object Value -eq $n).Id; Type = 'Scope' } }
    $sso = New-MgApplication -DisplayName $SsoAppName -SignInAudience 'AzureADMyOrg' `
        -Web @{ RedirectUris = @("$BaseUrl/login/entra/callback") } -GroupMembershipClaims 'SecurityGroup' `
        -RequiredResourceAccess @(@{ ResourceAppId = '00000003-0000-0000-c000-000000000000'; ResourceAccess = @($scopes) })
    New-MgServicePrincipal -AppId $sso.AppId | Out-Null
    $secret = Add-MgApplicationPassword -ApplicationId $sso.Id -PasswordCredential @{ DisplayName = 'webapp'; EndDateTime = (Get-Date).AddMonths(12) }
    Write-Host ''
    Write-Host "SSO-app aangemaakt: $SsoAppName" -ForegroundColor Green
    Write-Host "  Zet in deploy/.env:  CIS_AUTH_MODES=local,entra   (of alleen entra)"
    Write-Host "                       CIS_SSO_TENANT_ID=$($ctx.TenantId)"
    Write-Host "                       CIS_SSO_CLIENT_ID=$($sso.AppId)"
    Write-Host '  Zet het client secret hieronder in deploy/secrets/sso_client_secret (wordt niet opnieuw getoond, verloopt na 12 maanden):'
    Write-Host "  $($secret.SecretText)" -ForegroundColor Yellow
    Write-Host '  Geef daarna in Entra admin consent voor openid/profile/email, of laat iedere gebruiker zelf toestemming geven bij de eerste aanmelding.'
}
Disconnect-MgGraph | Out-Null
