#Requires -Version 7.2
<#
.SYNOPSIS
    Eén run per tenant: gegevens ophalen, checks uitvoeren, bewijs vastleggen en
    het beoordelingsbestand voor de auditor klaarzetten.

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
    [switch] $SkipExchange
)
$ErrorActionPreference = 'Stop'
$runDir = & (Join-Path $PSScriptRoot 'collector' 'Invoke-CisCollection.ps1') -ConfigPath $ConfigPath -OutputRoot $OutputRoot `
    -SkipTeams:$SkipTeams -SkipExchange:$SkipExchange | Select-Object -Last 1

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
