# CIS Microsoft 365 audit (geautomatiseerd)

Eén run per tenant die de CIS Microsoft 365 Foundations-checks uitvoert, het
bewijs vastlegt met hashes, de auditor laat beoordelen en daarna een Word-rapport
met Excel-bijlage maakt.

```
 Toegang            Ophalen                 Toetsen + bewijs          Beoordelen              Rapport
 ───────────        ─────────────           ─────────────────         ──────────────          ─────────────
 app-registratie →  PowerShell-collector →  Python: checks per    →   auditor vult       →    Word + Excel
 read-only, cert    (Graph, EXO, Teams,      control, bewijs per       beoordeling.xlsx in     (CONCEPT tot alles
                    DNS) → raw/*.json        control + SHA-256         → review-import         beoordeeld is)
```

## Webapp

Naast de opdrachtregel is er een webapp (map `webapp/`) die op één Linux-VM draait met Docker
Compose: klanten aanmaken, de klant toestemming laten geven via een link (één app-registratie voor
alle klanten), toegang controleren, audits starten, bevindingen per klant en per onderdeel bekijken,
beoordelen in de browser en een export van de afwijkingen met bewijs downloaden. Inloggen met gebruikersnaam en
wachtwoord, en optioneel met Microsoft (Entra ID SSO).

Installatie en werkwijze: [`docs/webapp-installatie.md`](docs/webapp-installatie.md).
Lokaal testen met Docker, ook zonder tenant (met voorbeelddata):
[`docs/webapp-lokaal-testen.md`](docs/webapp-lokaal-testen.md).
Lokaal uitproberen (zonder PowerShell kun je wel klanten aanmaken en bestaande runs bekijken):

```bash
pip install -e ".[web,dev]"
python -m webapp create-user ruben --admin --name "Ruben"
CIS_APP_ID=<app-id> python -m webapp serve      # http://localhost:8000
python -m webapp worker                          # in een tweede terminal, voor audits
```

## Gebruikershandleiding

Voor het auditteam: [`docs/handleiding/gebruikershandleiding.md`](docs/handleiding/gebruikershandleiding.md)
(script starten, run uploaden in de webapp, beoordelen en exporteren, met schermafbeeldingen). Word-versie maken:
`node docs/handleiding/build-docx.js` (npm-pakket `docx`).

## Inhoud

| Map / bestand | Wat |
|---|---|
| `setup/permissions.json` | De enige bron van alle rechten die de app nodig heeft (per recht: waarvoor, alleen-lezen ja/nee) |
| `docs/klant-handleiding-app-registratie.md` | Stappenplan voor de klant om de app zelf aan te maken |
| `setup/New-CisAuditCertificate.ps1` | Maakt het certificaat op de auditlaptop en exporteert de `.cer` voor de klant |
| `setup/New-CisTenantConfig.ps1` | Schrijft de tenantconfiguratie met de ID's die de klant terugstuurt |
| `setup/Test-CisAuditAccess.ps1` | Pre-flight: controleert rechten, admin consent, rol en certificaat vóór een run |
| `setup/New-CisAuditApp.ps1` | Alternatief: maakt de app-registratie met een script (samen met een beheerder van de klant) |
| `setup/Remove-CisAuditApp.ps1` | Trekt de toegang na de audit weer in |
| `webapp/` | Webapp (FastAPI) en worker; `deploy/` bevat Docker Compose, Caddy en installatiescripts |
| `setup/New-CisAuditMultiTenantApp.ps1` | Maakt de ene app-registratie voor de webapp (en optioneel de SSO-app) in jullie eigen tenant |
| `setup/Install-CisAuditApp-Windows.ps1` | Zelfde multi-tenant app, vanaf Windows (PS 5.1/7): installeert modules, kan zelf een certificaat maken, schrijft consent-link en klantinstructie ([docs](docs/app-registratie-windows.md)) |
| `catalog/parameters.yaml` | Instelbare normen en drempels (bijlagetypen, levensduur, Fabric-instellingen) |
| `collector/Invoke-CisCollection.ps1` | Haalt de configuratie op en schrijft `raw/<dataset>.json` per onderdeel |
| `Start-CisAudit.ps1` | Alles in één keer: ophalen, toetsen, beoordelingsbestand klaarzetten |
| `catalog/controls.yaml` | De controls: niveau, licentie, risico, waarom, advies, handmatige instructie |
| `cisaudit/checks/` | De checklogica per CIS-sectie (één functie per control) |
| `cisaudit/` | Evaluatie, bewijs/manifest, beoordeling en rapportage |
| `tests/` | Tests met een fictieve tenant (Contoso), zonder echte tenant te draaien |

