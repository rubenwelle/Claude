#Requires -Version 7.2
<#
.SYNOPSIS
    Eén run per tenant: gegevens ophalen, checks uitvoeren, bewijs vastleggen en
    het beoordelingsbestand voor de auditor klaarzetten.

    Vooraf draait de pre-flight check (setup/Test-CisAuditAccess.ps1). Ontbreken er rechten,
    dan stopt het script; met -SkipPreflight draait de run toch en krijgen de geraakte
    controls de status ERROR.

    Met -Interactive is er geen app-registratie nodig: je logt zelf in met een account van de
    klant (gebruikersnaam, wachtwoord en MFA in het gewone Microsoft-inlogvenster). De pre-flight
    wordt dan overgeslagen; in collection-log.json staat welke rechten ontbraken. Na afloop staat
    naast de runmap een zip die je in de webapp bij de klant kunt uploaden (Audits > Run uploaden).
    Zie docs/interactief-inloggen.md.

.EXAMPLE
    ./Start-CisAudit.ps1 -ConfigPath ./config/tenants/contoso-bv.json
.EXAMPLE
    ./Start-CisAudit.ps1 -Interactive -TenantDomain contoso.onmicrosoft.com -Customer "Contoso BV" -Account auditor@contoso.onmicrosoft.com

    Daarna:
      1. vul runs/<run>/review/beoordeling.xlsx in
      2. python -m cisaudit review-import runs/<run>
      3. python -m cisaudit report runs/<run> --final [--template huisstijl.docx]
#>
[CmdletBinding(DefaultParameterSetName = 'Config')]
param(
    [Parameter(ParameterSetName = 'Config', Mandatory)] [string] $ConfigPath,
    [Parameter(ParameterSetName = 'Direct', Mandatory)] [string] $TenantDomain,
    [Parameter(ParameterSetName = 'Direct')] [string] $Customer,
    [switch] $Interactive,
    [string] $Account,
    [string] $OutputRoot = (Join-Path $PSScriptRoot 'runs'),
    [string] $Python = 'python',
    [switch] $SkipTeams,
    [switch] $SkipExchange,
    [switch] $SkipCompliance,
    [switch] $SkipSharePoint,
    [switch] $SkipPreflight,
    [string] $CertificatePassword,
    [int] $SectionTimeoutMinutes = 15,
    # Sla de controle op geïnstalleerde PowerShell-modules over
    [switch] $SkipModuleCheck
)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'collector' 'CisAudit.Common.psm1') -Force
if ($PSCmdlet.ParameterSetName -eq 'Direct') { $Interactive = [switch]$true }
elseif (-not $Interactive) { $Interactive = [switch]((Get-CisAuditConfig -Path $ConfigPath).authMode -eq 'interactive') }

if (-not $SkipModuleCheck) {
    $modulesOk = Test-CisRequiredModules -Interactive:$Interactive -SkipExchange:$SkipExchange -SkipCompliance:$SkipCompliance `
        -SkipTeams:$SkipTeams -SkipSharePoint:$SkipSharePoint
    if (-not $modulesOk) {
        throw 'Gestopt: niet alle benodigde PowerShell-modules zijn geïnstalleerd (zie hierboven). Los dit handmatig op en start het script opnieuw.'
    }
    Write-Host ''
}
if ($Interactive) {
    Write-Host 'Interactieve modus: inloggen met een account van de klant, geen app-registratie. Pre-flight overgeslagen.' -ForegroundColor Cyan
} elseif (-not $SkipPreflight) {
    & (Join-Path $PSScriptRoot 'setup' 'Test-CisAuditAccess.ps1') -ConfigPath $ConfigPath -CertificatePassword $CertificatePassword
    if ($LASTEXITCODE) {
        throw 'Pre-flight check: er ontbreken rechten (zie hierboven). Laat de klant ze toevoegen, of start met -SkipPreflight om toch te draaien.'
    }
}
$collect = @{
    OutputRoot = $OutputRoot; SkipTeams = $SkipTeams; SkipExchange = $SkipExchange
    SkipCompliance = $SkipCompliance; SkipSharePoint = $SkipSharePoint; SectionTimeoutMinutes = $SectionTimeoutMinutes
    SkipModuleCheck = $true
}
if ($PSCmdlet.ParameterSetName -eq 'Direct') { $collect.TenantDomain = $TenantDomain; $collect.Customer = $Customer }
else { $collect.ConfigPath = $ConfigPath }
if ($Interactive) { $collect.Interactive = $true; if ($Account) { $collect.Account = $Account } }
else { $collect.CertificatePassword = $CertificatePassword }
$runDir = & (Join-Path $PSScriptRoot 'collector' 'Invoke-CisCollection.ps1') @collect | Select-Object -Last 1

# Zip met de ruwe gegevens, om in de webapp te uploaden
$zip = "$runDir.zip"
Compress-Archive -Path (Join-Path $runDir 'raw'), (Join-Path $runDir 'run.json'), (Join-Path $runDir 'collection-log.json') `
    -DestinationPath $zip -Force
Write-Host "Upload-bestand voor de webapp: $zip" -ForegroundColor Cyan

# Windows heeft een 'python'-snelkoppeling naar de Microsoft Store die niets doet; daarom echt testen
$pyOk = $false
if (Get-Command $Python -ErrorAction SilentlyContinue) {
    Push-Location $PSScriptRoot
    try { $null = & $Python -c "import cisaudit" 2>$null; $pyOk = ($LASTEXITCODE -eq 0) } catch { $pyOk = $false }
    finally { Pop-Location }
}
if (-not $pyOk) {
    Write-Host "Python met het pakket cisaudit ('$Python') niet gevonden: de checks worden hier niet uitgevoerd. Upload $zip in de webapp (klant > Audits > Run uploaden)." -ForegroundColor Yellow
    return
}
Push-Location $PSScriptRoot
try {
    & $Python -m cisaudit evaluate $runDir
    if ($LASTEXITCODE) { throw 'Evaluatie mislukt' }
    & $Python -m cisaudit review-export $runDir
    if ($LASTEXITCODE) { throw 'Beoordelingsbestand maken mislukt' }
} finally { Pop-Location }

Write-Host ''
Write-Host "Volgende stap: beoordeel $runDir/review/beoordeling.xlsx en voer daarna uit:" -ForegroundColor Cyan
Write-Host "  python -m cisaudit review-import `"$runDir`""
Write-Host "  python -m cisaudit report `"$runDir`" --final"
Write-Host "Of upload $zip in de webapp en beoordeel daar."
