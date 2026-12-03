#Requires -Version 5.1
<#
.SYNOPSIS
    Maakt (of werkt bij) in JULLIE EIGEN productietenant de multi-tenant app-registratie "CIS Audit"
    waarmee de audittool alle klanttenants alleen-lezend uitleest. Bedoeld voor een Windows-computer.

.DESCRIPTION
    Eenmalig uit te voeren door een beheerder van jullie tenant (Application Administrator,
    Cloud Application Administrator of Global Administrator). Werkt in Windows PowerShell 5.1 en PowerShell 7.

    Wat het script doet:
      1. Installeert zo nodig de modules Microsoft.Graph.Authentication en Microsoft.Graph.Applications (CurrentUser).
      2. Meldt aan bij jullie tenant met alleen het recht Application.ReadWrite.All.
      3. Maakt de app-registratie aan met "Accounts in any organizational directory" (multi-tenant),
         of werkt een bestaande app met dezelfde naam bij (rechten, redirect-URI).
      4. Zet de applicatierechten (Application, geen Delegated) uit permissions.json, afgestemd op de checks
         in de tool: Microsoft Graph (alleen .Read-rechten), Exchange.ManageAsApp en, tenzij -SkipSharePoint,
         Sites.FullControl.All op SharePoint (er bestaat geen alleen-lezen-variant voor app-only PnP/SPO).
      5. Koppelt een certificaat (alleen het publieke deel). Er wordt GEEN client secret gemaakt.
           -CertificatePath  : de .cer van de webapp-VM (deploy/secrets/cis-audit.cer). Aanbevolen: de
                               privésleutel blijft dan op de VM.
           -NewCertificate   : maakt hier een nieuw zelfondertekend certificaat, exporteert .cer en een
                               met wachtwoord beveiligde .pfx naar -OutputFolder en verwijdert het daarna
                               uit het Windows-certificaatarchief (tenzij -KeepCertificateInStore).
      6. Geeft GEEN admin consent in jullie eigen tenant: de app krijgt daar geen leestoegang.
      7. Schrijft naar -OutputFolder:
           cis-audit-app.json          app-ID, tenant, certificaatgegevens en de consent-link-sjabloon
           klant-onboarding.txt        korte instructie voor de beheerder van een klant
           (bij -CustomerTenantId)     de toestemmingslink voor die ene klant

.PARAMETER BaseUrl
    Adres van de webapp, bijv. https://audit.bureau.nl. Het script registreert dan <BaseUrl>/consent/callback
    als redirect-URI, zodat de klant na de toestemming terugkomt in de webapp. Zonder BaseUrl geen redirect-URI.

.PARAMETER CustomerTenantId
    Optioneel: tenant-ID of domein (contoso.onmicrosoft.com) van een klant; het script toont dan meteen
    de toestemmingslink voor die klant. Je kunt het script later opnieuw draaien met alleen
    -CustomerTenantId en -AppId om een link te maken zonder iets te wijzigen.

.EXAMPLE
    # Aanbevolen: certificaat van de webapp-VM gebruiken
    .\Install-CisAuditApp-Windows.ps1 -BaseUrl https://audit.bureau.nl -CertificatePath C:\Temp\cis-audit.cer

.EXAMPLE
    # Nog geen VM: hier een certificaat maken (2 jaar geldig) en de .pfx later veilig naar de VM brengen
    .\Install-CisAuditApp-Windows.ps1 -NewCertificate -OutputFolder C:\CisAudit

.EXAMPLE
    # Alleen een toestemmingslink maken voor een klant (wijzigt niets, meldt niet aan)
    .\Install-CisAuditApp-Windows.ps1 -AppId 11111111-2222-3333-4444-555555555555 -CustomerTenantId contoso.onmicrosoft.com -BaseUrl https://audit.bureau.nl

.NOTES
    Uitvoeren als het script geblokkeerd wordt:  Unblock-File .\Install-CisAuditApp-Windows.ps1
    of eenmalig:                                  powershell -ExecutionPolicy Bypass -File .\Install-CisAuditApp-Windows.ps1 ...
