"""HTTP-API. Open http://<host>:8002/docs voor een klikbaar overzicht."""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, StreamingResponse

from app import __version__
from app.collector import Collector
from app.config import Settings
from app.sources import build_sources
from app.sources.envoy import EnvoySource
from app.storage import Storage

Resolution = Literal["raw", "minute", "15min", "hour", "day"]


def _parse_time(value: str | None, default: float) -> int:
    if value is None or value == "":
        return int(default)
    try:
        return int(float(value))
    except ValueError:
        pass
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(400, f"Ongeldige tijd: {value}") from exc
    if dt.tzinfo is None:
        dt = dt.astimezone()  # zonder tijdzone: lokale tijd van de server
    return int(dt.timestamp())


def create_app(settings: Settings | None = None, collector: Collector | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if collector is None:
            storage = Storage(settings.data_dir / "thuisstroom.db")
            solar, meter = build_sources(settings)
            col = Collector(
                storage,
                solar,
                meter,
                solar_interval=settings.envoy_poll_seconds,
                meter_interval=settings.p1_poll_seconds,
                sample_seconds=settings.sample_seconds,
                raw_retention_days=settings.raw_retention_days,
            )
            await col.start()
            app.state.collector = col
            try:
                yield
            finally:
                await col.stop()
                storage.close()
        else:
            app.state.collector = collector
            yield

    app = FastAPI(
        title="ThuisStroom",
        version=__version__,
        description="Lokale uitlezing van zonnepanelen (Enphase) en slimme meter (P1).",
        lifespan=lifespan,
    )

    def col(request: Request) -> Collector:
        return request.app.state.collector

    @app.get("/", include_in_schema=False)
    async def root():
        return RedirectResponse("/docs")

    @app.get("/api/health", summary="Draait de app en werken de bronnen?")
    async def health(request: Request):
        c = col(request)
        sources = {k: s.to_dict()["ok"] for k, s in c.sources.items()}
        return {"status": "ok" if all(sources.values()) else "degraded", "sources": sources}

    @app.get("/api/now", summary="Huidige stand: zon, net, huisverbruik")
    async def now(request: Request):
        c = col(request)
        snap = c.build_snapshot()
        if snap.solar is None and snap.meter is None:
            raise HTTPException(503, "Nog geen metingen beschikbaar")
        return snap.to_dict()

    @app.get("/api/sources", summary="Status van elke bron")
    async def sources(request: Request):
        return {k: s.to_dict() for k, s in col(request).sources.items()}

    @app.get("/api/solar/inverters", summary="Vermogen per micro-omvormer (alleen Envoy)")
    async def inverters(request: Request):
        st = col(request).sources.get("solar")
        if st is None or not isinstance(st.source, EnvoySource):
            raise HTTPException(404, "Geen Envoy ingesteld")
        return st.source.inverter_list()

    @app.get("/api/history", summary="Historie, met energie (kWh) per blok")
    async def history(
        request: Request,
        start: str | None = Query(None, description="ISO-tijd of unix-tijd; standaard 24 uur terug"),
        end: str | None = Query(None, description="ISO-tijd of unix-tijd; standaard nu"),
        resolution: Resolution = Query("minute"),
    ):
        now_ts = time.time()
        s = _parse_time(start, now_ts - 86400)
        e = _parse_time(end, now_ts + 1)
        if e <= s:
            raise HTTPException(400, "end moet na start liggen")
        if resolution == "raw" and e - s > 2 * 86400:
            raise HTTPException(400, "Ruwe data maximaal 2 dagen per keer")
        storage = col(request).storage
        if resolution != "raw":
            await storage.rollup()  # laatste minuten meenemen
        return {
            "start": s,
            "end": e,
            "resolution": resolution,
            "points": await storage.history(s, e, resolution),
        }

    @app.get("/api/stats", summary="Database-statistieken")
    async def stats(request: Request):
        return await col(request).storage.stats()

    @app.get("/api/stream", summary="Live updates (Server-Sent Events)")
    async def stream(request: Request):
        c = col(request)
        q = c.subscribe()

        async def events():
            try:
                if c.latest:
                    yield f"data: {json.dumps(c.latest.to_dict())}\n\n"
                while True:
                    try:
                        snap = await asyncio.wait_for(q.get(), timeout=15)
                        yield f"data: {json.dumps(snap.to_dict())}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                    if await request.is_disconnected():
                        break
            finally:
                c.unsubscribe(q)

        return StreamingResponse(events(), media_type="text/event-stream")

    return app
