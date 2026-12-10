# Audit zonder enterprise app: inloggen met een account van de klant

Naast de standaardmanier (een app-registratie met certificaat in de tenant van de klant) kun je
een audit ook draaien door zelf in te loggen met een **account van de klant**: gebruikersnaam,
wachtwoord en MFA, in het gewone Microsoft-inlogvenster. Er is dan geen eigen app-registratie,
geen certificaat en geen rol op een service principal nodig.

De app-registratie blijft de standaard. Deze modus is bedoeld voor klanten die geen app willen
toelaten, of voor een snelle eenmalige audit.

## Hoe het werkt

De collector logt per dienst in via de **eigen PowerShell-apps van Microsoft**:

| Dienst | Module | App van Microsoft |
|---|---|---|
| Microsoft Graph (Entra, Intune, beleid) | Microsoft.Graph.Authentication | Microsoft Graph Command Line Tools |
| Exchange Online, Security & Compliance | ExchangeOnlineManagement | Exchange Online PowerShell |
| Teams | MicrosoftTeams | Microsoft Teams PowerShell |
| SharePoint / OneDrive | Microsoft.Online.SharePoint.PowerShell (alleen Windows) | SharePoint Online Management Shell |

De rechten zijn **gedelegeerd**: de tool kan nooit meer dan het account zelf mag. Met de rol
Global Reader is alles dus alleen-lezen, ook als een scope ruimer klinkt.

Exchange (met Security & Compliance), Teams en SharePoint draaien elk in een eigen PowerShell-proces, omdat de modules verschillende
versies van de Microsoft-aanmeldbibliotheek (MSAL) meebrengen die niet samen in één proces passen.
Exchange en Security & Compliance loggen in via een browservenster in plaats van de Windows-
aanmeldbroker (WAM), die in sommige terminals vastloopt. Daarvoor is ExchangeOnlineManagement met de parameter
`-DisableWAM` nodig; de collector waarschuwt als je versie die niet kent (`Update-Module ExchangeOnlineManagement`).
Teams (MicrosoftTeams 7.9 en nieuwer) krijgt ook `-DisableWAM` en logt dus via de browser in.

Je krijgt een paar keer een inlogvenster (per dienst één). MFA hoef je meestal maar één keer te
doen, omdat de browser of Windows de aanmelding onthoudt. Er wordt geen wachtwoord opgeslagen;
de modules houden alleen tokens in het geheugen van de PowerShell-sessie.

## Wat de klant moet regelen

1. **Een account voor de auditor** in de tenant van de klant (bijv. `audit@klant.onmicrosoft.com`)
   met MFA, en de rol **Global Reader**. Bij PIM: actief maken vóór de run.
   Voor de toegangsbeoordelingen (5.3.2, 5.3.3) is Global Reader niet genoeg: Microsoft laat
   beoordelingen van Entra-rollen alleen zien aan o.a. **Security Reader** (ook alleen-lezen).
   Zonder die rol geeft `graph.accessReviews` "Forbidden" en worden die controls handmatig.
   De PIM-gegevens (5.3.1, 5.3.4, 5.3.5) vereisen een tenant met **Entra ID P2** of ID Governance;
   zonder die licentie antwoordt Graph met "Bad Request" en worden die controls handmatig.
2. **Voor SharePoint (7.2.x, 7.3.x)** ook de rol **SharePoint Administrator**. De SharePoint-
   beheercmdlets accepteren Global Reader niet. Dit is geen alleen-lezen-rol; de tool voert
   alleen Get-cmdlets uit. Wil de klant dat niet, dan worden die controls handmatig.
3. **Eenmalig toestemming voor Microsoft Graph Command Line Tools** door een Global
   Administrator. Een Global Reader mag zelf geen toestemming geven voor beheerrechten zoals
   `Policy.Read.All`. Maak de link met:

   ```powershell
   ./setup/Get-CisGraphConsentLink.ps1 -TenantDomain klant.onmicrosoft.com
   ```

   De beheerder opent de link, logt in en klikt op Accepteren. Daarna komt een foutpagina op
   `http://localhost`; dat is normaal. Staat er `admin_consent=True` in de adresbalk, dan is het
   gelukt. Zonder deze stap kan het inloggen wel, maar ontbreken er Graph-gegevens (de collector
   meldt welke scopes ontbreken, en ze staan in `collection-log.json` bij `auth.interactive`).
   Intrekken: Entra > Enterprise-applicaties > Microsoft Graph Command Line Tools > Machtigingen.
4. **Conditional Access**: beleid dat een beheerd of compliant apparaat eist, of alleen inloggen
   vanaf bepaalde locaties toestaat, kan het inloggen vanaf jouw pc blokkeren. Laat de klant
   het auditaccount daarvoor zo nodig uitzonderen of een toegestane locatie gebruiken.