#>
[CmdletBinding(DefaultParameterSetName = 'CertFile')]
param(
    [Parameter(ParameterSetName = 'CertFile', Mandatory)] [string] $CertificatePath,
    [Parameter(ParameterSetName = 'NewCert', Mandatory)] [switch] $NewCertificate,
    [Parameter(ParameterSetName = 'NewCert')] [ValidateRange(1, 36)] [int] $CertificateValidityMonths = 24,
    [Parameter(ParameterSetName = 'NewCert')] [switch] $KeepCertificateInStore,
    [Parameter(ParameterSetName = 'LinkOnly', Mandatory)] [string] $AppId,

    [ValidatePattern('^(https://\S+|http://localhost(:\d+)?/?)$')] [string] $BaseUrl,
    [string] $CustomerTenantId,
    [string] $AppName = 'CIS Audit',
    [string] $TenantId,
    [string] $OutputFolder = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'CisAuditApp'),
    [string] $PermissionsFile = (Join-Path $PSScriptRoot 'permissions.json'),
    [string] $LogoPath,
    [switch] $SkipSharePoint,
    # Vervangt ALLE bestaande certificaten van een bestaande app door het nieuwe (bij rotatie: liever via de portal toevoegen)
    [switch] $ReplaceCertificates,
    [switch] $UseDeviceCode
)

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$GlobalReaderTemplateId = 'f2ef992c-3afb-46b9-b7cf-a126ee74c451'

function Write-Step([string] $Text) { Write-Host ''; Write-Host "== $Text" -ForegroundColor Cyan }

function Get-ConsentUrl([string] $Tenant, [string] $ClientId) {
    $t = if ($Tenant) { $Tenant } else { '<tenant-id-of-domein-van-klant>' }
    $url = "https://login.microsoftonline.com/$t/adminconsent?client_id=$ClientId"
    if ($BaseUrl) { $url += '&redirect_uri=' + [Uri]::EscapeDataString($BaseUrl.TrimEnd('/') + '/consent/callback') }
    $url
}

# ---------------------------------------------------------------------------------------------------------
# Alleen een link maken
# ---------------------------------------------------------------------------------------------------------
if ($PSCmdlet.ParameterSetName -eq 'LinkOnly') {
    if (-not $CustomerTenantId) { throw 'Geef -CustomerTenantId op om een toestemmingslink te maken.' }
    Write-Host 'Toestemmingslink voor de beheerder van de klant:'
    Write-Host (Get-ConsentUrl $CustomerTenantId $AppId) -ForegroundColor Yellow
    return
}

# ---------------------------------------------------------------------------------------------------------
# Rechten
# ---------------------------------------------------------------------------------------------------------
# Kopie van setup/permissions.json, voor als dit script los (zonder de rest van de repo) wordt gebruikt.
$embeddedPermissions = @'
{
  "resources": [
    { "name": "Microsoft Graph", "appId": "00000003-0000-0000-c000-000000000000",
      "applicationPermissions": [
        { "value": "Directory.Read.All" }, { "value": "Policy.Read.All" }, { "value": "RoleManagement.Read.Directory" },
        { "value": "Domain.Read.All" }, { "value": "Organization.Read.All" }, { "value": "AuditLog.Read.All" },
        { "value": "UserAuthenticationMethod.Read.All" }, { "value": "SharePointTenantSettings.Read.All" },
        { "value": "Policy.Read.DeviceConfiguration" }, { "value": "RoleManagementPolicy.Read.Directory" },
        { "value": "RoleEligibilitySchedule.Read.Directory" }, { "value": "RoleAssignmentSchedule.Read.Directory" },
        { "value": "AccessReview.Read.All" }, { "value": "DeviceManagementConfiguration.Read.All" },
        { "value": "DeviceManagementServiceConfig.Read.All" }, { "value": "OrgSettings-AppsAndServices.Read.All" },
        { "value": "OrgSettings-Forms.Read.All" }, { "value": "OnPremDirectorySynchronization.Read.All" },
        { "value": "User.Read.All" }, { "value": "Group.Read.All" }, { "value": "Application.Read.All" },
        { "value": "Policy.Read.AuthenticationMethod" } ] },
    { "name": "Office 365 Exchange Online", "appId": "00000002-0000-0ff1-ce00-000000000000",
      "applicationPermissions": [ { "value": "Exchange.ManageAsApp" } ] },
    { "name": "Office 365 SharePoint Online", "appId": "00000003-0000-0ff1-ce00-000000000000",
      "applicationPermissions": [ { "value": "Sites.FullControl.All" } ] }
  ]
}
'@
if (Test-Path -LiteralPath $PermissionsFile) {
    $perms = Get-Content -LiteralPath $PermissionsFile -Raw | ConvertFrom-Json
    Write-Host "Rechten gelezen uit $PermissionsFile"
} else {
    $perms = $embeddedPermissions | ConvertFrom-Json
    Write-Host 'permissions.json niet gevonden naast het script; ingebouwde rechtenlijst gebruikt.'
}
$resources = @($perms.resources | Where-Object { -not ($SkipSharePoint -and $_.name -eq 'Office 365 SharePoint Online') })

