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

## Inhoud

| Map / bestand | Wat |
|---|---|
| `setup/New-CisAuditApp.ps1` | Maakt bij de klant een app-registratie met alleen leesrechten en certificaatauthenticatie |
| `setup/Remove-CisAuditApp.ps1` | Trekt de toegang na de audit weer in |
| `collector/Invoke-CisCollection.ps1` | Haalt de configuratie op en schrijft `raw/<dataset>.json` per onderdeel |
| `Start-CisAudit.ps1` | Alles in één keer: ophalen, toetsen, beoordelingsbestand klaarzetten |
| `catalog/controls.yaml` | De controls: niveau, licentie, risico, waarom, advies, handmatige instructie |
| `cisaudit/checks/` | De checklogica per CIS-sectie (één functie per control) |
| `cisaudit/` | Evaluatie, bewijs/manifest, beoordeling en rapportage |
| `tests/` | Tests met een fictieve tenant (Contoso), zonder echte tenant te draaien |

## Werkwijze per audit

### 1. Toegang regelen (eenmalig per klant)

Samen met een beheerder van de klant (Global Administrator of Privileged Role Administrator):

```powershell
Install-Module Microsoft.Graph.Authentication, Microsoft.Graph.Applications, Microsoft.Graph.Identity.Governance, ExchangeOnlineManagement, MicrosoftTeams -Scope CurrentUser
./setup/New-CisAuditApp.ps1 -TenantId contoso.onmicrosoft.com -Customer "Contoso BV" -CreateSelfSignedCertificate
```

Dit maakt een certificaat (alleen op de auditlaptop, niet exporteerbaar), een
app-registratie met alleen-lezen-rechten, en `config/tenants/contoso-bv.json`.

Rechten die de app krijgt (alleen lezen):

- Microsoft Graph: `Directory.Read.All`, `Policy.Read.All`, `RoleManagement.Read.Directory`,
  `Domain.Read.All`, `Organization.Read.All`, `AuditLog.Read.All`,
  `UserAuthenticationMethod.Read.All`, `SharePointTenantSettings.Read.All`
- Exchange Online: `Exchange.ManageAsApp`, begrensd door de Entra-rol **Global Reader**
- Entra-rol: **Global Reader** (ook nodig voor Teams PowerShell)

Het certificaat is standaard 90 dagen geldig. Na de audit:

```powershell
./setup/Remove-CisAuditApp.ps1 -ConfigPath ./config/tenants/contoso-bv.json -RemoveLocalCertificate
```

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
results/findings.json    alle bevindingen met status, risico en advies
review/beoordeling.xlsx  beoordelingsbestand voor de auditor
manifest.json (+ .sha256) SHA-256 van ieder bestand
```

### 3. Beoordelen

Open `review/beoordeling.xlsx`. Per control staat het automatische resultaat en
een voorstel. Vul in de gele kolommen het **eindoordeel** (Voldoet / Deels /
Voldoet niet / N.v.t.) en **Beoordeeld door** in, en waar nodig een aangepast
risico en een toelichting. Handmatige controls hebben een instructie. Extra bewijs
(screenshots, exports) zet je in `review/bewijs/`.

```bash
python -m cisaudit review-import runs/contoso-bv_20261123-090000
```

### 4. Rapport maken

```bash
python -m cisaudit report runs/contoso-bv_20261123-090000 --final
python -m cisaudit report runs/contoso-bv_20261123-090000 --final --template huisstijl.docx
```

Zonder volledige beoordeling komt er een rapport met `_CONCEPT` in de naam en een
waarschuwing op de voorpagina; met `--final` weigert het commando dan. Het
rapport bevat een managementsamenvatting, score per onderdeel, de belangrijkste
bevindingen, scope en werkwijze, alle bevindingen met oordeel, risico, advies en
bewijsverwijzing, en een bijlage met alle bewijshashes. De Excel-bijlage bevat
alle controls.

Met `--template` wordt jullie eigen Word-sjabloon (stijlen, kop- en voettekst,
voorblad) als basis gebruikt.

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

- **Dekking:** alle 161 L1- en L2-controls van CIS M365 Foundations v7.0.0 in 9 secties
  (admin center, Defender, Purview, Intune, Entra ID, Exchange, SharePoint/OneDrive, Teams,
  Fabric/Power BI). 79 daarvan worden automatisch getoetst; de overige 82 zijn handmatig, met
  per control een instructie waar en wat de auditor moet controleren.
- **Waarom handmatig:** instellingen die niet (betrouwbaar) met alleen-lezen-rechten via een API
  op te halen zijn, zoals de meeste SharePoint-tenantinstellingen (vereisen schrijfrechten in
  app-only), Intune, PIM, SSPR, Fabric-tenantinstellingen en instellingen die alleen in de portal staan.
  Die kunnen in volgende versies stap voor stap geautomatiseerd worden.
- **Versie en nummering:** de controllijst is samengesteld uit eerdere CIS-versies plus de
  gepubliceerde wijzigingen van v7.0.0 (nieuwe, gewijzigde en vervallen controls). Hij is niet
  regel voor regel vergeleken met de gelicentieerde CIS-PDF. Loop id's, titels, niveaus en de
  drempelwaarden (bijv. 2.1.15, 5.2.2.4, 8.2.4) daartegen na en pas `catalog/controls.yaml` aan.
- **PowerShell nog niet getest tegen een echte tenant.** De Python-kant (toetsen,
  bewijs, beoordeling, rapport) is getest met voorbeelddata; de collector en het
  setupscript moeten nog in een testtenant worden gedraaid.
- **Teams app-only:** controleer of de rol Global Reader voor de gebruikte
  Teams-cmdlets voldoende is; anders geeft de collector een duidelijke fout en
  worden die controls handmatig beoordeeld.
- **Beheerrollen:** `directoryRoles` toont actieve toewijzingen. PIM-eligible
  toewijzingen worden (nog) niet meegenomen in 1.1.1 / 1.1.3.
- **AI-ondersteuning** bij de beoordeling (context en advies per bevinding) is
  voorzien als volgende stap; de auditor blijft altijd eindverantwoordelijk.
