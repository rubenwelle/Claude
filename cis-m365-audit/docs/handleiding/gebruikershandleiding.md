# Gebruikershandleiding CIS M365 audit-tool

Deze handleiding is voor het auditteam. Je leest hoe je bij een klant de gegevens ophaalt met het PowerShell-script, hoe je die gegevens in de webapp zet en wat je daarna in de webapp doet tot en met de export van de afwijkingen.

De webschermen in deze handleiding zijn echte schermafbeeldingen van de webapp met een fictieve klant (Fabrikam BV). De PowerShell-vensters zijn nagebouwd uit de meldingen die het script echt toont; versienummers, aantallen en paden zijn voorbeelden.

## Overzicht

Een audit gaat in vijf stappen:

1. **Klant voorbereiden:** de klant maakt een auditaccount aan met de juiste rollen en geeft eenmalig toestemming voor de Graph-leesrechten (hoofdstuk 2).
2. **Gegevens ophalen:** je start op je Windows-laptop `Start-CisAudit.ps1` in PowerShell 7 en logt in met het account van de klant. Het script haalt alleen gegevens op en wijzigt niets (hoofdstuk 3).
3. **Uploaden:** je uploadt de zip die het script maakt in de webapp. De webapp voert bij het uploaden alle checks uit en maakt het bewijs (hoofdstuk 5).
4. **Beoordelen:** je geeft per control een eindoordeel; de handmatige controls beoordeel je zelf (hoofdstuk 6).
5. **Exporteren:** je downloadt de export van de afwijkingen met het bewijs. Daar wordt het rapport van gemaakt (hoofdstuk 7).

## 1. Wat je nodig hebt

- Een Windows-laptop met **PowerShell 7.2 of nieuwer** (het programma `pwsh`, niet het blauwe Windows PowerShell 5.1).
- De tool zelf: download de repository als zip (op GitHub: **Code > Download ZIP**) en pak die uit, bijvoorbeeld in `C:\Audit`. De tool staat dan in `C:\Audit\claude-main\cis-m365-audit`. Git is niet nodig. Download bij een nieuwe versie van de tool opnieuw de zip.
- Een account in de webapp (gebruikersnaam en wachtwoord). Een beheerder van de webapp maakt dat aan onder **Gebruikers**.
- Het adres van de webapp. Draait die lokaal in Docker, dan is dat `http://localhost:8001`.
- Een auditaccount van de klant met de rollen uit hoofdstuk 2 (of een app-registratie met certificaat, zie hoofdstuk 4).

Python is niet nodig op de laptop: de checks draaien in de webapp.

## 2. Voorbereiding bij de klant (inloggen met een account van de klant)

In deze werkwijze log je zelf in met een account van de klant: gebruikersnaam, wachtwoord en MFA in het gewone Microsoft-inlogvenster. Er is geen app-registratie of certificaat nodig. De rechten zijn gedelegeerd: de tool kan nooit meer dan het account zelf mag.

Stuur de klant de stappen 2.1 tot en met 2.4 ruim voor de auditdatum.

### 2.1 Auditaccount met rollen

De klant maakt een account voor de auditor aan, bijvoorbeeld `audit@klant.onmicrosoft.com`, met MFA, en kent deze rollen toe:

| Rol | Waarom | Verplicht? |
|---|---|---|
| **Global Reader** | Leest alle instellingen van Entra ID, Exchange, Security & Compliance en Teams. Alleen lezen. | Ja |
| **Security Reader** | Nodig voor de toegangsbeoordelingen (5.3.2 en 5.3.3); Global Reader ziet die niet. Alleen lezen. | Ja |
| **SharePoint Administrator** | De SharePoint-beheeropdrachten (7.2.x en 7.3.x) accepteren Global Reader niet. Dit is geen alleen-lezen-rol; de tool voert alleen Get-opdrachten uit. | Optioneel; zonder deze rol beoordeel je die controls handmatig |

Gebruikt de klant PIM, dan moeten de rollen **actief** zijn tijdens de run (niet alleen "in aanmerking komend").

