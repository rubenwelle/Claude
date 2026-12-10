# Maakt de terminal-weergaven (img/t*.png) voor de handleiding uit de meldingen van de scripts.
# Gebruik: python3 make_terms.py  (Pillow, DejaVu Sans Mono)
import sys; import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from term import render
O = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'img') + '/'
P = r'PS C:\Audit\claude-main\cis-m365-audit> '
T = 'PowerShell 7'
CMD = r'./Start-CisAudit.ps1 -Interactive -TenantDomain fabrikam.onmicrosoft.com -Customer "Fabrikam BV" -Account audit@fabrikam.onmicrosoft.com'
dots = ('d', '  (…)')

render(O + 't01-starten.png', T, [
    ('w', 'PowerShell 7.4.6'), ('', ''),
    ('cmd', r'PS C:\Users\auditor> cd C:\Audit\claude-main\cis-m365-audit'),
    ('cmd', P + 'Get-ChildItem -Recurse | Unblock-File'),
    ('cmd', P + CMD),
])

mods_missing = [
    ('w', 'Controle PowerShell-modules (voordat er verbinding wordt gemaakt)'),
    ('g', '  [ok]        Microsoft.Graph.Authentication 2.25.0'),
    ('g', '  [ok]        ExchangeOnlineManagement 3.7.1'),
    ('y', '  [verouderd] MicrosoftTeams 6.6.0: versie 7.9 of nieuwer nodig om in te loggen via het browservenster  (Microsoft Teams)'),
    ('r', '  [ontbreekt] Microsoft.Online.SharePoint.PowerShell  (nodig voor SharePoint Online (interactief))'),
    ('', ''),
    ('y', 'Deze opdrachten zijn nodig:'),
    ('w', '  Install-Module MicrosoftTeams -Scope CurrentUser -Repository PSGallery -Force -AllowClobber'),
    ('w', '  Install-Module Microsoft.Online.SharePoint.PowerShell -Scope CurrentUser -Repository PSGallery'),
    ('w', 'Nu installeren (alleen voor jouw gebruikersaccount, uit de PowerShell Gallery)? [J/N]: J'),
    ('w', '  Installeren: MicrosoftTeams ...'),
    ('g', '    [ok] MicrosoftTeams 7.9.0 geïnstalleerd en te laden'),
    ('w', '  Installeren: Microsoft.Online.SharePoint.PowerShell ...'),
    ('g', '    [ok] Microsoft.Online.SharePoint.PowerShell 16.0.25409.12000 geïnstalleerd en te laden'),
    ('g', 'Alle modules zijn geïnstalleerd en gecontroleerd.'),
]
render(O + 't02-modulecontrole.png', T, [('cmd', P + CMD)] + mods_missing)

render(O + 't03-modules-nee.png', T, [('cmd', P + CMD)] + mods_missing[:9] + [
    ('w', 'Nu installeren (alleen voor jouw gebruikersaccount, uit de PowerShell Gallery)? [J/N]: N'),
    ('y', 'Niet geïnstalleerd. Voer de opdrachten hierboven zelf uit en start het script opnieuw.'),
    ('r', 'Exception: Gestopt: niet alle benodigde PowerShell-modules zijn geïnstalleerd (zie hierboven). Los dit handmatig op en start het script opnieuw.'),
])

run = r'C:\Audit\claude-main\cis-m365-audit\runs\fabrikam-bv_20261210-081500'
render(O + 't04-graph.png', T, [
    ('w', 'Controle PowerShell-modules (voordat er verbinding wordt gemaakt)'),
    ('g', '  [ok]        Microsoft.Graph.Authentication 2.25.0'),
    ('g', '  [ok]        ExchangeOnlineManagement 3.7.1'),
    ('g', '  [ok]        MicrosoftTeams 7.9.0'),
    ('g', '  [ok]        Microsoft.Online.SharePoint.PowerShell 16.0.25409.12000'),
    ('', ''),
    ('c', 'Interactieve modus: inloggen met een account van de klant, geen app-registratie. Pre-flight overgeslagen.'),
    ('w', f'CIS-collectie voor Fabrikam BV (fabrikam.onmicrosoft.com) -> {run}'),
    ('w', 'Microsoft Graph'),
    ('c', '  Log in met het account van de klant (er opent een Microsoft-inlogvenster)'),
    ('g', '  [ok]   graph.organization'),
    ('g', '  [ok]   graph.domains'),
    ('g', '  [ok]   graph.users'),
    ('g', '  [ok]   graph.privilegedRoleMembers'),
    dots,
    ('w', 'DNS'),
    ('g', '  [ok]   dns.records'),
    ('w', 'Exchange Online en Security & Compliance (apart proces)'),
    ('c', '  Er opent een apart PowerShell-venster voor Exchange. Log daar in; het venster sluit vanzelf.'),
    ('w', rf'  Voortgang en fouten: {run}\logs\exchange.log (maximaal 15 minuten)'),
])

