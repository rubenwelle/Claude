#Requires -Version 7.2
<#
.SYNOPSIS
    Trekt de audittoegang weer in: verwijdert de app-registratie (inclusief service
    principal, toestemmingen en roltoewijzing) en optioneel het lokale certificaat.

.EXAMPLE
    ./Remove-CisAuditApp.ps1 -ConfigPath ../config/tenants/contoso-bv.json -RemoveLocalCertificate
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)] [string] $ConfigPath,
    [switch] $RemoveLocalCertificate
)
$ErrorActionPreference = 'Stop'
Import-Module Microsoft.Graph.Authentication, Microsoft.Graph.Applications
$cfg = Get-Content $ConfigPath -Raw | ConvertFrom-Json

Connect-MgGraph -TenantId $cfg.tenantId -Scopes 'Application.ReadWrite.All' -NoWelcome
$app = Get-MgApplication -Filter "appId eq '$($cfg.appId)'"
if (-not $app) {
    Write-Warning "App $($cfg.appId) niet (meer) gevonden in tenant $($cfg.tenantId)."
} elseif ($PSCmdlet.ShouldProcess("$($app.DisplayName) ($($cfg.appId))", 'App-registratie verwijderen')) {
    Remove-MgApplication -ApplicationId $app.Id   # verwijdert ook de service principal en roltoewijzingen
    Write-Host "App-registratie $($app.DisplayName) verwijderd."
}
Disconnect-MgGraph | Out-Null

if ($RemoveLocalCertificate -and $cfg.certificateThumbprint -and $IsWindows -ne $false) {
    $path = "Cert:\CurrentUser\My\$($cfg.certificateThumbprint)"
    if ((Test-Path $path) -and $PSCmdlet.ShouldProcess($path, 'Certificaat verwijderen')) {
        Remove-Item $path
        Write-Host 'Lokaal certificaat verwijderd.'
    }
}
Write-Host "Vergeet niet de app ook uit de prullenbak (Deleted applications) te verwijderen als die direct definitief weg moet."
Write-Host "Fabric gebruikt? Verwijder dan ook de beveiligingsgroep (bijv. 'CIS Audit - Fabric') of haal de service principal eruit."