De PIM-gegevens (5.3.1, 5.3.4 en 5.3.5) zijn er alleen als de tenant een licentie Entra ID P2 of ID Governance heeft. Zonder die licentie meldt de tool dat en beoordeel je die controls zelf.

### 2.2 Eenmalig toestemming geven voor de Graph-leesrechten

Het script logt bij Microsoft Graph in via de eigen PowerShell-app van Microsoft, **Microsoft Graph Command Line Tools**. Een Global Reader mag zelf geen toestemming geven voor beheerrechten zoals `Policy.Read.All`. Daarom geeft een **Global Administrator** van de klant één keer toestemming namens de hele organisatie. Zonder deze stap kan het inloggen wel, maar ontbreken er gegevens.

**Manier A: met Connect-MgGraph (PowerShell).** De Global Administrator voert op een eigen pc in PowerShell 7 uit:

```powershell
Install-Module Microsoft.Graph.Authentication -Scope CurrentUser
Connect-MgGraph -TenantId klant.onmicrosoft.com -Scopes "Directory.Read.All","User.Read.All","Group.Read.All","Application.Read.All","Domain.Read.All","RoleManagement.Read.Directory","RoleManagementPolicy.Read.Directory","RoleEligibilitySchedule.Read.Directory","RoleAssignmentSchedule.Read.Directory","Policy.Read.All","Policy.Read.DeviceConfiguration","DeviceManagementConfiguration.Read.All","DeviceManagementServiceConfig.Read.All","AccessReview.Read.All","AuditLog.Read.All","UserAuthenticationMethod.Read.All","OrgSettings-Forms.Read.All","OrgSettings-AppsAndServices.Read.All","OnPremDirectorySynchronization.Read.All"
```

Er opent een Microsoft-inlogvenster. De beheerder logt in, zet in het toestemmingsscherm het vinkje bij **Namens uw organisatie toestemming geven** (Consent on behalf of your organization) en klikt op **Accepteren**. Daarna kan de sessie gesloten worden met `Disconnect-MgGraph`.

![Toestemming geven met Connect-MgGraph (weergave)](img/t09-consent-klant.png)

**Manier B: met een toestemmingslink.** Maak op je eigen laptop de link en stuur die naar de Global Administrator:

```powershell
./setup/Get-CisGraphConsentLink.ps1 -TenantDomain klant.onmicrosoft.com
```

De beheerder opent de link, logt in en klikt op **Accepteren**. Daarna verschijnt een foutpagina op `http://localhost`; dat is normaal. Staat er `admin_consent=True` in de adresbalk, dan is het gelukt. De link vraagt precies de scopes die de tool gebruikt.

**De scopes.** Alle rechten zijn alleen-lezen:

| Scope | Waarvoor (CIS-controls) |
|---|---|
| Directory.Read.All | Directory-instellingen, groepsinstellingen (1.1.3, 5.1.3.4, 5.2.3.x) |
| User.Read.All | Gebruikers en beheeraccounts (1.1.1, 1.1.4, 1.2.2) |
| Group.Read.All | Microsoft 365-groepen (1.2.1) |
| Application.Read.All | Applicaties (1.3.7) |
| Domain.Read.All | Domeinen en wachtwoordbeleid (1.3.1) |
| RoleManagement.Read.Directory | Beheerrollen en leden (1.1.1, 1.1.4, 5.3.1) |
| RoleManagementPolicy.Read.Directory | PIM-instellingen per rol (5.3.4, 5.3.5) |
| RoleEligibilitySchedule.Read.Directory | PIM-geschikte toewijzingen (5.3.1) |
| RoleAssignmentSchedule.Read.Directory | PIM-actieve toewijzingen (5.3.1) |
| Policy.Read.All | Conditional Access, autorisatie- en authenticatiebeleid (1.3.2, 5.1.x, 5.2.2.x, 5.2.3.x) |
| Policy.Read.DeviceConfiguration | Apparaatregistratie (5.1.4.1 t/m 5.1.4.5) |
| DeviceManagementConfiguration.Read.All | Intune-instellingen (4.1, 4.2) |
| DeviceManagementServiceConfig.Read.All | Intune-inschrijfbeperkingen (4.2) |
| AccessReview.Read.All | Toegangsbeoordelingen (5.3.2, 5.3.3) |
| AuditLog.Read.All | MFA-registratie per gebruiker (5.2.3.4) |
| UserAuthenticationMethod.Read.All | Authenticatiemethoden per gebruiker (5.2.3.4) |
| OrgSettings-Forms.Read.All | Microsoft Forms-instellingen (1.3.5) |
| OrgSettings-AppsAndServices.Read.All | Gebruikerseigen apps en services (1.3.4) |
| OnPremDirectorySynchronization.Read.All | Password hash sync bij hybride omgevingen (5.1.8.1) |

