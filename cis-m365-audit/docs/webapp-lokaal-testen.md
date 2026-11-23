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

1. Maak de app-registratie in jullie tenant met `http://localhost:8001` als adres:
   ```bash
   pwsh ./setup/New-CisAuditMultiTenantApp.ps1 -BaseUrl http://localhost:8001 -CertificatePath ./cis-audit.cer
   ```
   Een certificaat maak je met de openssl-regels uit `deploy/install.sh`.
2. Zet het certificaat in `deploy/local/cert/`: `cis-audit.pfx` en het wachtwoord in het bestand
   `cis_cert_password`.
3. Zet in `deploy/local/.env` de waarde `CIS_APP_ID=<app-ID>` en start opnieuw: `docker compose up -d`.

Let op: Microsoft staat `http://` alleen toe voor `localhost`. De terugkeer na de toestemmingslink
en het inloggen met Microsoft werken dus alleen als je de webapp op de VM zelf via
`http://localhost:8001` opent. Via `http://<ip-van-de-vm>` werkt daarvoor alleen de VM-opzet met HTTPS
uit `docs/webapp-installatie.md` (Caddy met `tls internal`). Toegang controleren en audits starten
werken wel via het IP.

## Stoppen en opruimen

```bash
docker compose down        # stoppen, gegevens blijven bewaard
docker compose down -v     # stoppen en alle gegevens wissen
```
