#Requires -Version 7.2
<#
.SYNOPSIS
    Maakt op de auditlaptop het certificaat voor een klant aan en exporteert het
    publieke deel (.cer) dat de klant uploadt bij de app-registratie.

.DESCRIPTION
    Werkwijze als de klant de app zelf aanmaakt (docs/klant-handleiding-app-registratie.md):
      1. Auditor: ./setup/New-CisAuditCertificate.ps1 -Customer "Contoso BV"
         -> certificaat met niet-exporteerbare privésleutel in CurrentUser\My
         -> out/contoso-bv.cer (alleen de publieke sleutel, veilig om te mailen)
      2. Klant: maakt de app aan, uploadt de .cer, geeft rechten + admin consent, kent Global Reader toe
         en stuurt tenant-ID, client-ID (app-ID) en het tenantdomein terug.
      3. Auditor: ./setup/New-CisTenantConfig.ps1 met die gegevens en de thumbprint uit stap 1.
      4. Auditor: ./setup/Test-CisAuditAccess.ps1 (pre-flight) en daarna de run.

    Een client secret (shared secret) wordt bewust niet gebruikt: Exchange Online, Security &
    Compliance, Teams en SharePoint accepteren voor app-only toegang alleen een certificaat.

    Op macOS/Linux (geen Windows-certificaatopslag) toont het script de openssl-opdrachten voor een
    PFX met wachtwoord; gebruik dan 'certificatePath' in de tenantconfiguratie.

.EXAMPLE
    ./setup/New-CisAuditCertificate.ps1 -Customer "Contoso BV"
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $Customer,
    [int] $ValidityDays = 90,
    [string] $OutDirectory = (Join-Path $PSScriptRoot '..' 'out')
)
$ErrorActionPreference = 'Stop'
$slug = ($Customer -replace '[^\w\-]', '-').ToLower()
New-Item -ItemType Directory -Force -Path $OutDirectory | Out-Null
$cerPath = Join-Path $OutDirectory "$slug.cer"

if (-not $IsWindows) {
    $pfx = Join-Path $OutDirectory "$slug.pfx"
    Write-Host 'Geen Windows-certificaatopslag beschikbaar. Maak het certificaat met openssl:' -ForegroundColor Yellow
    Write-Host "  openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days $ValidityDays -subj '/CN=CIS-Audit-$slug' -keyout $slug.key -out $cerPath"
    Write-Host "  openssl pkcs12 -export -inkey $slug.key -in $cerPath -out $pfx   # kies een sterk wachtwoord"
    Write-Host "  rm $slug.key"
    Write-Host "Stuur $cerPath naar de klant en zet in de tenantconfiguratie: `"certificatePath`": `"$pfx`"."
    return
}

$cert = New-SelfSignedCertificate -Subject "CN=CIS-Audit-$slug" -CertStoreLocation 'Cert:\CurrentUser\My' `
    -KeyExportPolicy NonExportable -KeySpec Signature -KeyLength 3072 -KeyAlgorithm RSA -HashAlgorithm SHA256 `
    -NotAfter (Get-Date).AddDays($ValidityDays) -FriendlyName "CIS audit $Customer"
[IO.File]::WriteAllBytes($cerPath, $cert.RawData)

Write-Host "Certificaat aangemaakt in CurrentUser\My (privésleutel niet exporteerbaar)." -ForegroundColor Green
Write-Host "  Thumbprint : $($cert.Thumbprint)"
Write-Host "  Geldig tot : $($cert.NotAfter)"
Write-Host "  Voor klant : $cerPath  (alleen de publieke sleutel; veilig om te versturen)"
[pscustomobject]@{ Thumbprint = $cert.Thumbprint; NotAfter = $cert.NotAfter; CerFile = (Resolve-Path $cerPath).Path }
