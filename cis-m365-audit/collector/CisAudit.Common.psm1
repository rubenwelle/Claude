#Requires -Version 7.2
<#
    Gedeelde functies voor de collector en de pre-flight check:
    tenantconfiguratie, certificaat, tokens (client assertion met certificaat) en de rechtenlijst.
#>

function Get-CisAuditConfig {
    <#
        authMode "app" (standaard): app-registratie met certificaat (app-only).
        authMode "interactive": de auditor logt zelf in met gebruikersnaam, wachtwoord en MFA
        via Microsofts eigen PowerShell-apps; appId en certificaat zijn dan niet nodig.
    #>
    param([Parameter(Mandatory)] [string] $Path, [switch] $Interactive)
    $cfg = Get-Content $Path -Raw | ConvertFrom-Json
    if ($Interactive) { $cfg | Add-Member -NotePropertyName authMode -NotePropertyValue 'interactive' -Force }
    return (Complete-CisAuditConfig -Config $cfg -Source $Path)
}

function New-CisInteractiveConfig {
    <# Tenantconfiguratie voor een interactieve run zonder configbestand. #>
    param([Parameter(Mandatory)] [string] $TenantDomain, [string] $Customer, [string] $Account,
          [string] $SpoAdminUrl, [string[]] $Levels = @('L1', 'L2'), [string] $LicenseProfile = 'E5')
    $cfg = [pscustomobject]@{
        customer = $(if ($Customer) { $Customer } else { $TenantDomain }); tenantId = $null; tenantDomain = $TenantDomain
        authMode = 'interactive'; account = $Account; spoAdminUrl = $SpoAdminUrl; fabric = $false
        levels = $Levels; licenseProfile = $LicenseProfile
    }
    return (Complete-CisAuditConfig -Config $cfg -Source 'opdrachtregel')
}

function Complete-CisAuditConfig {
    param([Parameter(Mandatory)] $Config, [string] $Source)
    $cfg = $Config
    if (-not $cfg.PSObject.Properties['authMode'] -or -not $cfg.authMode) { $cfg | Add-Member -NotePropertyName authMode -NotePropertyValue 'app' -Force }
    if ($cfg.authMode -notin 'app', 'interactive') { throw "Onbekende authMode '$($cfg.authMode)' ($Source); kies 'app' of 'interactive'" }
    if (-not $cfg.PSObject.Properties['account']) { $cfg | Add-Member -NotePropertyName account -NotePropertyValue $null }
    $required = if ($cfg.authMode -eq 'app') { 'customer', 'tenantId', 'tenantDomain', 'appId' } else { 'customer', 'tenantDomain' }
    foreach ($k in $required) {
        if (-not $cfg.$k) { throw "Tenantconfiguratie mist '$k' ($Source)" }
    }
    if ($cfg.authMode -eq 'app' -and -not $cfg.certificateThumbprint -and -not $cfg.certificatePath) {
        throw "Tenantconfiguratie mist 'certificateThumbprint' of 'certificatePath' ($Source)"
    }
    if (-not $cfg.PSObject.Properties['spoAdminUrl'] -or -not $cfg.spoAdminUrl) {
        $prefix = ($cfg.tenantDomain -split '\.')[0]
        $cfg | Add-Member -NotePropertyName spoAdminUrl -NotePropertyValue "https://$prefix-admin.sharepoint.com" -Force
    }
    if (-not $cfg.PSObject.Properties['fabric']) { $cfg | Add-Member -NotePropertyName fabric -NotePropertyValue $false }
    return $cfg
}