Fabric/Power BI (9.1.x) wordt in deze modus niet opgehaald; beoordeel die controls handmatig.

## Gevraagde Graph-scopes

Precies deze 19 gedelegeerde scopes worden gevraagd (lijst `interactive.graphScopes` in
`setup/permissions.json`, ook gebruikt voor de toestemmingslink):

RoleManagement.Read.Directory, RoleManagementPolicy.Read.Directory, RoleEligibilitySchedule.Read.Directory,
User.Read.All, Group.Read.All, Directory.Read.All, Domain.Read.All, Application.Read.All, Policy.Read.All,
Policy.Read.DeviceConfiguration, DeviceManagementConfiguration.Read.All, DeviceManagementServiceConfig.Read.All,
AccessReview.Read.All, AuditLog.Read.All, UserAuthenticationMethod.Read.All, OrgSettings-Forms.Read.All,
OrgSettings-AppsAndServices.Read.All, OnPremDirectorySynchronization.Read.All, RoleAssignmentSchedule.Read.Directory

De laatste twee zijn op 2026-12-10 toegevoegd (CIS v7: 5.1.8.1 en 5.3.1). Heeft de beheerder van de klant
eerder toestemming gegeven voor de 17 oude scopes, laat dan eenmalig opnieuw toestemming geven met de link
van `setup/Get-CisGraphConsentLink.ps1`; anders meldt de collector die twee als ontbrekend.

Gevolgen:

- SharePointTenantSettings.Read.All zit er niet in. Daardoor krijgen 1.3.2 (idle session timeout), 7.2.1,
  7.2.3, 7.2.5 en 7.2.6 (SharePoint via Graph) geen data; die worden handmatig beoordeeld.
- 5.1.8.1 (password hash sync) geldt alleen bij hybride identiteit; zonder directorysynchronisatie is de
  uitkomst N.v.t. Bij een hybride tenant leest Microsoft `directory/onPremisesSynchronization` gedelegeerd
  alleen voor een account met de rol **Global Administrator**. Met Global Reader volgt "Forbidden"; de
  collector markeert de dataset dan als overgeslagen en 5.1.8.1 wordt handmatig (CIS-UI: Entra ID >
  Entra Connect > Connect Sync, zichtbaar voor Global Administrator of Hybrid Identity Administrator).


## Uitvoeren (Windows aanbevolen)

Eenmalig de modules installeren (PowerShell 7):

```powershell
Install-Module Microsoft.Graph.Authentication, ExchangeOnlineManagement, MicrosoftTeams, Microsoft.Online.SharePoint.PowerShell -Scope CurrentUser
```

Vergeten? `Start-CisAudit.ps1` controleert bij de start, nog vóór het inloggen bij Graph, of alle modules er zijn
(en of MicrosoftTeams minstens 7.9 is). Ontbreekt er een, dan toont het de `Install-Module`-opdrachten en vraagt het
of ze nu geïnstalleerd mogen worden. Daarna wordt elke module opnieuw gezocht en geladen; lukt dat niet, dan stopt
het script met de opdracht die je handmatig moet uitvoeren.

Daarna per klant:

```powershell
./Start-CisAudit.ps1 -Interactive -TenantDomain klant.onmicrosoft.com -Customer "Klant BV" -Account audit@klant.onmicrosoft.com
```

Of met een tenantconfiguratie (handig als je dezelfde klant vaker doet):

```powershell
./setup/New-CisTenantConfig.ps1 -Customer "Klant BV" -TenantDomain klant.onmicrosoft.com -Interactive -Account audit@klant.onmicrosoft.com
./Start-CisAudit.ps1 -ConfigPath ./config/tenants/klant-bv.json
```

Na afloop staan in `runs/` de runmap en een **zip** met de ruwe gegevens. Is Python aanwezig, dan
worden de checks meteen uitgevoerd en staat `review/beoordeling.xlsx` klaar. Anders (of als je
liever in de webapp werkt): upload de zip in de webapp bij de klant, onder **Audits > Zonder
enterprise app: run uploaden**. De webapp controleert of de run bij de tenant van de klant hoort en
maakt de checks, het bewijs en de screenshots opnieuw.

Op Linux werken Graph, Exchange, Security & Compliance en Teams ook (er opent een browser), maar
SharePoint niet: daarvoor bestaat de Microsoft-module alleen voor Windows. Die controls worden
dan handmatig.

## In het rapport

Onder "Toegang" staat het account waarmee is ingelogd en dat de toegang gedelegeerd was, met MFA.
Bij een app-run staat daar de app-ID.

## Na de audit

Haal de rollen van het auditaccount weg of blokkeer het account. De toestemming voor Microsoft
Graph Command Line Tools mag blijven staan (zonder ingelogd account doet die niets), maar kan ook
worden ingetrokken.
