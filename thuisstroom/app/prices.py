"""Dynamische stroomprijzen (day-ahead).

Bron: de openbare API van EnergyZero (geen sleutel nodig). Die geeft per
kwartier vier prijzen in euro per kWh:

* ``market``      kale beursprijs (EPEX day-ahead), excl. btw
* ``market_vat``  beursprijs incl. btw
* ``all_in``      beursprijs + energiebelasting + inkoopvergoeding, excl. btw
* ``all_in_vat``  idem incl. btw: wat je met een dynamisch contract ongeveer
                  per kWh betaalt (Zonneplan rekent een iets andere opslag;
                  het verschil stel je in met ``TS_PRICE_MARKUP``)

De prijzen voor morgen komen rond 13:00 uit. De ``PriceService`` haalt alleen
op wat nog ontbreekt en bewaart alles in SQLite, zodat ook oude dagen later
nog met de juiste prijs doorgerekend kunnen worden.
"""

from __future__ import annotations

import asyncio
import logging
import math
import random
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from datetime import time as dtime
from zoneinfo import ZoneInfo

import httpx

log = logging.getLogger(__name__)

PRICE_TYPES = ("market", "market_vat", "all_in", "all_in_vat")
VAT = 0.21

# Namen in de EnergyZero-API -> onze namen
_EZ_STREAMS = {
    "base": "market",
    "base_with_vat": "market_vat",
    "all_in": "all_in",
    "all_in_with_vat": "all_in_vat",
}
EZ_URL = "https://public.api.energyzero.nl/public/v1/prices"


class PriceError(Exception):
    """Prijzen konden (tijdelijk) niet worden opgehaald."""


@dataclass
class PricePoint:
    start: int  # unix-tijd
    end: int
    market: float | None = None
    market_vat: float | None = None
    all_in: float | None = None
    all_in_vat: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _parse_utc(value: str) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def parse_energyzero(payload: dict) -> list[PricePoint]:
    """Zet een antwoord van EnergyZero om in ``PricePoint``s."""
    points: dict[int, PricePoint] = {}
    for stream, field in _EZ_STREAMS.items():
        for item in payload.get(stream) or []:
            try:
                start = _parse_utc(item["start"])
                end = _parse_utc(item["end"])
                value = float(item["price"]["value"])
            except (KeyError, TypeError, ValueError):
                continue
            p = points.setdefault(start, PricePoint(start, end))
            setattr(p, field, value)
    return sorted(points.values(), key=lambda p: p.start)


class PriceSource:
    name = "none"

    async def fetch(self, day: date) -> list[PricePoint]:
        """Prijzen rond ``day`` (mag ook de dag ervoor en erna bevatten)."""
        raise NotImplementedError

    async def close(self) -> None:
        pass


class EnergyZeroPrices(PriceSource):
    name = "energyzero"

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client or httpx.AsyncClient(
            timeout=20, headers={"User-Agent": "ThuisStroom", "Accept": "application/json"}
        )

    async def fetch(self, day: date) -> list[PricePoint]:
        params = {
            "energyType": "ENERGY_TYPE_ELECTRICITY",
            "date": day.strftime("%d-%m-%Y"),
            "interval": "INTERVAL_QUARTER",
        }
        try:
            r = await self._client.get(EZ_URL, params=params)
        except httpx.HTTPError as exc:
            raise PriceError(f"EnergyZero niet bereikbaar: {exc}") from exc
        if r.status_code == 404:
            return []
        if r.status_code >= 400:
            raise PriceError(f"EnergyZero gaf HTTP {r.status_code}")
        try:
            return parse_energyzero(r.json())
        except ValueError as exc:
            raise PriceError("Onleesbaar antwoord van EnergyZero") from exc

    async def close(self) -> None:
        await self._client.aclose()


class MockPrices(PriceSource):
    """Nepprijzen met een herkenbaar dagpatroon: goedkoop 's nachts en rond
    het middaguur (veel zon), duur in de ochtend- en avondspits. Morgen komt
    pas 'beschikbaar' na 13:00, net als in het echt."""

    name = "mock"

    def __init__(self, tz: ZoneInfo, now=None) -> None:
        self.tz = tz
        self._now = now or (lambda: datetime.now(tz))

    def day_points(self, day: date) -> list[PricePoint]:
        rng = random.Random(day.toordinal())
        level = rng.uniform(0.07, 0.13)
        start = int(datetime.combine(day, dtime(0), self.tz).timestamp())
        out = []
        for q in range(100):
            t = datetime.fromtimestamp(start + 900 * q, self.tz)
            if t.date() != day:  # zomertijdwissel: 92 of 100 kwartieren
                break
            h = t.hour + t.minute / 60
            shape = (
                0.06 * math.exp(-((h - 8) ** 2) / 2)
                + 0.10 * math.exp(-((h - 18.5) ** 2) / 3)
                - 0.07 * math.exp(-((h - 13) ** 2) / 4)
                - 0.02 * (h < 5)
            )
            market = round(level + shape + rng.uniform(-0.008, 0.008), 5)
            all_in = round(market + 0.1108, 5)  # energiebelasting + opslag
            ts = int(t.timestamp())
            out.append(
                PricePoint(
                    ts,
                    ts + 900,
                    market,
                    round(market * (1 + VAT), 5),
                    all_in,
                    round(all_in * (1 + VAT), 5),
                )
            )
        return out

    async def fetch(self, day: date) -> list[PricePoint]:
        now = self._now()
        days = [day - timedelta(days=1), day, day + timedelta(days=1)]
        last_known = now.date() + timedelta(days=1 if now.hour >= 13 else 0)
        return [p for d in days if d <= last_known for p in self.day_points(d)]


