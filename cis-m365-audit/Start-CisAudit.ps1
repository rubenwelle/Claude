#Requires -Version 7.2
<#
.SYNOPSIS
    Eén run per tenant: gegevens ophalen, checks uitvoeren, bewijs vastleggen en
    het beoordelingsbestand voor de auditor klaarzetten.

    Vooraf draait de pre-flight check (setup/Test-CisAuditAccess.ps1). Ontbreken er rechten,
    dan stopt het script; met -SkipPreflight draait de run toch en krijgen de geraakte
    controls de status ERROR.

.EXAMPLE
    ./Start-CisAudit.ps1 -ConfigPath ./config/tenants/contoso-bv.json

    Daarna:
      1. vul runs/<run>/review/beoordeling.xlsx in
      2. python -m cisaudit review-import runs/<run>
      3. python -m cisaudit report runs/<run> --final [--template huisstijl.docx]
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $ConfigPath,
    [string] $OutputRoot = (Join-Path $PSScriptRoot 'runs'),
    [string] $Python = 'python',
    [switch] $SkipTeams,
    [switch] $SkipExchange,
    [switch] $SkipCompliance,
    [switch] $SkipSharePoint,
    [switch] $SkipPreflight,
    [string] $CertificatePassword
)
$ErrorActionPreference = 'Stop'
if (-not $SkipPreflight) {
    & (Join-Path $PSScriptRoot 'setup' 'Test-CisAuditAccess.ps1') -ConfigPath $ConfigPath -CertificatePassword $CertificatePassword
    if ($LASTEXITCODE) {
        throw 'Pre-flight check: er ontbreken rechten (zie hierboven). Laat de klant ze toevoegen, of start met -SkipPreflight om toch te draaien.'
    }
}
$runDir = & (Join-Path $PSScriptRoot 'collector' 'Invoke-CisCollection.ps1') -ConfigPath $ConfigPath -OutputRoot $OutputRoot `
    -SkipTeams:$SkipTeams -SkipExchange:$SkipExchange -SkipCompliance:$SkipCompliance -SkipSharePoint:$SkipSharePoint `
    -CertificatePassword $CertificatePassword | Select-Object -Last 1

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