## Werkwijze per audit

### 1. Toegang regelen (eenmalig per klant)

De klant maakt zelf een app-registratie aan, met de rechten uit
`setup/permissions.json` en een certificaat van de auditor
(stappenplan: [`docs/klant-handleiding-app-registratie.md`](docs/klant-handleiding-app-registratie.md)).
Een client secret werkt niet: Exchange Online, Security & Compliance, Teams en
SharePoint staan app-only toegang alleen met een certificaat toe.

```powershell
Install-Module Microsoft.Graph.Authentication, Microsoft.Graph.Applications, ExchangeOnlineManagement, MicrosoftTeams, PnP.PowerShell -Scope CurrentUser

# a. certificaat maken (privésleutel blijft op de auditlaptop, niet exporteerbaar)
./setup/New-CisAuditCertificate.ps1 -Customer "Contoso BV"      # -> out/contoso-bv.cer

# b. stuur de klant out/contoso-bv.cer + de klanthandleiding;
#    de klant stuurt tenant-ID, client-ID en het .onmicrosoft.com-domein terug

# c. tenantconfiguratie vastleggen (-Fabric alleen als 9.1.x is afgesproken)
./setup/New-CisTenantConfig.ps1 -Customer "Contoso BV" -TenantId <tenant-id> `
    -TenantDomain contoso.onmicrosoft.com -AppId <client-id> -CertificateThumbprint <thumbprint>

