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
    <# Gedelegeerde Graph-scopes voor de interactieve modus: exact de lijst interactive.graphScopes in setup/permissions.json. #>
    @((Get-CisRequiredPermissions).interactive.graphScopes)
}

function Test-CisRequiredModules {
    <#
    Controleert vóór de eerste verbinding (Graph, Exchange, Teams, SharePoint) of alle PowerShell-modules voor
    deze run geïnstalleerd zijn. Ontbreekt er iets, dan toont de functie de Install-Module-opdrachten en vraagt of ze
    nu geïnstalleerd mogen worden. Na het installeren wordt elke module opnieuw gezocht en in een apart pwsh-proces
    geladen. Lukt dat niet, of kiest de auditor 'N', dan geeft de functie $false terug en stopt de aanroeper.
    Interactief gebruikt SharePoint Microsoft.Online.SharePoint.PowerShell, met app-registratie PnP.PowerShell.
    #>
    param(
        [switch] $Interactive,
        [switch] $SkipExchange,
        [switch] $SkipCompliance,
        [switch] $SkipTeams,
        [switch] $SkipSharePoint
    )
    $need = [System.Collections.Generic.List[object]]::new()
    $need.Add(@{ Name = 'Microsoft.Graph.Authentication'; For = 'Microsoft Graph (Entra ID, Intune, Fabric)' })
    if (-not ($SkipExchange -and $SkipCompliance)) {
        $need.Add(@{ Name = 'ExchangeOnlineManagement'; For = 'Exchange Online en Security & Compliance' })
    }
    if (-not $SkipTeams) {
        # Vanaf 7.9 kent Connect-MicrosoftTeams -DisableWAM; oudere versies loggen interactief vaak niet in
        $need.Add(@{ Name = 'MicrosoftTeams'; For = 'Microsoft Teams'; Advised = $(if ($Interactive) { [version]'7.9' }) })
    }
    if (-not $SkipSharePoint) {
        if ($Interactive) {
            if ($IsWindows) {
                $need.Add(@{ Name = 'Microsoft.Online.SharePoint.PowerShell'; For = 'SharePoint Online (interactief)'; WinPs = $true })
            }
        } else {
            $need.Add(@{ Name = 'PnP.PowerShell'; For = 'SharePoint Online (app-registratie)' })
        }
    }

    # Modules die in Windows PowerShell 5.1 met -Scope CurrentUser zijn geïnstalleerd, staan in een map die
    # PowerShell 7 niet standaard doorzoekt; de SharePoint-module laadt de collector zo nodig via -UseWindowsPowerShell.
    $winPsUserDir = if ($IsWindows) { Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'WindowsPowerShell' 'Modules' }
    function Find-CisModule($m) {
        $found = Get-Module -ListAvailable -Name $m.Name | Sort-Object Version -Descending | Select-Object -First 1
        if ($found) { return $found.Version }
        if ($m.WinPs -and $winPsUserDir -and (Test-Path (Join-Path $winPsUserDir $m.Name))) {
            $v = Get-ChildItem (Join-Path $winPsUserDir $m.Name) -Directory -ErrorAction SilentlyContinue |
                ForEach-Object { $_.Name -as [version] } | Where-Object { $_ } | Sort-Object -Descending | Select-Object -First 1
            return ($v ?? [version]'0.0')
        }
    }
    function Get-CisInstallCommand($m, [switch] $Upgrade) {
        $c = "Install-Module $($m.Name) -Scope CurrentUser -Repository PSGallery"
        if ($Upgrade) { $c += ' -Force -AllowClobber' }
        $c
    }

    Write-Host 'Controle PowerShell-modules (voordat er verbinding wordt gemaakt)'
    $todo = @()
    foreach ($m in $need) {
        $v = Find-CisModule $m
        if (-not $v) {
            Write-Host ("  [ontbreekt] {0}  (nodig voor {1})" -f $m.Name, $m.For) -ForegroundColor Red
            $todo += @{ M = $m; Upgrade = $false }
        } elseif ($m.Advised -and $v -lt $m.Advised) {
            Write-Host ("  [verouderd] {0} {1}: versie {2} of nieuwer nodig om in te loggen via het browservenster  ({3})" -f $m.Name, $v, $m.Advised, $m.For) -ForegroundColor Yellow
            $todo += @{ M = $m; Upgrade = $true }
        } else {
            Write-Host ("  [ok]        {0} {1}" -f $m.Name, $v) -ForegroundColor Green
        }
    }
    if (-not $todo) { return $true }

    Write-Host ''
    Write-Host 'Deze opdrachten zijn nodig:' -ForegroundColor Yellow
    foreach ($t in $todo) { Write-Host "  $(Get-CisInstallCommand $t.M -Upgrade:$t.Upgrade)" }
    # Zonder console (bijv. de webapp start pwsh met -NonInteractive) kan er niets gevraagd worden: dan niet installeren
    try { $answer = Read-Host 'Nu installeren (alleen voor jouw gebruikersaccount, uit de PowerShell Gallery)? [J/N]' }
    catch { $answer = 'N' }
    if ($answer -notmatch '^\s*[jJyY]') {
        Write-Host 'Niet geïnstalleerd. Voer de opdrachten hierboven zelf uit en start het script opnieuw.' -ForegroundColor Yellow
        return $false
    }

    $failed = @()
    foreach ($t in $todo) {
        $m = $t.M
        Write-Host "  Installeren: $($m.Name) ..."
        try {
            $ia = @{ Name = $m.Name; Scope = 'CurrentUser'; Repository = 'PSGallery'; Force = $true; ErrorAction = 'Stop' }
            if ($t.Upgrade) { $ia.AllowClobber = $true }
            Install-Module @ia
        } catch {
            Write-Host "    [fout] $($_.Exception.Message)" -ForegroundColor Red
        }
        # Verifiëren: is de module (in de juiste versie) te vinden en te laden? Laden gebeurt in een apart pwsh-proces,
        # zodat de MSAL-versies van de modules niet in dit proces blijven hangen.
        $v = Find-CisModule $m
        $ok = $v -and -not ($m.Advised -and $v -lt $m.Advised)
        if ($ok) {
            $load = "Import-Module $($m.Name) -DisableNameChecking -ErrorAction Stop"
            if ($m.WinPs) { $load = "try { $load } catch { Import-Module $($m.Name) -DisableNameChecking -UseWindowsPowerShell -ErrorAction Stop }" }
            $out = & (Get-Process -Id $PID).Path -NoLogo -NoProfile -NonInteractive -Command "$load; 'CIS-MODULE-OK'" 2>&1
            $ok = ($LASTEXITCODE -eq 0) -and ("$out" -match 'CIS-MODULE-OK')
            if (-not $ok) { Write-Host "    [fout] laden mislukt: $(("$out" -split "`n")[0])" -ForegroundColor Red }
        }
        if ($ok) { Write-Host ("    [ok] {0} {1} geïnstalleerd en te laden" -f $m.Name, $v) -ForegroundColor Green }
        else { $failed += $t }
    }
    if ($failed) {
        Write-Host ''
        Write-Host 'Deze module(s) konden niet worden geïnstalleerd. Los dit handmatig op (bijvoorbeeld in een nieuw pwsh-venster) en start het script opnieuw:' -ForegroundColor Red
        foreach ($t in $failed) { Write-Host "  $($t.M.Name):  $(Get-CisInstallCommand $t.M -Upgrade:$t.Upgrade)" -ForegroundColor Red }
        return $false
    }
    Write-Host 'Alle modules zijn geïnstalleerd en gecontroleerd.' -ForegroundColor Green
    return $true
}

Export-ModuleMember -Function Test-CisRequiredModules, Get-CisAuditConfig, New-CisInteractiveConfig, Complete-CisAuditConfig, Get-CisGraphDelegatedScopes, Get-CisAuditCertificate, Get-CisAppToken, Get-CisTokenClaims, Get-CisRequiredPermissions