Intrekken kan later via Entra > Enterprise-applicaties > Microsoft Graph Command Line Tools > Machtigingen.

**Klant heeft eerder al toestemming gegeven?** Tot december 2026 vroeg de tool 17 scopes; `OnPremDirectorySynchronization.Read.All` en `RoleAssignmentSchedule.Read.Directory` zijn erbij gekomen. Heeft de Global Administrator alleen voor de oude 17 toestemming gegeven, laat dan eenmalig opnieuw toestemming geven (manier A of B hierboven). Anders meldt het script die twee scopes als ontbrekend.

**Password hash sync (5.1.8.1).** Deze control geldt alleen als de klant accounts synchroniseert vanuit een on-premises Active Directory (hybride); zonder synchronisatie is de uitkomst N.v.t. Bij een hybride tenant laat Microsoft deze instelling met een ingelogd account alleen lezen door een **Global Administrator**. Met Global Reader wordt de dataset overgeslagen en beoordeel je 5.1.8.1 handmatig (Entra ID > Entra Connect > Connect Sync).

### 2.3 Conditional Access

Beleid dat een beheerd of compliant apparaat eist, of alleen inloggen vanaf bepaalde locaties toestaat, kan het inloggen vanaf jouw laptop blokkeren. Laat de klant het auditaccount daarvoor zo nodig uitzonderen of een toegestane locatie gebruiken.

### 2.4 Wat niet wordt opgehaald

- **Fabric / Power BI (9.1.x)** wordt in deze werkwijze niet opgehaald; die controls beoordeel je handmatig.
- **SharePoint** werkt alleen op Windows en alleen met de rol SharePoint Administrator.
- **SharePoint-instellingen via Graph** (1.3.2, 7.2.1, 7.2.3, 7.2.5 en 7.2.6): de scope daarvoor wordt niet gevraagd, dus die controls beoordeel je handmatig.

## 3. Het script starten

### 3.1 Map openen en bestanden vrijgeven

Open **PowerShell 7** (Start > "PowerShell 7" of `pwsh`) en ga naar de map van de tool. Windows markeert bestanden uit een gedownloade zip als "van internet", waardoor PowerShell de scripts kan blokkeren. Geef ze één keer vrij na het uitpakken:

```powershell
cd C:\Audit\claude-main\cis-m365-audit
Get-ChildItem -Recurse | Unblock-File
```

### 3.2 Starten

```powershell
./Start-CisAudit.ps1 -Interactive -TenantDomain klant.onmicrosoft.com -Customer "Klant BV" -Account audit@klant.onmicrosoft.com
```

| Parameter | Betekenis |
|---|---|
| `-Interactive` | Inloggen met een account van de klant (geen app-registratie) |
| `-TenantDomain` | Het `.onmicrosoft.com`-domein van de klant |
| `-Customer` | Naam van de klant; wordt ook de naam van de runmap |
| `-Account` | Het auditaccount van de klant |
| `-SkipSharePoint`, `-SkipTeams`, `-SkipExchange`, `-SkipCompliance` | Onderdeel overslaan (bijv. als de klant geen SharePoint Administrator geeft) |

![Starten van het script (weergave)](img/t01-starten.png)

### 3.3 Modulecontrole

Voordat er iets wordt opgehaald, controleert het script of de benodigde PowerShell-modules er zijn:

