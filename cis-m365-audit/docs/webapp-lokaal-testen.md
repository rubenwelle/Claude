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

## Bereikbaar op het IP van een VM (bijvoorbeeld VMware)

Draai je Docker in een Linux-VM en wil je de webapp vanaf je werkstation openen via het IP van de VM:

```bash
ip -4 addr show | grep inet                       # IP van de VM opzoeken, bijv. 192.168.56.10
export CIS_LOCAL_BIND=0.0.0.0
export CIS_LOCAL_BASE_URL=http://192.168.56.10:8001
docker compose -f docker-compose.local.yml up -d
```

Open daarna `http://192.168.56.10:8001` op je werkstation. Zet de twee `export`-regels in je
`~/.bashrc` als je ze niet elke keer wilt typen. Staat er een firewall op de VM, open dan poort 8001
(`sudo ufw allow 8001/tcp`). De webapp is zo bereikbaar voor iedereen die het IP van de VM kan
bereiken; bij VMware NAT of host-only is dat alleen je eigen werkstation.

Let op voor een echte testtenant: Microsoft staat `http://` alleen toe voor `localhost`. De terugkeer
na de toestemmingslink en het inloggen met Microsoft werken dus niet op `http://<vm-ip>`. Gebruik
daarvoor de VM-opzet met HTTPS uit `docs/webapp-installatie.md` (Caddy met `tls internal`), of open de
webapp via `localhost` op de VM zelf.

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
