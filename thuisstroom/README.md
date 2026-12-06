# ThuisStroom

Lokale app die je **zonnepanelen (Enphase)** en je **slimme meter (P1)** uitleest,
de metingen opslaat en via een API beschikbaar maakt. Alles draait thuis, in
Docker, op je pc of later op een Raspberry Pi. Er gaat niets naar de cloud
(behalve één keer per jaar het ophalen van het Envoy-token bij Enphase, als je
dat automatisch laat doen).

Dit is **stap 1** van het plan:

1. **Backend** die Envoy en P1 uitleest en opslaat ← *dit*
2. Dashboard met live en historisch verbruik, opwek, teruglevering en dynamische prijzen
3. Advies op basis van de prijzen
4. Later: thuisaccu en zonnepanelen aansturen

## Snel proberen (zonder hardware)

```bash
cd thuisstroom
cp .env.example .env        # staat standaard op nepdata
docker compose up -d --build
```

Open daarna <http://localhost:8002/docs>. Daar zie je alle endpoints en kun je
ze direct uitproberen. De nepdata volgt een realistische dag: zon overdag,
meer verbruik 's avonds.

## Je echte apparaten koppelen

Pas `.env` aan en start opnieuw met `docker compose up -d`.

### Enphase Envoy

```env
TS_SOLAR_SOURCE=envoy
TS_ENVOY_HOST=192.168.1.40      # IP van je Envoy
```

Nieuwere Envoys (firmware 7 en hoger) vragen een token. Kies één van twee:

- **Automatisch (aanbevolen):** vul `TS_ENLIGHTEN_EMAIL` en `TS_ENLIGHTEN_PASSWORD`
  in (je Enphase-account). De app haalt het token zelf op, bewaart het in
  het datavolume (`envoy_token.json`) en vernieuwt het voordat het verloopt.
- **Handmatig:** log in op <https://entrez.enphaseenergy.com>, vraag een token
  aan voor je gateway en zet het in `TS_ENVOY_TOKEN`. Dit token is ongeveer een
  jaar geldig.

Oude firmware zonder token werkt ook: laat dan alles leeg.

### Slimme meter (P1)

Op je P1-poort zit nu de Zonneplan Connect-dongle. Met een **P1-splitter**
kunnen de dongle en een lokale lezer tegelijk meelezen. Kies je lezer:

| Lezer | Instelling in `.env` |
|---|---|
| HomeWizard Wi-Fi P1 Meter | `TS_P1_SOURCE=homewizard`, `TS_P1_HOST=<ip>` en in de HomeWizard Energy-app *Lokale API* aanzetten |
| ESP32/ESP8266 met ESPHome (stream server) of ser2net | `TS_P1_SOURCE=dsmr_tcp`, `TS_P1_TCP_HOST=<ip>`, `TS_P1_TCP_PORT=8088` |
| P1-USB-kabel aan de pc of Pi | `TS_P1_SOURCE=dsmr_serial`, `TS_P1_SERIAL_PORT=/dev/ttyUSB0`, en in `docker-compose.yml` het `devices`-blok aanzetten |

Voor de HomeWizard kun je ook de nieuwere API v2 gebruiken: vraag een token aan
met `docker compose run --rm thuisstroom python -m app.tools.homewizard_token <ip>`,
druk op de knop van de meter, en zet `TS_P1_API_VERSION=2` en `TS_P1_TOKEN=...`.

Zolang je nog geen lezer hebt, laat je `TS_P1_SOURCE=mock` staan (of `none`).
Je kunt de zonnepanelen dus al echt uitlezen terwijl de meter nog nep is.

## API

| Endpoint | Wat |
|---|---|
| `GET /api/now` | Huidige stand: zon, afname, teruglevering, huisverbruik |
| `GET /api/history?resolution=hour&start=2026-12-01&end=2026-12-02` | Historie. Resoluties: `raw`, `minute`, `15min`, `hour`, `day`. Per blok gemiddeld vermogen én kWh afname/teruglevering/opwek |
| `GET /api/stream` | Live updates (Server-Sent Events), voor het dashboard |
| `GET /api/sources` | Status van elke bron, met laatste foutmelding |
| `GET /api/solar/inverters` | Vermogen per micro-omvormer |
| `GET /api/health` | `ok` als alle bronnen werken |
| `GET /api/stats` | Omvang van de database |

Huisverbruik wordt berekend als *zon + afname − teruglevering*.

## Opslag

Alles staat in `thuisstroom.db` (SQLite) in het Docker-volume `thuisstroom-data`. Elke 10 seconden een meting,
die na 14 dagen wordt opgeruimd. Minuutgemiddelden met tellerstanden blijven
altijd bewaard; dat is ongeveer 30 MB per jaar. Door de tellerstanden is per
uur exact bekend hoeveel kWh je afnam en terugleverde, wat nodig is om in stap 2
en 3 met dynamische uurprijzen te rekenen. Dag-blokken lopen voorlopig van
middernacht tot middernacht in UTC.

Maak een back-up met `docker compose cp thuisstroom:/data ./backup`.

## Raspberry Pi

Het image is gebaseerd op `python:3.12-slim` en werkt op arm64 (Raspberry Pi 4/5
met 64-bit Raspberry Pi OS). Zet Docker op de Pi, kopieer deze map en draai
dezelfde `docker compose up -d --build`.

## Ontwikkelen

```bash
pip install -r requirements-dev.txt
pytest
TS_DATA_DIR=./data python -m app.main
```

### Opbouw

```
app/
  sources/        één bestand per soort apparaat
    envoy.py        Enphase Envoy (lokale API)
    envoy_auth.py   token ophalen en vernieuwen
    homewizard.py   HomeWizard P1 Meter
    dsmr.py         P1-telegrammen (USB-kabel of TCP/ESPHome)
    mock.py         nepdata
  collector.py    haalt periodiek alles op en slaat het op
  storage.py      SQLite
  api.py          HTTP-API
```

Een nieuw apparaat (zoals straks een thuisaccu) krijgt een eigen bron in
`app/sources/` met dezelfde vorm. De collector en API hoeven daar nauwelijks
voor te veranderen.