- Microsoft.Graph.Authentication (Microsoft Graph)
- ExchangeOnlineManagement (Exchange Online en Security & Compliance)
- MicrosoftTeams, versie 7.9 of nieuwer (Teams)
- Microsoft.Online.SharePoint.PowerShell (SharePoint, alleen op Windows)

Ontbreekt er een of is hij te oud, dan toont het script de `Install-Module`-opdrachten en vraagt het **Nu installeren ... [J/N]**. Kies **J**: de modules worden alleen voor jouw gebruikersaccount geïnstalleerd en daarna gecontroleerd. Kies je **N**, dan stopt het script en voer je de getoonde opdrachten zelf uit.

![Modulecontrole met installatie na bevestiging (weergave)](img/t02-modulecontrole.png)

Lukt een installatie niet, dan stopt het script met de opdracht die je zelf moet uitvoeren, bijvoorbeeld in een nieuw pwsh-venster.

### 3.4 Inloggen bij Microsoft Graph

Na de modulecontrole meldt het script **Interactieve modus** en opent het een Microsoft-inlogvenster. Log in met het **auditaccount van de klant** en doe de MFA. Daarna haalt het script de Entra ID-, Intune- en beleidsgegevens op; elke regel `[ok]` is een opgehaalde dataset. Daarna volgt DNS (SPF, DMARC).

![Inloggen bij Graph en ophalen (weergave)](img/t04-graph.png)

Zie je `[let op] geen toestemming voor: ...`, dan is stap 2.2 bij de klant niet (volledig) gedaan. De run gaat door, maar de controls die die scopes nodig hebben krijgen de status "Fout bij ophalen".

### 3.5 Aparte vensters voor Exchange, Teams en SharePoint

Exchange (met Security & Compliance), Teams en SharePoint draaien elk in een **eigen PowerShell-venster**, omdat hun modules niet samen in één proces passen. Het hoofdvenster meldt steeds:

> Er opent een apart PowerShell-venster voor Exchange. Log daar in; het venster sluit vanzelf.

Per venster:

1. Er verschijnt een Microsoft-aanmelding. Bij Exchange, Security & Compliance en Teams is dat een **browservenster of -tabblad** (de tool gebruikt daar `-DisableWAM`, zodat de Windows-aanmeldbroker niet vastloopt); bij SharePoint het aanmeldvenster van de SharePoint-module. Kijk ook achter andere vensters.
2. Kies daar het **auditaccount van de klant**. MFA hoeft meestal niet opnieuw. Exchange en Security & Compliance maken elk een eigen verbinding, dus in dat venster kan twee keer om een aanmelding gevraagd worden.
3. Het venster haalt de gegevens op en **sluit vanzelf**. Sluit het niet zelf.

![Exchange en Security & Compliance in een eigen venster (weergave)](img/t05-exchange.png)

![Teams in een eigen venster (weergave)](img/t06-teams.png)

![SharePoint in een eigen venster (weergave)](img/t07-sharepoint.png)

Elk venster mag maximaal 15 minuten duren. Blijft het hangen (bijvoorbeeld op het inloggen), dan stopt het hoofdscript dat onderdeel en gaat verder; de fout staat in `runs\<run>\logs\<onderdeel>.log`.

### 3.6 Einde van de run: de zip

Aan het eind meldt het script hoeveel datasets zijn opgehaald en waar de **zip** staat:

![Einde van de run met het uploadbestand (weergave)](img/t08-klaar.png)

- De zip staat naast de runmap: `runs\<klant>_<datum>-<tijd>.zip`. Die upload je in de webapp (hoofdstuk 5).
- De gele melding "Python met het pakket cisaudit niet gevonden" is normaal: de checks worden in de webapp uitgevoerd.
- Een aantal mislukte datasets is niet erg: in de webapp zie je precies welke onderdelen ontbreken, en die controls beoordeel je handmatig.

## 4. Alternatief: app-registratie met certificaat

Wil de klant liever een eigen app-registratie (alleen-lezen-applicatierechten met een certificaat op jouw laptop), dan regel je dat eenmalig per klant volgens de README (`setup/New-CisAuditCertificate.ps1`, de klanthandleiding en `setup/New-CisTenantConfig.ps1`). Starten gaat dan met de tenantconfiguratie:

