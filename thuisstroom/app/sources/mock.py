"""Nepbronnen om de app zonder hardware te testen.

Zon en meter delen één gesimuleerd huis, zodat de cijfers kloppen met elkaar:
huisverbruik = zon + import - export.
"""

from __future__ import annotations

import math
import random
import time
from datetime import datetime, timezone

from app.models import MeterReading, Snapshot, SolarReading
from app.sources.base import MeterSource, SolarSource


class MockHouse:
    def __init__(self, peak_solar_w: float = 3600, seed: int | None = None) -> None:
        self.peak_solar_w = peak_solar_w
        self.rng = random.Random(seed)
        self.solar_lifetime_kwh = 12_345.0
        self.import_t1, self.import_t2 = 4_321.0, 3_210.0
        self.export_t1, self.export_t2 = 1_234.0, 2_345.0
        self.gas_m3 = 2_500.0
        self._last = time.monotonic()
        self.solar_w = 0.0
        self.house_w = 0.0
        self.tariff = 2
        self._stepped = False
        self._spike_until = 0.0
        self._spike_w = 0.0

    def step(
        self, now: datetime | None = None, force: bool = False, hours: float | None = None
    ) -> None:
        # Zon- en meterbron roepen dit allebei aan; één keer per seconde is genoeg.
        if not force and time.monotonic() - self._last < 1 and self._stepped:
            return
        self._stepped = True
        now = now or datetime.now().astimezone()
        hour = now.hour + now.minute / 60
        # Zon: dag van ~8 tot ~17 in de winter, ~5 tot ~22 in de zomer.
        season = math.cos((now.timetuple().tm_yday - 172) / 365 * 2 * math.pi)  # 1 = zomer
        half_day = 4.0 + 4.0 * (season + 1) / 2
        x = (hour - 13.0) / half_day
        sun = max(0.0, math.cos(x * math.pi / 2)) if abs(x) < 1 else 0.0
        peak = self.peak_solar_w * (0.35 + 0.65 * (season + 1) / 2)
        # Elke dag ander weer: van zwaar bewolkt tot zonnig.
        weather = 0.25 + 0.75 * random.Random(now.date().toordinal()).random()
        cloud = weather * (0.75 + 0.25 * self.rng.random())
        self.solar_w = round(peak * sun * cloud, 1)

        base = 180 + 120 * (7 <= hour < 9) + 450 * (17 <= hour < 21)
        mono = time.monotonic()
        if hours is None:
            hours = (mono - self._last) / 3600
        self._last = mono

        # Af en toe een grote verbruiker (waterkoker, oven, wasmachine): gemiddeld
        # eens per twee uur overdag, een paar minuten lang.
        t = now.timestamp()
        awake = 7 <= hour < 23
        if t >= self._spike_until and awake and self.rng.random() < 1 - math.exp(-hours / 2):
            self._spike_until = t + self.rng.uniform(120, 600)
            self._spike_w = self.rng.choice([1800, 2000, 2200, 1200])
        spike = self._spike_w if t < self._spike_until else 0
        self.house_w = round(base + self.rng.uniform(-40, 80) + spike, 1)
        net = self.house_w - self.solar_w
        low = now.weekday() >= 5 or hour < 7 or hour >= 23  # dal/laagtarief = T1
        self.solar_lifetime_kwh += self.solar_w * hours / 1000
        if net >= 0:
            if low:
                self.import_t1 += net * hours / 1000
            else:
                self.import_t2 += net * hours / 1000
        elif low:
            self.export_t1 += -net * hours / 1000
        else:
            self.export_t2 += -net * hours / 1000
        self.gas_m3 += 0.0003 * self.rng.random()
        self.tariff = 1 if low else 2

    def solar_reading(self, ts: datetime) -> SolarReading:
        return SolarReading(
            power_w=self.solar_w,
            energy_lifetime_kwh=round(self.solar_lifetime_kwh, 3),
            inverters_reporting=12,
            ts=ts,
        )

    def meter_reading(self, ts: datetime) -> MeterReading:
        net = self.house_w - self.solar_w
        return MeterReading(
            power_import_w=round(max(net, 0.0), 1),
            power_export_w=round(max(-net, 0.0), 1),
            energy_import_t1_kwh=round(self.import_t1, 3),
            energy_import_t2_kwh=round(self.import_t2, 3),
            energy_export_t1_kwh=round(self.export_t1, 3),
            energy_export_t2_kwh=round(self.export_t2, 3),
            tariff=self.tariff,
            gas_m3=round(self.gas_m3, 3),
            voltage_l1_v=round(230 + self.rng.uniform(-3, 5), 1),
            power_l1_w=round(net, 1),
            ts=ts,
        )

    def backfill(self, days: float, end: float | None = None, step_s: int = 60) -> list[Snapshot]:
        """Verzin ``days`` dagen historie tot ``end``, zodat het dashboard meteen
        grafieken laat zien. De tellerstanden lopen daarna gewoon door."""
        end = int(end or time.time())
        start = end - int(days * 86400)
        start -= start % step_s
        out = []
        for ts in range(start, end, step_s):
            t = datetime.fromtimestamp(ts, timezone.utc)
            self.step(now=t.astimezone(), force=True, hours=step_s / 3600)
            out.append(Snapshot(ts=t, solar=self.solar_reading(t), meter=self.meter_reading(t)))
        self._last = time.monotonic()
        return out


class MockSolarSource(SolarSource):
    name = "mock"

    def __init__(self, house: MockHouse) -> None:
        self.house = house

    async def read(self) -> SolarReading:
        self.house.step()
        return self.house.solar_reading(datetime.now(timezone.utc))


class MockMeterSource(MeterSource):
    name = "mock"

    def __init__(self, house: MockHouse) -> None:
        self.house = house

    async def read(self) -> MeterReading:
        self.house.step()
        return self.house.meter_reading(datetime.now(timezone.utc))
