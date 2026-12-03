#Requires -Version 7.2
<#
.SYNOPSIS
    Maakt de toestemmingslink (admin consent) voor de interactieve modus: een beheerder van de
    klant geeft daarmee eenmalig toestemming dat "Microsoft Graph Command Line Tools" (de eigen
    PowerShell-app van Microsoft) de leesrechten van de audit mag gebruiken namens een ingelogd account.

.DESCRIPTION
    Nodig omdat een Global Reader zelf geen toestemming mag geven voor beheerrechten zoals
    Policy.Read.All. Er wordt geen app-registratie, certificaat of rol voor een app aangemaakt;
    de rechten gelden alleen als iemand inlogt, en nooit verder dan de rol van dat account.

    De beheerder (Global Administrator, Privileged Role Administrator of Cloud Application
    Administrator) opent de link, logt in en klikt op Accepteren. Daarna stuurt Microsoft de browser
    naar http://localhost, wat een foutpagina ("kan geen verbinding maken") geeft; dat is normaal.
    Staat er admin_consent=True in de adresbalk, dan is de toestemming gegeven. Terugdraaien: Entra > Enterprise-applicaties > Microsoft Graph Command Line Tools >
    Machtigingen > toestemming intrekken.

.EXAMPLE
    ./setup/Get-CisGraphConsentLink.ps1 -TenantDomain contoso.onmicrosoft.com
#>
[CmdletBinding()]
param([Parameter(Mandatory)] [string] $TenantDomain)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot '..' 'collector' 'CisAudit.Common.psm1') -Force

$graphCliAppId = '14d82eec-204b-4c2f-b7e8-296a70dab67e'  # Microsoft Graph Command Line Tools (van Microsoft)
$scopes = @(Get-CisGraphDelegatedScopes | ForEach-Object { "https://graph.microsoft.com/$_" })
$q = @(
    "client_id=$graphCliAppId"
    'scope=' + [uri]::EscapeDataString(($scopes -join ' '))
    'redirect_uri=' + [uri]::EscapeDataString('http://localhost')
    'state=cis-audit'
) -join '&'
$url = "https://login.microsoftonline.com/$TenantDomain/v2.0/adminconsent?$q"
Write-Host 'Stuur deze link naar een Global Administrator van de klant:' -ForegroundColor Cyan
Write-Host $url
Write-Host ''
Write-Host ('Toestemming wordt gevraagd voor: ' + ((Get-CisGraphDelegatedScopes) -join ', '))
$url