def build_price_source(name: str, tz: ZoneInfo) -> PriceSource | None:
    if name == "energyzero":
        return EnergyZeroPrices()
    if name == "mock":
        return MockPrices(tz)
    if name == "none":
        return None
    raise ValueError(f"Onbekende TS_PRICE_SOURCE: {name}")


class PriceService:
    """Houdt de prijzen van vandaag en morgen bij in de database."""

    def __init__(
        self,
        storage,
        source: PriceSource | None,
        tz: ZoneInfo,
        price_type: str = "all_in_vat",
        markup: float = 0.0,
    ) -> None:
        if price_type not in PRICE_TYPES:
            raise ValueError(f"Onbekende TS_PRICE_TYPE: {price_type}")
        self.storage = storage
        self.source = source
        self.tz = tz
        self.price_type = price_type
        self.markup = markup
        self.last_error: str | None = None
        self.last_fetch: datetime | None = None
        self._task: asyncio.Task | None = None

    # ---- ophalen ---------------------------------------------------------

    def _day_bounds(self, day: date) -> tuple[int, int]:
        s = datetime.combine(day, dtime(0), self.tz)
        e = datetime.combine(day + timedelta(days=1), dtime(0), self.tz)
        return int(s.timestamp()), int(e.timestamp())

    async def _complete(self, day: date) -> bool:
        s, e = self._day_bounds(day)
        covered = await self.storage.price_coverage(s, e)
        return covered >= e - s

    async def refresh(self, now: datetime | None = None) -> int:
        """Haal ontbrekende prijzen op. Geeft het aantal opgeslagen punten."""
        if self.source is None:
            return 0
        now = now or datetime.now(self.tz)
        today = now.date()
        want_tomorrow = now.hour >= 13
        if await self._complete(today) and (
            not want_tomorrow or await self._complete(today + timedelta(days=1))
        ):
            return 0
        try:
            points = await self.source.fetch(today)
        except PriceError as exc:
            if self.last_error != str(exc):
                log.warning("Prijzen: %s", exc)
            self.last_error = str(exc)
            return 0
        self.last_error = None
        self.last_fetch = now
        if points:
            await self.storage.save_prices(points)
        return len(points)

    async def _loop(self) -> None:
        while True:
            try:
                await self.refresh()
            except Exception:  # noqa: BLE001 - lus mag nooit stoppen
                log.exception("Ophalen van prijzen mislukt")
            # Elk kwartier kijken; er wordt alleen iets opgehaald als het ontbreekt.
            await asyncio.sleep(900)

    async def start(self) -> None:
        if self.source is not None:
            self._task = asyncio.create_task(self._loop(), name="prices")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        if self.source:
            await self.source.close()

    # ---- lezen -----------------------------------------------------------

    def price_of(self, p: dict | PricePoint) -> float | None:
        d = p if isinstance(p, dict) else p.to_dict()
        v = d.get(self.price_type)
        return None if v is None else round(v + self.markup, 5)

    async def points(self, start: int, end: int) -> list[dict]:
        rows = await self.storage.prices(start, end)
        return [
            {"start": r["start"], "end": r["end"], "price": self.price_of(r)}
            | {k: r[k] for k in PRICE_TYPES}
            for r in rows
        ]

    async def day(self, day: date) -> list[dict]:
        s, e = self._day_bounds(day)
        return await self.points(s, e)

    def describe(self) -> dict:
        return {
            "source": self.source.name if self.source else "none",
            "price_type": self.price_type,
            "markup": self.markup,
            "last_error": self.last_error,
            "last_fetch": self.last_fetch.isoformat() if self.last_fetch else None,
        }


def price_at(points: list[dict], ts: int) -> float | None:
    """Prijs van het blok waar ``ts`` in valt (``points`` gesorteerd op start)."""
    lo, hi = 0, len(points)
    while lo < hi:
        mid = (lo + hi) // 2
        if points[mid]["start"] <= ts:
            lo = mid + 1
        else:
            hi = mid
    if lo and points[lo - 1]["start"] <= ts < points[lo - 1]["end"]:
        return points[lo - 1]["price"]
    return None
