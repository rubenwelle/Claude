"""Gemeenschappelijke datamodellen.

Alle bronnen (Envoy, P1-adapters, mocks) leveren deze modellen af, zodat de
rest van de app niet hoeft te weten waar de data vandaan komt. Vermogens in
watt (W), tellerstanden in kWh, gas in m3.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class SolarReading:
    """Momentopname van de zonnepanelen."""

    power_w: float
    energy_lifetime_kwh: float | None = None
    energy_today_kwh: float | None = None
    inverters_reporting: int | None = None
    ts: datetime = field(default_factory=utcnow)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["ts"] = self.ts.isoformat()
        return d


@dataclass
class MeterReading:
    """Momentopname van de slimme meter (P1).

    ``power_import_w`` en ``power_export_w`` zijn beide >= 0. ``net_power_w``
    is import min export (positief = je haalt stroom van het net).
    """

    power_import_w: float
    power_export_w: float
    energy_import_t1_kwh: float | None = None
    energy_import_t2_kwh: float | None = None
    energy_export_t1_kwh: float | None = None
    energy_export_t2_kwh: float | None = None
    tariff: int | None = None
    gas_m3: float | None = None
    voltage_l1_v: float | None = None
    voltage_l2_v: float | None = None
    voltage_l3_v: float | None = None
    power_l1_w: float | None = None
    power_l2_w: float | None = None
    power_l3_w: float | None = None
    ts: datetime = field(default_factory=utcnow)

    @property
    def net_power_w(self) -> float:
        return self.power_import_w - self.power_export_w

    @property
    def energy_import_kwh(self) -> float | None:
        return _sum_opt(self.energy_import_t1_kwh, self.energy_import_t2_kwh)

    @property
    def energy_export_kwh(self) -> float | None:
        return _sum_opt(self.energy_export_t1_kwh, self.energy_export_t2_kwh)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["ts"] = self.ts.isoformat()
        d["net_power_w"] = self.net_power_w
        d["energy_import_kwh"] = self.energy_import_kwh
        d["energy_export_kwh"] = self.energy_export_kwh
        return d


def _sum_opt(a: float | None, b: float | None) -> float | None:
    if a is None and b is None:
        return None
    return (a or 0.0) + (b or 0.0)


@dataclass
class Snapshot:
    """Gecombineerde stand van het huis op één moment."""

    ts: datetime
    solar: SolarReading | None
    meter: MeterReading | None

    @property
    def house_power_w(self) -> float | None:
        """Wat het huis verbruikt: zon + import - export.

        Alleen te berekenen als beide bronnen een waarde hebben.
        """
        if self.solar is None or self.meter is None:
            return None
        return max(0.0, self.solar.power_w + self.meter.net_power_w)

    @property
    def self_consumption_w(self) -> float | None:
        """Deel van de zonnestroom dat direct in huis wordt gebruikt."""
        if self.solar is None or self.meter is None:
            return None
        return max(0.0, self.solar.power_w - self.meter.power_export_w)

    def to_dict(self) -> dict:
        return {
            "ts": self.ts.isoformat(),
            "solar": self.solar.to_dict() if self.solar else None,
            "meter": self.meter.to_dict() if self.meter else None,
            "house_power_w": self.house_power_w,
            "self_consumption_w": self.self_consumption_w,
        }