```powershell
./Start-CisAudit.ps1 -ConfigPath ./config/tenants/klant-bv.json
```

Je hoeft dan niet in te loggen. Vooraf draait automatisch een **pre-flight** die controleert of alle rechten, de toestemming, de rol en het certificaat in orde zijn; ontbreekt er iets, dan stopt het script. De modulecontrole werkt hetzelfde (met PnP.PowerShell voor SharePoint). Ook hier maakt het script een zip die je uploadt zoals in hoofdstuk 5.

![Start met app-registratie en pre-flight (weergave)](img/t10-app-registratie.png)

## 5. De gegevens in de webapp zetten

### 5.1 Inloggen

Open de webapp (lokaal `http://localhost:8001`) en log in met je gebruikersnaam en wachtwoord.

![Inlogscherm](img/01-login.png)

### 5.2 Klant aanmaken (eenmalig per klant)

Op de startpagina **Klanten** zie je alle klanten met hun laatste audit, score en voortgang van de beoordeling.

![Klantenoverzicht](img/02-klanten.png)

Bestaat de klant nog niet, klik dan op **Nieuwe klant**:

- **Naam klant** en **Tenantdomein** (het domein dat eindigt op `.onmicrosoft.com`).
- **Tenant-ID**: laat leeg, dan zoekt de webapp hem zelf op. Lukt dat niet, vul hem dan in.
- **Niveaus** (L1, L2) en **Licentieprofiel** (E5 of E3).
- **Fabric / Power BI** alleen aanvinken als dat met de klant is afgesproken.
- Contactpersoon en notities zijn optioneel.

![Nieuwe klant aanmaken](img/03-nieuwe-klant.png)

### 5.3 De run uploaden

Open de klant. Onder **Audits** staat het blok **Zonder enterprise app: run uploaden die je met een account van de klant hebt opgehaald**. Klik op **Bestand kiezen**, kies de zip uit hoofdstuk 3.6 en klik op **Run uploaden**.

![Klantpagina met het uploadblok](img/04-klant.png)

![Zip gekozen, klaar om te uploaden](img/05-upload.png)

De melding bovenaan dat de app-registratie (CIS_APP_ID) niet is ingesteld kun je negeren als jullie alleen met een account van de klant werken: uploaden werkt gewoon.

Bij het uploaden:

- controleert de webapp of de run van de **tenant van deze klant** is. Zo niet, dan krijg je een melding en wordt er niets opgeslagen;
- worden **alle checks uitgevoerd** en worden het bewijs (JSON en terminal-screenshot per control) en het manifest met SHA-256-hashes gemaakt;
- kom je direct op de pagina van de audit.

Is er een nieuwe versie van de tool, dan upload je dezelfde zip opnieuw om de checks met de nieuwe versie uit te voeren. Er komt dan een nieuwe audit bij.

## 6. Beoordelen in de webapp

### 6.1 De auditpagina

![Auditpagina direct na het uploaden](img/06-audit.png)

Bovenaan staan de tegels:

| Tegel | Betekenis |
|---|---|
| score | Aandeel 'voldoet' van alle controls met een automatische uitkomst voldoet of voldoet niet |
| voldoet / voldoet niet | Automatische uitkomst van de checks |
| handmatig | Controls die niet via een API te toetsen zijn; die beoordeel je zelf |
| gegevens ontbreken | Controls waarvan de gegevens niet zijn opgehaald (status "Fout bij ophalen") |
| beoordeeld | Hoeveel controls al een eindoordeel hebben |

Is er een eerdere audit van dezelfde klant, dan staat er ook een tegel met het aantal verbeteringen (▲) en verslechteringen (▼), en een pijltje bij de controls die veranderd zijn.

Onder **... onderdeel/onderdelen niet opgehaald** staat welke datasets ontbreken en waarom:

![Niet opgehaalde onderdelen](img/07-niet-opgehaald.png)

### 6.2 Filteren

