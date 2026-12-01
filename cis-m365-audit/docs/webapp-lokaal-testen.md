# Webapp lokaal testen met Docker

Voor op je eigen laptop of een eigen Linux-VM (bijvoorbeeld in VMware). Zonder Caddy, HTTPS of
geheimen. Alles staat in de map `deploy/local/`; je hoeft niets te exporteren.

## Starten met voorbeelddata (geen tenant nodig)

```bash
cd cis-m365-audit/deploy/local
docker compose up -d --build
docker compose exec web python -m webapp demo
```

De eerste keer duurt het bouwen een paar minuten (PowerShell en de Microsoft 365-modules worden
geïnstalleerd). `webapp demo` maakt een gebruiker `demo` met een wachtwoord dat op het scherm komt,
en de fictieve klant *Contoso BV (demo)* met twee audits.

Open daarna `http://<ip-van-de-vm>:8001` (op de VM zelf: <http://localhost:8001>). Het IP van de VM
vind je met `ip -4 addr show`. Heeft de VM een firewall, open dan poort 8001: `sudo ufw allow 8001/tcp`.

Met de democlient kun je bevindingen bekijken en filteren, de vergelijking met de vorige audit zien,
beoordelen en concept- of definitieve rapporten downloaden. Audits en pre-flight starten kan bij de
democlient niet.

Een eigen account maken:

```bash
docker compose exec web python -m webapp create-user ruben --admin --name "Ruben"
```

## Instellingen aanpassen

Zonder extra bestand werkt het met de standaardwaarden: poort 8001, bereikbaar op alle netwerkkaarten.
Wil je iets anders, maak dan een `.env` in `deploy/local/`; `docker compose` leest die vanzelf:

```bash
cp .env.example .env
nano .env               # poort, alleen-localhost, adres van de webapp, testtenant
docker compose up -d    # opnieuw starten met de nieuwe instellingen
```

| Instelling | Standaard | Wat |
|---|---|---|
| `CIS_LOCAL_PORT` | `8001` | Poort op de computer/VM |
| `CIS_LOCAL_BIND` | `0.0.0.0` | `0.0.0.0` = bereikbaar op het IP van de VM, `127.0.0.1` = alleen vanaf de computer zelf |
| `CIS_LOCAL_BASE_URL` | `http://localhost:8001` | Adres waarmee je de webapp opent; nodig voor de toestemmingslink en Microsoft-inloggen |
| `CIS_APP_ID` | leeg | App-ID van de app-registratie, alleen voor een echte testtenant |

## Met een echte testtenant

Voor een testtenant maak je de audit-app het makkelijkst in de testtenant zelf: dan is jouw
testtenant tegelijk "eigen tenant" en "klant". (In productie staat de app in jullie eigen tenant
en geven klanten toestemming via de link.) Alles gebeurt vanuit `deploy/local/`; PowerShell op de
VM zelf is niet nodig, het script draait in de container.

**1. Certificaat maken**

```bash
./maak-certificaat.sh
```

Dit zet `cis-audit.cer`, `cis-audit.pfx` en `cis_cert_password` in `cert/` (niet in git).

**2. Adres instellen** in `.env` (`cp .env.example .env` als je die nog niet hebt):

```
CIS_LOCAL_BASE_URL=http://localhost:8001
```

Microsoft accepteert `http://` alleen voor `localhost`. Open de webapp daarom via
`http://localhost:8001`, niet via het IP van de VM; zie *Vanaf je eigen computer* hieronder.

**3. App-registratie maken in de testtenant**

```bash
docker compose build
docker compose run --rm web pwsh -File setup/New-CisAuditMultiTenantApp.ps1 \
  -BaseUrl http://localhost:8001 -CertificatePath /certs/cis-audit.cer -UseDeviceCode
```

Ga naar <https://microsoft.com/devicelogin>, vul de code in en log in met een beheerder van de
testtenant (Global Administrator of Application Administrator). Het script maakt de app *CIS Audit*
met alle leesrechten, het certificaat en de redirect-URI `http://localhost:8001/consent/callback`,
en toont het app-ID.

**4. App-ID instellen** in `.env` en opnieuw starten:

```
CIS_APP_ID=<app-ID uit stap 3>
```

```bash
docker compose up -d
```

**5. Toestemming en rol in de testtenant**

- Toestemming: maak in de webapp de klant aan (tenantdomein `<naam>.onmicrosoft.com`, SharePoint-beheer-URL
  `https://<naam>-admin.sharepoint.com`) en open op de klantpagina de toestemmingslink. Log in als Global
  Administrator en accepteer; je komt terug op `http://localhost:8001/consent/callback`.
  Of in Entra: *App-registraties > CIS Audit > API-machtigingen > Beheerderstoestemming verlenen*
  (de webapp toont de toestemming dan niet als gegeven, maar dat blokkeert niets).
- Rol: Entra > *Rollen en beheerders > Global Reader > Toewijzingen toevoegen* > kies *CIS Audit*
  (bij PIM: *Actief*).

**6. Eerste run**: op de klantpagina eerst *Toegang controleren* (pre-flight). Staat alles op OK,
dan *Audit starten*. De voortgang en het logboek zie je op de taakpagina.

### Vanaf je eigen computer (VM zonder browser)

Draait de webapp in een VM en wil je de browser op je eigen computer gebruiken, maak dan een
SSH-tunnel en open daarna <http://localhost:8001> op je eigen computer:

```bash
ssh -N -L 8001:localhost:8001 <gebruiker>@<ip-van-de-vm>
```

Zo ziet Microsoft `localhost` en werken de toestemmingslink en het inloggen met Microsoft zonder HTTPS.
Is poort 8001 op je eigen computer bezet, kies dan `-L 8002:localhost:8001`, en zet zowel
`CIS_LOCAL_BASE_URL=http://localhost:8002` als `-BaseUrl http://localhost:8002` bij stap 3.

## Stoppen en opruimen

```bash
docker compose down        # stoppen, gegevens blijven bewaard
docker compose down -v     # stoppen en alle gegevens wissen
```
