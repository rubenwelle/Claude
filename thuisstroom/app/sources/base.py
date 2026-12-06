"""Basisklassen voor databronnen.

Een bron heeft één taak: op verzoek de laatste meting teruggeven. Nieuwe
hardware (bijvoorbeeld later een thuisaccu) krijgt een eigen bron die dezelfde
vorm volgt, zodat de collector en de API niet hoeven te veranderen.
"""

from __future__ import annotations

import abc

from app.models import MeterReading, SolarReading


class SourceError(Exception):
    """De bron kon (tijdelijk) geen meting leveren."""


class Source(abc.ABC):
    name: str = "source"

    async def start(self) -> None:  # pragma: no cover - standaard niets
        """Verbinding opzetten of achtergrondtaak starten."""

    async def close(self) -> None:  # pragma: no cover - standaard niets
        """Verbinding netjes sluiten."""

    def describe(self) -> dict:
        """Korte, veilige omschrijving voor /api/sources (geen wachtwoorden)."""
        return {"type": self.name}


class SolarSource(Source):
    @abc.abstractmethod
    async def read(self) -> SolarReading: ...


class MeterSource(Source):
    @abc.abstractmethod
    async def read(self) -> MeterReading: ...
