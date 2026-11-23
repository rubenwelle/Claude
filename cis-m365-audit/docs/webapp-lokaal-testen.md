# Webapp lokaal testen met Docker

Voor op je eigen laptop, met Docker Desktop. Zonder Caddy, HTTPS of geheimen; de webapp draait op
<http://localhost:8001> en is alleen vanaf je eigen computer bereikbaar. Is poort 8001 ook bezet,
zet dan een andere poort voor alle `docker compose`-opdrachten, bijvoorbeeld `export CIS_LOCAL_PORT=8002`
(PowerShell: `$env:CIS_LOCAL_PORT=8002`), en gebruik die poort ook bij de app-registratie hieronder.

## Starten met voorbeelddata (geen tenant nodig)

Vanuit de map `cis-m365-audit/deploy`:

```bash
docker compose -f docker-compose.local.yml up -d --build
docker compose -f docker-compose.local.yml exec web python -m webapp demo
```

De eerste keer duurt het bouwen een paar minuten (PowerShell en de Microsoft 365-modules worden
geïnstalleerd). `webapp demo` maakt een gebruiker `demo` met een wachtwoord dat op het scherm komt,
en de fictieve klant *Contoso BV (demo)* met twee audits. Open <http://localhost:8001> en log in.

Met de democlient kun je bevindingen bekijken en filteren, de vergelijking met de vorige audit zien,
beoordelen en concept- of definitieve rapporten downloaden. Audits en pre-flight starten kan bij de
democlient niet.

Een eigen account maken:

```bash
docker compose -f docker-compose.local.yml exec web python -m webapp create-user ruben --admin --name "Ruben"
```

## Met een echte testtenant

1. Maak de app-registratie in jullie tenant met `http://localhost:8001` als adres (http mag voor
   localhost):
   ```powershell
   ./setup/New-CisAuditMultiTenantApp.ps1 -BaseUrl http://localhost:8001 -CertificatePath ./cis-audit.cer
   ```
   Een certificaat maak je met de openssl-regels uit `deploy/install.sh`, of draai `./install.sh`
   en gebruik `deploy/secrets/cis-audit.cer`.
2. Zet het certificaat in `deploy/local-cert/`: `cis-audit.pfx` en het wachtwoord in het bestand
   `cis_cert_password`.
3. Maak `deploy/.env.local` met `CIS_APP_ID=<app-ID>`.
4. Herstart: `docker compose -f docker-compose.local.yml up -d`.

Daarna werkt het zoals op de VM: klant aanmaken, toestemmingslink naar de testtenant, Global Reader
toekennen, toegang controleren en een audit starten.

## Stoppen en opruimen

```bash
docker compose -f docker-compose.local.yml down        # stoppen, gegevens blijven bewaard
docker compose -f docker-compose.local.yml down -v     # stoppen en alle gegevens wissen
```
