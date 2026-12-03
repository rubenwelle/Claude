# Webapp installeren op een Linux-VM (AWS EC2)

De webapp draait op één VM met Docker Compose:

| Container | Wat |
|---|---|
| `caddy` | HTTPS (Let's Encrypt of zelfondertekend) en doorsturen naar de webapp |
| `web` | De webapp: klanten, toestemmingslink, audits, bevindingen per klant, beoordelen, export |
| `worker` | Voert audits en pre-flight checks uit (PowerShell-collector en de Python-checks). Alleen deze container kan het certificaat lezen. |
| `db` | PostgreSQL voor klanten, audits, oordelen, gebruikers en het logboek |

Bewijs, rapporten en ruwe data staan per audit in het volume `data` (`/data/runs/<klant>/...`), met
de SHA-256-hashes en het manifest zoals bij de opdrachtregelversie.

## 1. VM voorbereiden

- Een EC2-instance met Ubuntu 24.04 of Amazon Linux 2023, minimaal 2 vCPU en 4 GB geheugen,
  een versleuteld EBS-volume (standaard aanzetten) en 30 GB schijf.
- Docker en de Compose-plugin installeren (`sudo apt install docker.io docker-compose-v2` of
  `sudo dnf install docker` + compose-plugin), plus `git` en `openssl`.
- Netwerk: de webapp gebruikt poort 443 (en 80 voor Let's Encrypt). Uitgaand is HTTPS nodig naar onder andere
  `login.microsoftonline.com`, `graph.microsoft.com`, `outlook.office365.com`, `*.sharepoint.com`,
  `api.interfaces.records.teams.microsoft.com`, `api.fabric.microsoft.com` en de PowerShell Gallery
  (alleen tijdens het bouwen van de image).
- Beheer bij voorkeur via AWS Systems Manager Session Manager in plaats van een open SSH-poort.

## 2. Code en geheimen

```bash
sudo git clone https://github.com/rubenwelle/Claude.git /opt/cis-audit-src
sudo ln -s /opt/cis-audit-src/cis-m365-audit /opt/cis-audit
cd /opt/cis-audit/deploy
sudo ./install.sh
```

`install.sh` maakt in `deploy/secrets/` (alleen leesbaar voor de containergebruiker):

- `cis-audit.pfx` + `cis_cert_password`: het certificaat van de audit-app (standaard 2 jaar geldig,
  `CERT_DAYS=365 ./install.sh` voor korter). De privésleutel verlaat de VM niet.
- `cis-audit.cer`: het publieke deel, voor de app-registratie in stap 3.
- `db_password` en `database_url` voor PostgreSQL.
- `sso_client_secret` (leeg, alleen voor SSO).

En `deploy/.env` uit het voorbeeld. Maak van `deploy/secrets/` geen back-up naar een plek waar
anderen bij kunnen; zie stap 7.

## 3. De app-registratie in jullie eigen tenant (eenmalig)

Vanaf Windows: zie [app-registratie-windows.md](app-registratie-windows.md). Anders:

Op een computer met PowerShell 7 en de module `Microsoft.Graph.Applications`, met
`cis-audit.cer` van de VM:

```powershell
./setup/New-CisAuditMultiTenantApp.ps1 -BaseUrl https://audit.voorbeeld.nl -CertificatePath ./cis-audit.cer
# met Microsoft-inloggen voor de webapp erbij:
./setup/New-CisAuditMultiTenantApp.ps1 -BaseUrl https://audit.voorbeeld.nl -CertificatePath ./cis-audit.cer -CreateSsoApp
```

Het script toont de waarden voor `deploy/.env` (`CIS_APP_ID`, en bij SSO `CIS_SSO_TENANT_ID`,
`CIS_SSO_CLIENT_ID` en het client secret voor `deploy/secrets/sso_client_secret`).

Dit is één app voor alle klanten. Een klant geeft er via de toestemmingslink in de webapp
toestemming voor; daarmee komt de app als enterprise app in de tenant van de klant.

## 4. Instellen en starten

Vul `deploy/.env` in:

```bash
CIS_BASE_URL=https://audit.voorbeeld.nl      # waar de webapp bereikbaar is
CIS_SITE_ADDRESS=audit.voorbeeld.nl          # of ":443" met CIS_TLS_DIRECTIVE="tls internal"
CIS_APP_ID=<app-ID uit stap 3>
CIS_AUTH_MODES=local                         # local, entra of local,entra
```

- **Domeinnaam met DNS naar de VM:** Caddy haalt zelf een Let's Encrypt-certificaat (poort 80 en 443 open).
- **Geen domeinnaam / alleen intern:** `CIS_SITE_ADDRESS=:443` en `CIS_TLS_DIRECTIVE="tls internal"`
  (zelfondertekend; de browser geeft een waarschuwing). `CIS_BASE_URL` moet dan het adres zijn
  waarmee jullie de VM bereiken.
- **TLS eindigt op een AWS-load balancer:** `CIS_SITE_ADDRESS=:80`.

Let op: de redirect-URI's in de app-registratie moeten exact overeenkomen met `CIS_BASE_URL`
(`/consent/callback` en `/login/entra/callback`). Verander je het adres later, pas die dan ook aan.

```bash
cd /opt/cis-audit/deploy
sudo docker compose up -d --build
sudo docker compose run --rm web python -m webapp create-user ruben --admin --name "Ruben"
```

Open daarna `CIS_BASE_URL` en log in. Extra gebruikers voeg je toe onder **Gebruikers**.

## 5. Inloggen

- **Gebruikersnaam en wachtwoord** (`CIS_AUTH_MODES=local`): wachtwoorden minimaal 12 tekens,
  opgeslagen met scrypt. Na 5 mislukte pogingen is een account 15 minuten geblokkeerd.
- **Microsoft (Entra ID SSO)** (`entra`): gebruikers loggen in met hun account in jullie tenant (met
  jullie MFA- en Conditional Access-beleid). Alleen gebruikers die onder **Gebruikers** zijn
  toegevoegd (gebruikersnaam = UPN) komen binnen, of leden van de groep in `CIS_SSO_ALLOWED_GROUP`.
- Beide kan tegelijk (`local,entra`), bijvoorbeeld met één lokaal noodaccount.

Sessies verlopen na `CIS_SESSION_HOURS` uur. Alle aanmeldingen en acties staan in het **Logboek**.

## 6. Werkwijze per klant

1. **Nieuwe klant**: naam en `.onmicrosoft.com`-domein. De tenant-ID wordt opgezocht.
2. **Toestemmingslink** kopiëren en naar een Global Administrator van de klant sturen. Die logt in,
   ziet de rechten van de app en klikt op Accepteren. De webapp registreert de toestemming.
3. De klant kent de rol **Global Reader** toe aan de enterprise app *CIS Audit* (de pagina na de
   toestemming legt uit hoe). Bij Fabric: de extra stappen op de klantpagina.
4. **Toegang controleren** (pre-flight): toont per onderdeel wat ontbreekt en welke controls dat raakt.
5. **Audit starten**: de worker haalt alles op en voert de checks uit; de voortgang is live te volgen.
6. **Bevindingen** per onderdeel en status, met filters, de vergelijking met de vorige audit en per
   control het bewijs. Vul per control het eindoordeel in; *Voorstel overnemen* doet dat in één keer
   voor alle controls die automatisch voldoen of n.v.t. zijn, en *Alle 'Voldoet niet' goedkeuren* voor alle
   automatische afwijkingen (risico = impact uit de catalogus), op naam van de auditor. Met een onderdeel in het
   filter geldt dat alleen voor dat onderdeel. Handmatige controls blijven open; losse controls kun je altijd
   nog aanpassen.
7. **Export afwijkingen** kan zodra alle controls beoordeeld zijn: een zip met alle instellingen die niet
   voldoen en de bijbehorende bestanden (zie hieronder). Daarmee maak je, eventueel met Claude, het rapport of
   een opzet daarvoor. Beoordelen blijft daarna mogelijk; maak dan gewoon een nieuwe export.
8. Na de audit: de klant verwijdert de enterprise app *CIS Audit*; markeer dat op de klantpagina.

### Export afwijkingen

Welke controls erin komen: het oordeel van de auditor gaat voor (*Voldoet niet* en *Deels* wel, *Voldoet* en
*N.v.t.* niet). De zip (`Export_<klant>_<datum>.zip`) bevat:

| Bestand | Inhoud |
|---|---|
| `LEESMIJ.md` | Uitleg en een voorstel voor de opdracht aan Claude |
| `afwijkingen.md` | Per hoofdstuk en per control: oordeel, risico, waarneming, norm, opgehaalde waarde, advies, notitie auditor |
| `afwijkingen.json` | Hetzelfde, gestructureerd |
| `bewijs/` | Bewijsbestand (`.json`) en terminalweergave (`.png`) per control |
| `raw/` | De ruwe gegevens uit de tenant die de checks van deze controls gebruikten |
| `review/bewijs/` | Handmatig bewijs van de auditor |
| `SHA256SUMS` | Hash van ieder bestand in de export |

De *toelichting* van de auditor staat erin als werknotitie; het voorstel in `LEESMIJ.md` vraagt Claude die niet
letterlijk over te nemen. Een POC per hoofdstuk voegt het team zelf toe. Vanaf de commandoregel:
`python -m cisaudit export <runmap>`.

## 7. Back-up en onderhoud

- `deploy/backup.sh s3://bucket/pad` maakt een dump van de database en een archief van alle runmappen
  en zet die in S3. Gebruik een IAM-rol op de VM met alleen `s3:PutObject` op die bucket, en zet op de
  bucket versiebeheer en eventueel Object Lock (bewaartermijn van jullie auditdossiers). Plan het
  via cron (voorbeeld in het script).
- Bewaar `deploy/secrets/` apart en versleuteld (bijvoorbeeld in AWS Secrets Manager of een
  wachtwoordkluis). Zonder `cis-audit.pfx` + wachtwoord kan de VM niet opnieuw worden opgebouwd
  zonder nieuw certificaat.
- **Certificaat vervangen** (ruim voor de vervaldatum): nieuw certificaat maken (oude bestanden uit
  `secrets/` verplaatsen en `install.sh` draaien), de nieuwe `.cer` toevoegen aan de app-registratie,
  `docker compose up -d`, controleren met een pre-flight, en daarna het oude certificaat in de
  app-registratie verwijderen. Klanten hoeven niets te doen.
- **Bijwerken**: `git pull` in `/opt/cis-audit-src`, daarna `docker compose up -d --build`.

## Beveiliging in het kort

- De webapp heeft via de app toegang tot de tenants van alle klanten die toestemming gaven. Behandel de
  VM daarom als gevoelig: beperkte netwerktoegang, alleen eigen auditors als gebruiker, bijgewerkte
  image en OS.
- Het certificaat is alleen in de worker-container beschikbaar, niet in de webcontainer.
- Klanttoegang is per klant in te trekken door de klant zelf (enterprise app verwijderen).
- Formulieren zijn beschermd tegen CSRF; cookies zijn `HttpOnly`, `SameSite=Lax` en bij HTTPS `Secure`;
  de webapp zet een strikte Content-Security-Policy.
