"""Haalt periodiek metingen op bij alle bronnen en slaat ze op.

Elke bron heeft een eigen ophaal-lus, zodat een trage of haperende Envoy de
P1-meting niet ophoudt. Elke ``sample_seconds`` wordt de laatste stand van
alle bronnen samengevoegd tot één ``Snapshot``, opgeslagen en doorgestuurd
naar live-luisteraars (het dashboard in stap 2).
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.models import MeterReading, Snapshot, SolarReading
from app.sources.base import Source, SourceError
from app.storage import Storage

log = logging.getLogger(__name__)


@dataclass
class SourceStatus:
    kind: str
    source: Source
    interval: float
    latest: SolarReading | MeterReading | None = None
    latest_at: float = 0.0
    last_error: str | None = None
    errors: int = 0
    reads: int = 0
    task: asyncio.Task | None = field(default=None, repr=False)

    def fresh(self, now: float) -> bool:
        return self.latest is not None and now - self.latest_at < max(3 * self.interval, 30)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            **self.source.describe(),
            "interval_s": self.interval,
            "ok": self.fresh(time.monotonic()),
            "last_reading": self.latest.ts.isoformat() if self.latest else None,
            "last_error": self.last_error,
            "reads": self.reads,
            "errors": self.errors,
        }


class Collector:
    def __init__(
        self,
        storage: Storage,
        solar: Source | None,
        meter: Source | None,
        solar_interval: float = 10,
        meter_interval: float = 5,
        sample_seconds: float = 10,
        raw_retention_days: int = 14,
    ) -> None:
        self.storage = storage
        self.sample_seconds = sample_seconds
        self.raw_retention_days = raw_retention_days
        self.sources: dict[str, SourceStatus] = {}
        if solar:
            self.sources["solar"] = SourceStatus("solar", solar, solar_interval)
        if meter:
            self.sources["meter"] = SourceStatus("meter", meter, meter_interval)
        self.latest: Snapshot | None = None
        self._subscribers: set[asyncio.Queue] = set()
        self._tasks: list[asyncio.Task] = []

    # ---- levenscyclus ----------------------------------------------------

    async def start(self) -> None:
        for st in self.sources.values():
            await st.source.start()
            st.task = asyncio.create_task(self._poll(st), name=f"poll-{st.kind}")
            self._tasks.append(st.task)
        self._tasks.append(asyncio.create_task(self._sample_loop(), name="sample"))
        self._tasks.append(asyncio.create_task(self._maintenance_loop(), name="maint"))

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for st in self.sources.values():
            await st.source.close()

    # ---- lussen ----------------------------------------------------------

    async def poll_once(self, st: SourceStatus) -> None:
        try:
            st.latest = await st.source.read()  # type: ignore[attr-defined]
            st.latest_at = time.monotonic()
            st.reads += 1
            if st.last_error:
                log.info("%s werkt weer", st.kind)
            st.last_error = None
        except SourceError as exc:
            st.errors += 1
            if st.last_error != str(exc):
                log.warning("%s: %s", st.kind, exc)
            st.last_error = str(exc)
        except Exception as exc:  # noqa: BLE001 - lus mag nooit stoppen
            st.errors += 1
            st.last_error = f"{type(exc).__name__}: {exc}"
            log.exception("Onverwachte fout bij %s", st.kind)

    async def _poll(self, st: SourceStatus) -> None:
        while True:
            started = time.monotonic()
            await self.poll_once(st)
            await asyncio.sleep(max(0.5, st.interval - (time.monotonic() - started)))

    def build_snapshot(self) -> Snapshot:
        now = time.monotonic()
        solar = self.sources.get("solar")
        meter = self.sources.get("meter")
        return Snapshot(
            ts=datetime.now(timezone.utc),
            solar=solar.latest if solar and solar.fresh(now) else None,  # type: ignore[arg-type]
            meter=meter.latest if meter and meter.fresh(now) else None,  # type: ignore[arg-type]
        )

    async def sample_once(self) -> Snapshot | None:
        snap = self.build_snapshot()
        if snap.solar is None and snap.meter is None:
            return None
        self.latest = snap
        await self.storage.add(snap)
        self._publish(snap)
        return snap

    async def _sample_loop(self) -> None:
        # Even wachten zodat de eerste metingen binnen zijn.
        await asyncio.sleep(min(3, self.sample_seconds))
        while True:
            try:
                await self.sample_once()
            except Exception:  # noqa: BLE001
                log.exception("Opslaan van meting mislukt")
            await asyncio.sleep(self.sample_seconds - time.time() % self.sample_seconds)

    async def _maintenance_loop(self) -> None:
        last_prune = 0.0
        while True:
            await asyncio.sleep(60 - time.time() % 60 + 2)
            try:
                await self.storage.rollup()
                if time.time() - last_prune > 3600:
                    removed = await self.storage.prune(self.raw_retention_days)
                    if removed:
                        log.info("%d oude ruwe metingen opgeruimd", removed)
                    last_prune = time.time()
            except Exception:  # noqa: BLE001
                log.exception("Onderhoud van de database mislukt")

    # ---- live updates ----------------------------------------------------

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=10)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    def _publish(self, snap: Snapshot) -> None:
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(snap)
