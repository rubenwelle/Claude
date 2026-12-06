import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.collector import Collector
from app.config import Settings
from app.models import MeterReading, Snapshot, SolarReading
from app.sources.mock import MockHouse, MockMeterSource, MockSolarSource
from app.storage import Storage


def snap(ts: int, solar_w: float, imp_w: float, exp_w: float, imp_kwh: float, exp_kwh: float):
    t = datetime.fromtimestamp(ts, timezone.utc)
    return Snapshot(
        ts=t,
        solar=SolarReading(power_w=solar_w, energy_lifetime_kwh=1000 + exp_kwh, ts=t),
        meter=MeterReading(
            power_import_w=imp_w,
            power_export_w=exp_w,
            energy_import_t1_kwh=imp_kwh,
            energy_import_t2_kwh=0,
            energy_export_t1_kwh=exp_kwh,
            energy_export_t2_kwh=0,
            ts=t,
        ),
    )


def test_house_power():
    s = snap(0, 2000, 0, 1500, 0, 0)
    assert s.house_power_w == 500
    assert s.self_consumption_w == 500


async def test_rollup_and_hourly_energy(tmp_path):
    st = Storage(tmp_path / "db.sqlite")
    base = 1_800_000_000 - 1_800_000_000 % 3600  # heel uur
    # Twee uur lang elke 10 s; import loopt 1 kWh per uur op.
    for i in range(0, 7200, 10):
        await st.add(snap(base + i, 1000, 500, 0, 100 + i / 3600, 50))
    await st.rollup(base + 7200)
    hours = await st.history(base, base + 7200, "hour")
    assert len(hours) == 2
    assert hours[0]["import_w"] == 500
    assert hours[1]["import_kwh"] == pytest.approx(1.0, abs=0.01)
    assert hours[1]["export_kwh"] == 0
    minutes = await st.history(base, base + 600, "minute")
    assert len(minutes) == 10
    assert (await st.stats())["minutes"]["count"] == 120
    st.close()


async def test_prune(tmp_path):
    st = Storage(tmp_path / "db.sqlite")
    await st.add(snap(int(time.time()) - 30 * 86400, 0, 0, 0, 1, 1))
    await st.add(snap(int(time.time()), 0, 0, 0, 1, 1))
    assert await st.prune(14) == 1
    st.close()


def test_api_with_mock_sources(tmp_path):
    house = MockHouse(seed=1)
    storage = Storage(tmp_path / "db.sqlite")
    col = Collector(storage, MockSolarSource(house), MockMeterSource(house))
    settings = Settings.from_env()
    app = create_app(settings, collector=col)

    import asyncio

    async def prime():
        for s in col.sources.values():
            await col.poll_once(s)
        await col.sample_once()

    with TestClient(app) as client:
        asyncio.run(prime())
        now = client.get("/api/now").json()
        assert now["house_power_w"] is not None
        assert now["house_power_w"] == pytest.approx(
            now["solar"]["power_w"] + now["meter"]["net_power_w"], abs=0.2
        )
        assert client.get("/api/health").json()["status"] == "ok"
        assert set(client.get("/api/sources").json()) == {"solar", "meter"}
        raw = client.get("/api/history", params={"resolution": "raw"}).json()
        assert len(raw["points"]) == 1
        assert client.get("/api/history", params={"start": "x"}).status_code == 400
        assert client.get("/api/solar/inverters").status_code == 404