# ---------------------------------------------------------------------------------------------------------
# Modules
# ---------------------------------------------------------------------------------------------------------
Write-Step 'Modules controleren'
foreach ($m in 'Microsoft.Graph.Authentication', 'Microsoft.Graph.Applications') {
    if (-not (Get-Module -ListAvailable -Name $m)) {
        Write-Host "Module $m installeren (CurrentUser)..."
        if (-not (Get-PackageProvider -ListAvailable -Name NuGet -ErrorAction SilentlyContinue)) {
            Install-PackageProvider -Name NuGet -MinimumVersion 2.8.5.201 -Scope CurrentUser -Force | Out-Null
        }
        Install-Module $m -Scope CurrentUser -Repository PSGallery -Force -AllowClobber
    }
    Import-Module $m
}

# ---------------------------------------------------------------------------------------------------------
# Certificaat
# ---------------------------------------------------------------------------------------------------------
Write-Step 'Certificaat'
New-Item -ItemType Directory -Path $OutputFolder -Force | Out-Null
$pfxPath = $null
if ($NewCertificate) {
    $subject = "CN=$AppName"
    $cert = New-SelfSignedCertificate -Subject $subject -CertStoreLocation 'Cert:\CurrentUser\My' `
        -KeyExportPolicy Exportable -KeySpec Signature -KeyLength 2048 -KeyAlgorithm RSA -HashAlgorithm SHA256 `
        -NotAfter (Get-Date).AddMonths($CertificateValidityMonths)
    $cerPath = Join-Path $OutputFolder 'cis-audit.cer'
    $pfxPath = Join-Path $OutputFolder 'cis-audit.pfx'
    Export-Certificate -Cert $cert -FilePath $cerPath -Type CERT | Out-Null
    $pwd1 = Read-Host 'Wachtwoord voor cis-audit.pfx (min. 12 tekens)' -AsSecureString
    $pwd2 = Read-Host 'Herhaal wachtwoord' -AsSecureString
    $plain1 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($pwd1))
    $plain2 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($pwd2))
    if ($plain1 -ne $plain2 -or $plain1.Length -lt 12) {
        Remove-Item -LiteralPath "Cert:\CurrentUser\My\$($cert.Thumbprint)" -DeleteKey -ErrorAction SilentlyContinue
        throw 'Wachtwoorden verschillen of zijn korter dan 12 tekens. Er is niets aangemaakt.'
    }
    $exportArgs = @{ Cert = $cert; FilePath = $pfxPath; Password = $pwd1 }
    if ((Get-Command Export-PfxCertificate).Parameters.ContainsKey('CryptoAlgorithmOption')) { $exportArgs.CryptoAlgorithmOption = 'AES256_SHA256' }
    Export-PfxCertificate @exportArgs | Out-Null
    $plain1 = $null; $plain2 = $null
    if (-not $KeepCertificateInStore) {
        Remove-Item -LiteralPath "Cert:\CurrentUser\My\$($cert.Thumbprint)" -DeleteKey
        Write-Host 'Certificaat uit het Windows-certificaatarchief verwijderd; de privésleutel staat alleen nog in de .pfx.'
    }
    $cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2 -ArgumentList $cerPath
    Write-Host "Nieuw certificaat: $cerPath (publiek) en $pfxPath (privé)" -ForegroundColor Green
} else {
    $resolved = (Resolve-Path -LiteralPath $CertificatePath).Path
    if ($resolved -match '\.(pfx|p12)$') { throw 'Geef het publieke .cer-bestand op, niet de .pfx met de privésleutel.' }
    $cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2 -ArgumentList $resolved
    if ($cert.HasPrivateKey) { throw 'Dit bestand bevat een privésleutel. Gebruik alleen het publieke deel (.cer).' }
}
if ($cert.NotAfter -lt (Get-Date).AddDays(30)) { Write-Warning "Certificaat verloopt binnenkort ($($cert.NotAfter))." }
Write-Host "Onderwerp: $($cert.Subject)  Vingerafdruk: $($cert.Thumbprint)  Geldig tot: $($cert.NotAfter.ToString('yyyy-MM-dd'))"