Met de filters kies je status, onderdeel (hoofdstuk), risico, **alleen nog te beoordelen**, of zoek je op id of titel. Klik op **Filter**; **Wissen** zet alles terug.

![Filters](img/08-filters.png)

### 6.3 Een bevinding openen

Klik op een control om hem te openen. Je ziet:

- de waarneming (vetgedrukt) en de Engelse CIS-titel;
- **Verwacht**: de norm; **Aangetroffen**: wat er in de tenant is gevonden;
- **Waarom** en **Advies**;
- **Screenshot**: het bewijs als PowerShell-venster, met het commando, de uitvoer, de tenant en het tijdstip;
- de links naar het bewijsbestand (JSON met SHA-256) en de ruwe gegevens;
- het beoordelingsformulier.

![Een automatisch getoetste control die niet voldoet, met bewijs](img/09-bevinding-fail.png)

Vul in:

- **Eindoordeel**: Voldoet, Deels, Voldoet niet of N.v.t. Rechts staat het voorstel van de tool.
- **Risico**: laat op "automatisch" (het risico uit de catalogus) of kies Hoog, Midden, Laag of "-".
- **Toelichting**: je eigen notitie. Die komt in de export als **werknotitie** en wordt niet letterlijk in het rapport overgenomen.

Klik op **Opslaan**. Je naam komt bij de beoordeling te staan.

### 6.4 Snel beoordelen: de voorstellen overnemen

Je hoeft niet iedere automatische uitkomst los te openen. Boven de lijst staan twee knoppen:

- **Voorstel overnemen voor alle 'Voldoet' en 'N.v.t.'**
- **Alle 'Voldoet niet' goedkeuren** (met het risico uit de catalogus)

Beide vragen eerst om bevestiging en zetten de beoordeling op jouw naam, met de toelichting "Automatisch resultaat overgenomen". Ze raken alleen controls die nog open staan. Heb je eerst een onderdeel gekozen in het filter, dan gelden ze alleen voor dat onderdeel (de knoppen tonen dan "in onderdeel ..."). **Handmatige controls en controls met ontbrekende gegevens blijven altijd open**: die beoordeel je zelf.

![Na het overnemen van de voorstellen: 106 van 160 beoordeeld](img/13-na-bulk.png)

Kijk de automatische uitkomsten wel even door: je kunt een overgenomen oordeel altijd nog aanpassen door de control te openen en opnieuw op te slaan.

### 6.5 Handmatige controls

Filter op status **Handmatig** en vink **alleen nog te beoordelen** aan. Open iedere control: onder **Handmatig controleren** staat wat je in welk beheerportaal moet nakijken of bij de klant moet navragen. Vul daarna eindoordeel, risico en toelichting in en sla op.

![Handmatige controls die nog open staan](img/10-filter-handmatig.png)

![Een handmatige control beoordelen](img/11-handmatig-beoordelen.png)

De webapp heeft geen knop om eigen screenshots toe te voegen. Leg in de toelichting vast wat je hebt gezien en bewaar je eigen schermafbeeldingen bij het auditdossier.

### 6.6 Controls met "Fout bij ophalen"

Bij deze controls zijn de gegevens niet opgehaald, bijvoorbeeld omdat een scope, een rol of een licentie ontbrak. De waarneming zegt welke dataset ontbreekt, en onder **Handmatig controleren** staat hoe je het zelf nakijkt. Beoordeel ze zoals de handmatige controls.

![Een control waarvan de gegevens ontbreken](img/12-fout-bij-ophalen.png)

## 7. Export afwijkingen

Zijn **alle** controls beoordeeld (de tegel toont bijvoorbeeld 160/160), dan wordt de knop **Export afwijkingen** rechtsboven actief. Zolang er nog controls open staan is hij grijs; als je erop wijst zie je hoeveel er nog te beoordelen zijn.

![Alles beoordeeld: de exportknop is actief](img/14-alles-beoordeeld.png)

Klik op **Export afwijkingen**. Je browser downloadt `Export_<klant>_<datum>.zip`. Eerdere exports staan op de auditpagina onder **Exports** en kun je daar opnieuw downloaden.

