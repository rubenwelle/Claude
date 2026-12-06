"""Nepbronnen om de app zonder hardware te testen.

Zon en meter delen één gesimuleerd huis, zodat de cijfers kloppen met elkaar:
huisverbruik = zon + import - export.
"""

from __future__ import annotations

import math
import random
import time
from datetime import datetime, timezone

from app.models import MeterReading, SolarReading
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

    def step(self, now: datetime | None = None, force: bool = False) -> None:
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
        cloud = 0.6 + 0.4 * self.rng.random()
        self.solar_w = round(peak * sun * cloud, 1)

        base = 180 + 120 * (7 <= hour < 9) + 450 * (17 <= hour < 21)
        spike = 2000 if self.rng.random() < 0.03 else 0  # waterkoker, oven ...
        self.house_w = round(base + self.rng.uniform(-40, 80) + spike, 1)

        mono = time.monotonic()
        hours = (mono - self._last) / 3600
        self._last = mono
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


class MockSolarSource(SolarSource):
    name = "mock"

    def __init__(self, house: MockHouse) -> None:
        self.house = house

    async def read(self) -> SolarReading:
        self.house.step()
        return SolarReading(
            power_w=self.house.solar_w,
            energy_lifetime_kwh=round(self.house.solar_lifetime_kwh, 3),
            inverters_reporting=12,
            ts=datetime.now(timezone.utc),
        )


class MockMeterSource(MeterSource):
    name = "mock"

    def __init__(self, house: MockHouse) -> None:
        self.house = house

    async def read(self) -> MeterReading:
        self.house.step()
        h = self.house
        net = h.house_w - h.solar_w
        return MeterReading(
            power_import_w=round(max(net, 0.0), 1),
            power_export_w=round(max(-net, 0.0), 1),
            energy_import_t1_kwh=round(h.import_t1, 3),
            energy_import_t2_kwh=round(h.import_t2, 3),
            energy_export_t1_kwh=round(h.export_t1, 3),
            energy_export_t2_kwh=round(h.export_t2, 3),
            tariff=h.tariff,
            gas_m3=round(h.gas_m3, 3),
            voltage_l1_v=round(230 + h.rng.uniform(-3, 5), 1),
            power_l1_w=round(net, 1),
            ts=datetime.now(timezone.utc),
        )