render(O + 't05-exchange.png', 'CIS-audit: Exchange (fabrikam.onmicrosoft.com)', [
    ('w', 'Exchange Online'),
    ('c', '  Inloggen bij Exchange Online: er opent een browservenster of -tabblad (kijk ook achter andere vensters).'),
    ('g', '  [ok]   exo.organizationConfig'),
    ('g', '  [ok]   exo.transportConfig'),
    ('g', '  [ok]   exo.sharingPolicies'),
    dots,
    ('w', 'Security & Compliance (Purview)'),
    ('c', '  Inloggen bij Security & Compliance: er opent een browservenster of -tabblad.'),
    ('g', '  [ok]   ipps.dlpPolicies'),
    ('g', '  [ok]   ipps.labelPolicies'),
    ('g', '  [ok]   ipps.protectionAlerts'),
])

render(O + 't06-teams.png', 'CIS-audit: Teams (fabrikam.onmicrosoft.com)', [
    ('w', 'Microsoft Teams'),
    ('w', '  MicrosoftTeams-module: versie 7.9.0'),
    ('c', '  Inloggen bij Teams (-DisableWAM): er opent een browservenster of -tabblad. Kies daar audit@fabrikam.onmicrosoft.com.'),
    ('g', '  [ok]   teams.federationConfiguration'),
    ('g', '  [ok]   teams.externalAccessPolicy'),
    ('g', '  [ok]   teams.meetingPolicies'),
    dots,
])

render(O + 't07-sharepoint.png', 'CIS-audit: SharePoint (fabrikam.onmicrosoft.com)', [
    ('w', 'SharePoint Online (interactief)'),
    ('g', '  [ok]   spo.tenant'),
    dots,
])

render(O + 't08-klaar.png', T, [
    dots,
    ('w', 'SharePoint Online (apart proces)'),
    ('c', '  Er opent een apart PowerShell-venster voor SharePoint. Log daar in; het venster sluit vanzelf.'),
    ('w', rf'  Voortgang en fouten: {run}\logs\sharepoint.log (maximaal 15 minuten)'),
    ('w', '  | SharePoint Online (interactief)'),
    ('w', '  | [ok]   spo.tenant'),
    dots,
    ('w', rf'Klaar: 74 datasets opgehaald, 2 mislukt. Runmap: {run}'),
    ('c', rf'Upload-bestand voor de webapp: {run}.zip'),
    ('y', rf"Python met het pakket cisaudit ('python') niet gevonden: de checks worden hier niet uitgevoerd. Upload {run}.zip in de webapp (klant > Audits > Run uploaden)."),
])

SC = ('"Directory.Read.All","User.Read.All","Group.Read.All","Application.Read.All","Domain.Read.All",'
      '"RoleManagement.Read.Directory","RoleManagementPolicy.Read.Directory","RoleEligibilitySchedule.Read.Directory",'
      '"RoleAssignmentSchedule.Read.Directory","Policy.Read.All","Policy.Read.DeviceConfiguration",'
      '"DeviceManagementConfiguration.Read.All","DeviceManagementServiceConfig.Read.All","AccessReview.Read.All",'
      '"AuditLog.Read.All","UserAuthenticationMethod.Read.All","OrgSettings-Forms.Read.All",'
      '"OrgSettings-AppsAndServices.Read.All","OnPremDirectorySynchronization.Read.All"')
render(O + 't09-consent-klant.png', 'PowerShell 7 (Global Administrator van de klant)', [
    ('cmd', r'PS C:\> Install-Module Microsoft.Graph.Authentication -Scope CurrentUser'),
    ('cmd', r'PS C:\> Connect-MgGraph -TenantId fabrikam.onmicrosoft.com -Scopes ' + SC),
    ('d', '  (Microsoft-inlogvenster: inloggen als Global Administrator, vinkje "Namens uw organisatie toestemming geven", Accepteren)'),
    ('cmd', r'PS C:\> (Get-MgContext).Scopes'),
    ('w', 'AccessReview.Read.All'), ('w', 'Application.Read.All'), ('w', 'AuditLog.Read.All'), dots,
    ('cmd', r'PS C:\> Disconnect-MgGraph'),
])

render(O + 't10-app-registratie.png', T, [
    ('cmd', P + './Start-CisAudit.ps1 -ConfigPath ./config/tenants/fabrikam-bv.json'),
    ('w', 'Controle PowerShell-modules (voordat er verbinding wordt gemaakt)'),
    ('g', '  [ok]        Microsoft.Graph.Authentication 2.25.0'),
    ('g', '  [ok]        ExchangeOnlineManagement 3.7.1'),
    ('g', '  [ok]        MicrosoftTeams 7.9.0'),
    ('g', '  [ok]        PnP.PowerShell 2.12.0'),
    ('', ''),
    ('c', 'Pre-flight check voor Fabrikam BV (fabrikam.onmicrosoft.com), app 3f9c…'),
    dots,
    ('g', 'Alles aanwezig. De run kan starten.'),
    ('w', rf'CIS-collectie voor Fabrikam BV (fabrikam.onmicrosoft.com) -> {run}'),
    ('w', 'Microsoft Graph'),
    ('g', '  [ok]   graph.organization'),
    dots,
])
print('ok')