function Get-CisAuditCertificate {
    <# Haalt het certificaat (met privésleutel) op uit de certificaatopslag (thumbprint) of uit een PFX-bestand. #>
    param([Parameter(Mandatory)] $Config, [string] $Password)
    if ($Config.certificatePath) {
        $pw = if ($Password) { $Password } else { if ($env:CIS_CERT_PASSWORD) { $env:CIS_CERT_PASSWORD } else { Read-Host -AsSecureString 'Wachtwoord van het PFX-bestand' | ConvertFrom-SecureString -AsPlainText } }
        return [System.Security.Cryptography.X509Certificates.X509Certificate2]::new(
            (Resolve-Path $Config.certificatePath).Path, $pw,
            [System.Security.Cryptography.X509Certificates.X509KeyStorageFlags]::EphemeralKeySet)
    }
    foreach ($store in 'Cert:\CurrentUser\My', 'Cert:\LocalMachine\My') {
        $c = Get-Item -Path (Join-Path $store $Config.certificateThumbprint) -ErrorAction SilentlyContinue
        if ($c) {
            if (-not $c.HasPrivateKey) { throw "Certificaat $($Config.certificateThumbprint) heeft geen privésleutel" }
            return $c
        }
    }
    throw "Certificaat met thumbprint $($Config.certificateThumbprint) niet gevonden in CurrentUser\My of LocalMachine\My"
}

function ConvertTo-Base64Url([byte[]] $Bytes) {
    [Convert]::ToBase64String($Bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

function Get-CisAppToken {
    <# OAuth2 client credentials met een ondertekende client assertion (certificaat). Geen client secret nodig. #>
    param(
        [Parameter(Mandatory)] [string] $TenantId,
        [Parameter(Mandatory)] [string] $ClientId,
        [Parameter(Mandatory)] [System.Security.Cryptography.X509Certificates.X509Certificate2] $Certificate,
        [Parameter(Mandatory)] [string] $Scope
    )
    $tokenUrl = "https://login.microsoftonline.com/$TenantId/oauth2/v2.0/token"
    $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $header = @{ alg = 'RS256'; typ = 'JWT'; x5t = (ConvertTo-Base64Url $Certificate.GetCertHash()) } | ConvertTo-Json -Compress
    $claims = @{ aud = $tokenUrl; iss = $ClientId; sub = $ClientId; jti = [guid]::NewGuid().ToString(); nbf = $now; exp = $now + 600 } | ConvertTo-Json -Compress
    $unsigned = (ConvertTo-Base64Url ([Text.Encoding]::UTF8.GetBytes($header))) + '.' + (ConvertTo-Base64Url ([Text.Encoding]::UTF8.GetBytes($claims)))
    $rsa = [System.Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($Certificate)
    $sig = $rsa.SignData([Text.Encoding]::UTF8.GetBytes($unsigned), [Security.Cryptography.HashAlgorithmName]::SHA256,
        [Security.Cryptography.RSASignaturePadding]::Pkcs1)
    $body = @{
        client_id             = $ClientId
        scope                 = $Scope
        grant_type            = 'client_credentials'
        client_assertion_type = 'urn:ietf:params:oauth:client-assertion-type:jwt-bearer'
        client_assertion      = "$unsigned.$(ConvertTo-Base64Url $sig)"
    }
    (Invoke-RestMethod -Method POST -Uri $tokenUrl -Body $body -ContentType 'application/x-www-form-urlencoded').access_token
}

function Get-CisTokenClaims([string] $Token) {
    $p = $Token.Split('.')[1].Replace('-', '+').Replace('_', '/')
    switch ($p.Length % 4) { 2 { $p += '==' } 3 { $p += '=' } }
    [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($p)) | ConvertFrom-Json
}

function Get-CisRequiredPermissions {
    Get-Content (Join-Path $PSScriptRoot '..' 'setup' 'permissions.json') -Raw | ConvertFrom-Json
}

function Get-CisGraphDelegatedScopes {
    <# Gedelegeerde Graph-scopes voor de interactieve modus: dezelfde namen als de applicatierechten. #>
    $graph = (Get-CisRequiredPermissions).resources | Where-Object { $_.appId -eq '00000003-0000-0000-c000-000000000000' }
    @($graph.applicationPermissions | ForEach-Object { $_.value })
}

Export-ModuleMember -Function Get-CisAuditConfig, New-CisInteractiveConfig, Complete-CisAuditConfig, Get-CisGraphDelegatedScopes, Get-CisAuditCertificate, Get-CisAppToken, Get-CisTokenClaims, Get-CisRequiredPermissions