# ---------------------------------------------------------------------------------------------------------
# Aanmelden
# ---------------------------------------------------------------------------------------------------------
Write-Step 'Aanmelden bij jullie tenant'
$connectArgs = @{ Scopes = 'Application.ReadWrite.All'; NoWelcome = $true }
if ($TenantId) { $connectArgs.TenantId = $TenantId }
if ($UseDeviceCode) { $connectArgs.UseDeviceCode = $true }
Connect-MgGraph @connectArgs
$ctx = Get-MgContext
Write-Host "Verbonden met tenant $($ctx.TenantId) als $($ctx.Account)"

try {
    # -----------------------------------------------------------------------------------------------------
    # Rechten opzoeken (app role IDs) in de service principals van Microsoft
    # -----------------------------------------------------------------------------------------------------
    Write-Step 'Rechten opzoeken'
    $rra = @()
    $permSummary = @()
    foreach ($r in $resources) {
        $sp = Get-MgServicePrincipal -Filter "appId eq '$($r.appId)'" -Property AppRoles, DisplayName
        if (-not $sp) { throw "Service principal voor $($r.name) niet gevonden in jullie tenant." }
        $access = @()
        foreach ($p in $r.applicationPermissions) {
            $role = $sp.AppRoles | Where-Object { $_.Value -eq $p.value -and $_.AllowedMemberTypes -contains 'Application' }
            if (-not $role) { throw "Applicatierecht $($p.value) niet gevonden op $($r.name)." }
            $access += @{ Id = $role.Id; Type = 'Role' }
            $permSummary += "$($r.name): $($p.value)"
        }
        $rra += @{ ResourceAppId = $r.appId; ResourceAccess = $access }
        Write-Host ("  {0}: {1} rechten" -f $r.name, $access.Count)
    }

    $keyCred = @{
        Type = 'AsymmetricX509Cert'; Usage = 'Verify'; Key = $cert.RawData
        DisplayName = "$($cert.Subject) ($($cert.NotAfter.ToString('yyyy-MM-dd')))"
        StartDateTime = $cert.NotBefore.ToUniversalTime(); EndDateTime = $cert.NotAfter.ToUniversalTime()
    }
    $redirects = @(); if ($BaseUrl) { $redirects = @($BaseUrl.TrimEnd('/') + '/consent/callback') }
    $notes = 'Leest alleen-lezend de beveiligingsinstellingen van klanttenants voor de CIS Microsoft 365-audit. ' +
             'Klanten geven toestemming via een admin-consent-link en kennen daarna de rol Global Reader toe.'

    # -----------------------------------------------------------------------------------------------------
    # App aanmaken of bijwerken
    # -----------------------------------------------------------------------------------------------------
    Write-Step 'App-registratie'
    $safeName = $AppName.Replace("'", "''")
    $existing = @(Get-MgApplication -Filter "displayName eq '$safeName'" -Property Id, AppId, KeyCredentials, Web, SignInAudience)
    if ($existing.Count -gt 1) { throw "Er bestaan $($existing.Count) apps met de naam '$AppName'. Ruim dubbele apps op of kies een andere -AppName." }

    if ($existing.Count -eq 1) {
        $app = $existing[0]
        Write-Host "Bestaande app gevonden ($($app.AppId)); rechten en instellingen worden bijgewerkt."
        $update = @{ SignInAudience = 'AzureADMultipleOrgs'; RequiredResourceAccess = $rra; Notes = $notes }
        if ($BaseUrl) {
            $uris = @($app.Web.RedirectUris) + $redirects | Where-Object { $_ } | Select-Object -Unique
            $update.Web = @{ RedirectUris = @($uris) }
        }
        $thumbs = @($app.KeyCredentials | ForEach-Object { if ($_.CustomKeyIdentifier) { [BitConverter]::ToString($_.CustomKeyIdentifier).Replace('-', '') } })
        if ($thumbs -contains $cert.Thumbprint) {
            Write-Host 'Certificaat staat al op de app.'
        } elseif (@($app.KeyCredentials).Count -eq 0 -or $ReplaceCertificates) {
            $update.KeyCredentials = @($keyCred)
            if ($ReplaceCertificates) { Write-Warning 'Alle bestaande certificaten van de app worden vervangen door het nieuwe.' }
        } else {
            Write-Warning ('De app heeft al een ander certificaat. Het nieuwe is NIET toegevoegd. Voeg het toe via Entra > App registrations > ' +
                           "$AppName > Certificates & secrets (zo blijft het oude werken tot de VM over is), of draai opnieuw met -ReplaceCertificates.")
        }
        Update-MgApplication -ApplicationId $app.Id @update
    } else {
        $newArgs = @{
            DisplayName = $AppName; SignInAudience = 'AzureADMultipleOrgs'; Notes = $notes
            KeyCredentials = @($keyCred); RequiredResourceAccess = $rra
        }
        if ($BaseUrl) { $newArgs.Web = @{ RedirectUris = $redirects } }
        $app = New-MgApplication @newArgs
        Write-Host "App aangemaakt: $AppName ($($app.AppId))" -ForegroundColor Green
    }

    # Service principal in de eigen tenant: nodig om de app als 'verified publisher' te kunnen markeren en
    # handig om te testen. Er wordt GEEN admin consent gegeven, dus de app kan in jullie tenant niets lezen.
    if (-not (Get-MgServicePrincipal -Filter "appId eq '$($app.AppId)'")) { New-MgServicePrincipal -AppId $app.AppId | Out-Null }

    if ($LogoPath) {
        $logo = (Resolve-Path -LiteralPath $LogoPath).Path
        $type = if ($logo -match '\.jpe?g$') { 'image/jpeg' } else { 'image/png' }
        Set-MgApplicationLogo -ApplicationId $app.Id -InFile $logo -ContentType $type
        Write-Host 'Logo ingesteld.'
    }

    # -----------------------------------------------------------------------------------------------------
    # Uitvoer
    # -----------------------------------------------------------------------------------------------------
    Write-Step 'Gegevens en klantinstructie'
    $info = [ordered]@{
        appName = $AppName; appId = $app.AppId; homeTenantId = $ctx.TenantId; createdOrUpdated = (Get-Date).ToString('s')
        signInAudience = 'AzureADMultipleOrgs'; redirectUris = $redirects
        certificate = [ordered]@{ subject = $cert.Subject; thumbprint = $cert.Thumbprint; notAfter = $cert.NotAfter.ToString('yyyy-MM-dd'); pfx = $pfxPath }
        consentUrlTemplate = (Get-ConsentUrl '' $app.AppId)
        directoryRoleForCustomer = 'Global Reader'; permissions = $permSummary
    }
    $infoPath = Join-Path $OutputFolder 'cis-audit-app.json'
    $info | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $infoPath -Encoding UTF8

    $spoLine = if ($SkipSharePoint) { '' } else {
        "   Let op: voor SharePoint vraagt de app 'Sites.FullControl.All'. Microsoft heeft geen alleen-lezen-variant`r`n" +
        "   voor app-only SharePoint-beheer; de tool voert uitsluitend opvragingen (Get) uit.`r`n" }
    $onboarding = @"
CIS Microsoft 365-audit: toegang verlenen (alleen lezen)
=========================================================

Wij voeren de audit uit met de app "$AppName" (app-ID $($app.AppId)).
De app kan uitsluitend instellingen lezen; er wordt niets gewijzigd. Er is geen wachtwoord
of gebruikersaccount nodig: de app meldt zich aan met een certificaat dat bij ons blijft.

Wat u nodig hebt: een account met de rol Global Administrator (of Privileged Role Administrator
voor stap 2, en Global/Cloud Application Administrator voor stap 1).

Stap 1 - Toestemming geven (ca. 2 minuten)
   Open de link die u van ons ontvangt. Die heeft deze vorm:
   $(Get-ConsentUrl '<uw-tenant-id>' $app.AppId)

   Meld u aan, controleer de naam van de app en de lijst met rechten, en klik op "Accepteren".
$spoLine
Stap 2 - Rol Global Reader toekennen (ca. 2 minuten)
   Microsoft Entra-beheercentrum (https://entra.microsoft.com) > Identiteit > Rollen en beheerders
   > "Global Reader" (Globale lezer) > Toewijzingen toevoegen > selecteer "$AppName" > Toevoegen.
   (Met PIM: kies een actieve toewijzing voor de duur van de audit.)

   Of in PowerShell (Microsoft.Graph-module):
     Connect-MgGraph -Scopes RoleManagement.ReadWrite.Directory
     `$sp = Get-MgServicePrincipal -Filter "appId eq '$($app.AppId)'"
     New-MgRoleManagementDirectoryRoleAssignment -PrincipalId `$sp.Id -RoleDefinitionId $GlobalReaderTemplateId -DirectoryScopeId '/'

Stap 3 - Laat ons weten dat het klaar is
   Stuur ons uw tenant-ID (Entra-beheercentrum > Overzicht) als die nog niet bij ons bekend is.

Na de audit
   U kunt de toegang direct intrekken: Entra-beheercentrum > Enterprise-toepassingen > "$AppName"
   > Eigenschappen > "Ingeschakeld voor gebruikers om zich aan te melden" op Nee, of de app verwijderen.
   Verwijder ook de rol Global Reader. Wij adviseren dit na afronding van de audit te doen.
"@
    $onboardingPath = Join-Path $OutputFolder 'klant-onboarding.txt'
    Set-Content -LiteralPath $onboardingPath -Value $onboarding -Encoding UTF8

    Write-Host ''
    Write-Host 'Klaar.' -ForegroundColor Green
    Write-Host "  App-ID (client ID):     $($app.AppId)"
    Write-Host "  Jullie tenant:          $($ctx.TenantId)"
    Write-Host "  Voor de webapp (.env):  CIS_APP_ID=$($app.AppId)"
    Write-Host "  Gegevens:               $infoPath"
    Write-Host "  Klantinstructie:        $onboardingPath"
    Write-Host "  Consent-link-sjabloon:  $(Get-ConsentUrl '' $app.AppId)"
    if ($CustomerTenantId) {
        Write-Host ''
        Write-Host "Toestemmingslink voor $($CustomerTenantId):" -ForegroundColor Yellow
        Write-Host (Get-ConsentUrl $CustomerTenantId $app.AppId) -ForegroundColor Yellow
    }
    if ($pfxPath) {
        Write-Host ''
        Write-Warning ("$pfxPath bevat de privésleutel en geeft leestoegang tot ALLE klanten die toestemming geven. " +
            'Zet hem in een kluis (bijv. Key Vault) of direct op de webapp-VM (deploy/secrets/cis-audit.pfx, wachtwoord in ' +
            'deploy/secrets/cis_cert_password) en verwijder daarna de lokale kopie.')
    }
    Write-Host ''
    Write-Host 'Volgende stappen:'
    Write-Host "  - Entra > App registrations > $AppName > Branding & properties: logo, homepage, privacy- en voorwaarden-URL invullen,"
    Write-Host '    publisher domain op jullie eigen domein zetten en de app als verified publisher markeren (MPN/Partner ID).'
    Write-Host '  - Geef in jullie eigen tenant GEEN admin consent op deze rechten.'
    Write-Host '  - Stuur per klant de toestemmingslink + klant-onboarding.txt (of maak de link in de webapp).'
}
finally {
    Disconnect-MgGraph | Out-Null
}