# d. pre-flight: zijn alle rechten, consent, rol en certificaat in orde?
./setup/Test-CisAuditAccess.ps1 -ConfigPath ./config/tenants/contoso-bv.json
```

De pre-flight wijzigt niets. Hij haalt per dienst een token op en vergelijkt de
rechten daarin met `permissions.json` (een recht staat alleen in het token als het
is toegevoegd én admin consent heeft). Daarna controleert hij de rol Global Reader,
doet per dienst één leesopdracht en meldt per onderdeel OK / ONTBREEKT /
WAARSCHUWING, met de controls die geraakt worden. `Start-CisAudit.ps1` draait hem
automatisch vooraf en stopt als er iets ontbreekt (`-SkipPreflight` om toch te draaien).

Rechten van de app (volledige lijst met toelichting in `setup/permissions.json`):

- **Microsoft Graph:** 18 applicatierechten, allemaal alleen lezen (o.a.
  `Directory.Read.All`, `Policy.Read.All`, en leesrechten voor PIM, access reviews,
  Intune en de instellingen in het beheercentrum).
- **Exchange Online:** `Exchange.ManageAsApp`, begrensd door de Entra-rol **Global Reader**.
- **SharePoint:** `Sites.FullControl.All`. Dit is het enige recht dat niet
  alleen-lezen is: Microsoft heeft geen alleen-lezen-variant waarmee een app de
  SharePoint-tenantinstellingen kan lezen. De collector voert alleen Get-cmdlets uit.
  Wil de klant dit recht niet geven, draai dan met `-SkipSharePoint` en beoordeel
  7.2.2, 7.2.4, 7.2.7-7.2.11 en 7.3.1 handmatig.
- **Entra-rol:** Global Reader (Exchange, Teams, Security & Compliance).
- **Fabric (optioneel per klant):** geen API-rechten, maar de app in een
  beveiligingsgroep die in het Fabric admin portal toegang krijgt tot de
  alleen-lezen-admin-API's. Zet daarvoor `"fabric": true` in de tenantconfiguratie.
  Anders krijgen 9.1.x de status ERROR met de melding dat Fabric niet is
  ingeschakeld, en beoordeelt de auditor ze handmatig.

Alternatief: samen met een beheerder van de klant
`./setup/New-CisAuditApp.ps1 -TenantId contoso.onmicrosoft.com -Customer "Contoso BV" -CreateSelfSignedCertificate`.
Dat maakt dezelfde app met dezelfde rechten en schrijft de tenantconfiguratie.

Na de audit (aanbevolen, staat ook in de klanthandleiding):

```powershell
./setup/Remove-CisAuditApp.ps1 -ConfigPath ./config/tenants/contoso-bv.json -RemoveLocalCertificate
```

**Zonder enterprise app:** de auditor kan ook zelf inloggen met een account van de klant
(gebruikersnaam, wachtwoord en MFA in het gewone Microsoft-inlogvenster, rol Global Reader).
Dan is er geen app-registratie of certificaat nodig:
`./Start-CisAudit.ps1 -Interactive -TenantDomain klant.onmicrosoft.com -Customer "Klant BV"`.
De zip die daarbij ontstaat kun je in de webapp uploaden. Voorwaarden en beperkingen
(eenmalige toestemming voor Microsoft Graph Command Line Tools, SharePoint alleen op Windows
en met SharePoint Administrator, geen Fabric): [`docs/interactief-inloggen.md`](docs/interactief-inloggen.md).

### 2. Run starten

```powershell
pip install -e .            # eenmalig
./Start-CisAudit.ps1 -ConfigPath ./config/tenants/contoso-bv.json
```

Resultaat: een runmap `runs/contoso-bv_20261123-090000/` met

```
run.json                 klant, tenant, tijdstip, uitvoerder
collection-log.json      per dataset: bron, gelukt/mislukt, foutmelding, hash
raw/*.json               ruwe configuratie per dataset
evidence/<control>.json  bewijs per control: verwachte waarde, aangetroffen waarde, relevante data, bron-hashes
evidence/<control>.png   hetzelfde bewijs als terminal-screenshot (commando, uitvoer, tenant, tijdstip)
results/findings.json    alle bevindingen met status, risico en advies
review/beoordeling.xlsx  beoordelingsbestand voor de auditor
manifest.json (+ .sha256) SHA-256 van ieder bestand
```

#### Bewijs als terminal-screenshot

Bij iedere automatisch getoetste control maakt `evaluate` naast het JSON-bewijs
een PNG die eruitziet als een PowerShell-venster: tenant, control, tijdstip van
ophalen, het commando waarmee de gegevens zijn opgehaald (bijv.
`Get-HostedOutboundSpamFilterPolicy` of `Invoke-MgGraphRequest -Uri ...`), de
relevante uitvoer in PowerShell-opmaak en de uitkomst. De afbeelding wordt alleen
uit het JSON-bestand opgebouwd; onderaan staat de SHA-256 van dat bestand en de
PNG zelf staat ook in het manifest. Het JSON-bestand blijft dus het leidende bewijs.

Een bewijsbestand (JSON + PNG) komt er alleen als er voor die control echt
gegevens zijn opgehaald; dan zijn er altijd allebei, ook als de uitkomst
Handmatig is. Controls zonder opgehaalde gegevens (puur handmatig, of de dataset
is niet opgehaald) krijgen geen bewijsbestand. Lange uitvoer wordt na 48 regels
afgekapt met een verwijzing naar het JSON-bestand. Een ander lettertype
kies je met `CIS_SCREENSHOT_FONT=/pad/naar/font.ttf` (standaard DejaVu Sans Mono).

### 3. Beoordelen

Open `review/beoordeling.xlsx`. Per control staat het automatische resultaat en
een voorstel. Vul in de gele kolommen het **eindoordeel** (Voldoet / Deels /
Voldoet niet / N.v.t.) en **Beoordeeld door** in, en waar nodig een aangepast
risico en een toelichting. Handmatige controls hebben een instructie. Extra bewijs
(screenshots, exports) zet je in `review/bewijs/`.

```bash
python -m cisaudit review-import runs/contoso-bv_20261123-090000
```

### 4. Export afwijkingen

```bash
python -m cisaudit export runs/contoso-bv_20261123-090000
```

Maakt `export/Export_<klant>_<datum>.zip` met alle controls die niet voldoen, het bewijs (json + png), de ruwe
gegevens die de checks gebruikten, het handmatige bewijs en een `SHA256SUMS`. `LEESMIJ.md` in de zip bevat een
voorstel om er met Claude een rapport(opzet) van te maken. Het commando weigert zolang er controls
onbeoordeeld zijn (`--ook-onbeoordeeld` om toch te exporteren).

Het oude Word-rapport kan nog met `python -m cisaudit report <runmap>` (`--oud` voor het uitgebreide rapport).

### 5. Bewijs controleren

```bash
python -m cisaudit verify runs/contoso-bv_20261123-090000
```

Controleert of ieder bestand nog overeenkomt met het manifest. Archiveer de
runmap na oplevering (bijv. als zip met alleen-lezen-rechten); de hash van het
manifest staat in het rapport.

## Uitproberen zonder tenant

```bash
pip install -e .[dev]
pytest
python tests/make_fixture.py   # voorbeeldrun opnieuw genereren (optioneel)
cp -r tests/fixtures/sample-run /tmp/demo
python -m cisaudit evaluate /tmp/demo
python -m cisaudit review-export /tmp/demo
python -m cisaudit report /tmp/demo              # CONCEPT-rapport
```

## Een control toevoegen

1. Voeg de control toe aan `catalog/controls.yaml` (id, niveau, impact, teksten).
2. Haal de benodigde data op in `collector/Invoke-CisCollection.ps1` met `Save-Dataset`.
3. Schrijf de check in `cisaudit/checks/<sectie>.py`:

   ```python
   @check("6.5.1")
   def exo_modern_auth(raw):
       val = raw.get("exo.organizationConfig").get("OAuth2ClientProfileEnabled")
       if val is True:
           return passed("Moderne authenticatie staat aan", expected="True", actual=val, evidence={...})
       return failed("Moderne authenticatie staat uit", expected="True", actual=val, evidence={...})
   ```

4. Voeg een test toe in `tests/test_checks.py`. `pytest` controleert ook dat
   catalogus en checks op elkaar aansluiten.

`python -m cisaudit catalog` toont welke controls geautomatiseerd zijn.

## Stand van zaken en bekende beperkingen

- **Dekking:** alle 160 L1- en L2-controls van CIS M365 Foundations v7.0.0 in 9 secties
  (admin center, Defender, Purview, Intune, Entra ID, Exchange, SharePoint/OneDrive, Teams,
  Fabric/Power BI). 143 worden automatisch getoetst; 18 blijven handmatig omdat er geen API
  voor is (1.1.2, 1.3.7, 1.3.8, 2.2.1, 2.4.1, 2.4.3, 2.4.5, 5.1.2.4-6, 5.1.3.2-3, 5.1.6.1,
  5.2.4.1-5), met per control een instructie voor de auditor. Ontbreken gegevens bij een
  geautomatiseerde control (bijv. recht niet gegeven, Fabric niet ingeschakeld), dan krijgt
  die de status ERROR en staat de handmatige instructie in het beoordelingsbestand.
- **Versie en nummering:** de controllijst is samengesteld uit eerdere CIS-versies plus de
  gepubliceerde wijzigingen van v7.0.0 (nieuwe, gewijzigde en vervallen controls). Hij is niet
  regel voor regel vergeleken met de gelicentieerde CIS-PDF. Loop id's, titels, niveaus en de
  drempelwaarden (bijv. 2.1.15, 5.2.2.4, 8.2.4) daartegen na en pas `catalog/controls.yaml` aan.
- **PowerShell nog niet getest tegen een echte tenant.** De Python-kant (toetsen,
  bewijs, beoordeling, rapport) is getest met voorbeelddata; de collector, de
  pre-flight en de setupscripts moeten nog in een testtenant worden gedraaid. Let
  daarbij vooral op de beta-endpoints (perUserMfa, deviceRegistrationPolicy,
  admin/appsAndServices, admin/forms), de eigenschapsnamen van Get-PnPTenant en de
  titels van de Fabric-instellingen in `catalog/parameters.yaml`.
- **Teams app-only:** controleer of de rol Global Reader voor de gebruikte
  Teams-cmdlets voldoende is; anders geeft de collector een duidelijke fout en
  worden die controls handmatig beoordeeld.
- **Interactieve modus** (`-Interactive`) is net als de rest niet tegen een echte tenant
  getest; alleen met nagebootste modules. Controleer bij de eerste run vooral het inloggen
  bij Teams en SharePoint (`Connect-SPOService` in PowerShell 7) en of Global Reader genoeg is
  voor Security & Compliance.
- **Beheerrollen:** 1.1.1 / 1.1.3 kijken naar actieve toewijzingen (`directoryRoles`);
  PIM-toewijzingen worden apart beoordeeld in 5.3.1.
- **AI-ondersteuning** bij de beoordeling (context en advies per bevinding) is
  voorzien als volgende stap; de auditor blijft altijd eindverantwoordelijk.