![Eerdere exports op de auditpagina](img/16-exports-link.png)

De export bevat alleen de controls die niet voldoen (jouw eindoordeel **Voldoet niet** of **Deels**):

| Bestand | Inhoud |
|---|---|
| `LEESMIJ.md` | Wat er in de export zit, met een voorstel voor de opdracht aan Claude om er een rapportopzet van te maken |
| `afwijkingen.md` | Leesbaar overzicht per hoofdstuk: per control oordeel, risico, waarneming, norm, opgehaalde waarde, advies en jouw werknotitie |
| `afwijkingen.json` | Hetzelfde, gestructureerd |
| `bewijs/` | Per control het bewijsbestand (`.json`) en de terminal-screenshot (`.png`) |
| `raw/` | De ruwe gegevens uit de tenant die de checks gebruikten |
| `SHA256SUMS` | Hash van ieder bestand in de export |

Van deze export wordt het rapport gemaakt, met de prompt uit `LEESMIJ.md` in het Claude-project voor de rapportage. De webapp maakt zelf geen rapport. Beoordelen blijft na de export mogelijk; pas je iets aan, maak dan een nieuwe export.

## 8. Bewijs controleren

Met **Bewijs controleren** (rechtsboven op de auditpagina) controleert de webapp of alle bestanden van de run nog overeenkomen met het manifest (SHA-256). Doe dit bijvoorbeeld voordat je het dossier archiveert.

![Bewijs controleren](img/17-bewijs-controleren.png)

## 9. Na de audit

Vraag de klant om:

- de rollen van het auditaccount weg te halen of het account te blokkeren;
- eventueel de toestemming voor Microsoft Graph Command Line Tools in te trekken (Entra > Enterprise-applicaties > Microsoft Graph Command Line Tools > Machtigingen). Zonder ingelogd account doet die toestemming niets, dus hij mag ook blijven staan.

Bij een app-registratie vraag je de klant de enterprise app te verwijderen en klik je op de klantpagina onder **Na de audit** op **Toegang is ingetrokken**.

## 10. Problemen oplossen

| Wat je ziet | Wat je doet |
|---|---|
| Het script start niet: "is not digitally signed" of "cannot be loaded" | Voer in de map van de tool `Get-ChildItem -Recurse \| Unblock-File` uit (3.1) |
| `#Requires -Version 7.2` / script weigert te starten | Je zit in Windows PowerShell 5.1; open PowerShell 7 (`pwsh`) |
| `Gestopt: niet alle benodigde PowerShell-modules zijn geïnstalleerd` | Voer de getoonde `Install-Module`-opdrachten uit en start opnieuw (3.3) |
| `[let op] geen toestemming voor: ...` | De Global Administrator van de klant moet stap 2.2 (nog eens) doen |
| `Ingelogd in tenant ..., maar de configuratie verwacht ...` | Je bent met een verkeerd account ingelogd; log in met het auditaccount van de klant |
| Een apart venster blijft hangen of er verschijnt geen inlogscherm | Kijk achter andere vensters naar een browsertabblad. Na 15 minuten stopt het onderdeel vanzelf; zie `runs\<run>\logs\` |
| `[let op] MicrosoftTeams ... kent -DisableWAM niet` | `Install-Module MicrosoftTeams -Scope CurrentUser -Force -AllowClobber` |
| `[let op] ExchangeOnlineManagement ... kent -DisableWAM niet` | `Update-Module ExchangeOnlineManagement` |
| `[fout] verbinden met SharePoint Online` | Controleer of het account SharePoint Administrator is; anders die controls handmatig beoordelen |
| Upload: "Deze run is van tenant ..., niet van ..." | Je uploadt de zip bij de verkeerde klant, of de tenant-ID van de klant klopt niet |
| Upload: "Dit is geen zip-bestand" of "run.json ontbreekt" | Upload de `.zip` die naast de runmap staat, niet de map zelf of een andere zip |
| Knop **Export afwijkingen** is grijs | Er zijn nog controls open: filter op **alleen nog te beoordelen** |
