# ThuisStroom

Lokale app die je **zonnepanelen (Enphase)** en je **slimme meter (P1)** uitleest,
de metingen opslaat en via een API beschikbaar maakt. Alles draait thuis, in
Docker, op je pc of later op een Raspberry Pi. Er gaat niets naar de cloud
(behalve één keer per jaar het ophalen van het Envoy-token bij Enphase, als je
dat automatisch laat doen).

Dit zijn **stap 1 en 2** van het plan:

1. **Backend** die Envoy en P1 uitleest en opslaat ✓
2. **Dashboard** met live en historisch verbruik, opwek, teruglevering en dynamische prijzen ✓
3. Advies op basis van de prijzen
4. Later: thuisaccu en zonnepanelen aansturen

## Snel proberen (zonder hardware)

```bash
cd thuisstroom
cp .env.example .env        # staat standaard op nepdata
docker compose up -d --build
```

Open daarna <http://localhost:8002> voor het dashboard, of
<http://localhost:8002/docs> voor alle API-endpoints. De nepdata volgt een
realistische dag: zon overdag, meer verbruik 's avonds. Bij de eerste start met
alleen nepdata verzint de app ook 14 dagen historie, zodat je meteen grafieken
ziet (`TS_MOCK_HISTORY_DAYS`). De stroomprijzen zijn wél echt: die komen van
EnergyZero.

Op een andere computer of telefoon in je thuisnetwerk open je
`http://<ip-van-je-pc-of-pi>:8002`.

## Dashboard

- **Nu**: vermogen van de zonnepanelen, huisverbruik, afname of teruglevering
  (live, elke 10 seconden) en de stroomprijs van dit kwartier.
- **Dagtotalen**: opgewekt, verbruikt, afgenomen/teruggeleverd en de geschatte
  stroomkosten van de dag (per kwartier: afname × prijs − teruglevering × prijs).
- **Vermogen**: zon, huis en net per minuut over de dag.
- **Stroomprijs**: per kwartier voor vandaag en morgen (morgen komt rond 13:00).
- **Per dag**: kWh opgewekt, afgenomen en teruggeleverd over 7, 14 of 30 dagen.

Met de pijltjes bovenaan blader je door eerdere dagen. Grafieken hebben een
tooltip en een tabel onder *Tabel*. Donkere modus volgt je systeem.

### Stroomprijzen

De prijzen komen van de openbare API van EnergyZero (geen account of sleutel
nodig) en worden in de database bewaard. Sinds 2025 is de day-ahead-markt per
kwartier; ook Zonneplan rekent per kwartier af.

| Instelling | Betekenis |
|---|---|
| `TS_PRICE_SOURCE` | `energyzero` (standaard), `mock` of `none` |
| `TS_PRICE_TYPE` | `all_in_vat` (standaard): beursprijs + energiebelasting + inkoopvergoeding, incl. btw. Of `all_in`, `market_vat`, `market` (kale beursprijs) |
| `TS_PRICE_MARKUP` | Extra euro per kWh bovenop dat type, om dichter bij je eigen contract te komen. Bijvoorbeeld `0.005` of `-0.01` |

De all-in prijs van EnergyZero gebruikt hun eigen inkoopvergoeding. Die van
Zonneplan wijkt een paar tienden van een cent af; met `TS_PRICE_MARKUP` stel je
dat bij. De kosten op het dashboard zijn daarom een schatting, en rekenen nog
met saldering (teruglevering tegen dezelfde prijs).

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
| `GET /` | Dashboard |
| `GET /api/now` | Huidige stand: zon, afname, teruglevering, huisverbruik |
| `GET /api/prices?date=2026-12-06&days=2` | Stroomprijzen per kwartier (EUR/kWh) en de prijs van nu |
| `GET /api/days?end=2026-12-06&days=14` | Per dag (lokale tijd): kWh opgewekt, afgenomen, teruggeleverd, verbruikt en geschatte kosten |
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
kwartier exact bekend hoeveel kWh je afnam en terugleverde, zodat met de
kwartierprijzen gerekend kan worden. De stroomprijzen staan in dezelfde database.
`/api/history?resolution=day` loopt van middernacht tot middernacht in UTC;
`/api/days` en het dashboard gebruiken Nederlandse tijd.

Overstappen van nepdata naar je echte apparaten? Gooi de verzonnen historie weg
met `docker compose down -v` (dit wist het hele datavolume) en start opnieuw.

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
  prices.py       dynamische stroomprijzen (EnergyZero, nep)
  energy.py       kWh en kosten per dag
  storage.py      SQLite
  api.py          HTTP-API
  static/         dashboard (HTML, CSS en JavaScript, zonder bouwstap)
```

Een nieuw apparaat (zoals straks een thuisaccu) krijgt een eigen bron in
`app/sources/` met dezelfde vorm. De collector en API hoeven daar nauwelijks
voor te veranderen.
