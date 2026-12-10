from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.collector import Collector
from app.config import Settings
from app.energy import daily_totals
from app.models import MeterReading, Snapshot, SolarReading
from app.prices import (
    EnergyZeroPrices,
    MockPrices,
    PricePoint,
    PriceService,
    parse_energyzero,
    price_at,
)
from app.storage import Storage

TZ = ZoneInfo("Europe/Amsterdam")

# Ingekort antwoord van public.api.energyzero.nl (december 2026)
EZ_SAMPLE = {
    "interval": "RESPONSE_INTERVAL_QUARTER",
    "range": {"start": "2026-12-04T23:00:00Z", "end": "2026-12-07T23:00:00Z"},
    "base": [
        {
            "start": "2026-12-04T23:00:00Z",
            "end": "2026-12-04T23:15:00Z",
            "price": {"value": "0.25922"},
        },
        {
            "start": "2026-12-04T23:15:00Z",
            "end": "2026-12-04T23:30:00Z",
            "price": {"value": "0.24983"},
        },
    ],
    "base_with_vat": [
        {
            "start": "2026-12-04T23:00:00Z",
            "end": "2026-12-04T23:15:00Z",
            "price": {"value": "0.3136562"},
        },
    ],
    "all_in": [
        {
            "start": "2026-12-04T23:00:00Z",
            "end": "2026-12-04T23:15:00Z",
            "price": {"value": "0.35083"},
        },
    ],
    "all_in_with_vat": [
        {
            "start": "2026-12-04T23:00:00Z",
            "end": "2026-12-04T23:15:00Z",
            "price": {"value": "0.4245043"},
        },
        {
            "start": "2026-12-04T23:15:00Z",
            "end": "2026-12-04T23:30:00Z",
            "price": {"value": "oeps"},
        },
    ],
}


def test_parse_energyzero():
    pts = parse_energyzero(EZ_SAMPLE)
    assert len(pts) == 2
    p = pts[0]
    assert p.start == int(datetime(2026, 12, 4, 23, tzinfo=timezone.utc).timestamp())
    assert p.end - p.start == 900
    assert (p.market, p.market_vat, p.all_in, p.all_in_vat) == (
        0.25922,
        0.3136562,
        0.35083,
        0.4245043,
    )
    assert pts[1].all_in_vat is None and pts[1].market == 0.24983


async def test_energyzero_request():
    seen = {}

    def handler(request: httpx.Request):
        seen.update(request.url.params)
        return httpx.Response(200, json=EZ_SAMPLE)

    src = EnergyZeroPrices(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    pts = await src.fetch(date(2026, 12, 5))
    assert seen == {
        "energyType": "ENERGY_TYPE_ELECTRICITY",
        "date": "05-12-2026",
        "interval": "INTERVAL_QUARTER",
    }
    assert len(pts) == 2
    await src.close()


def test_mock_prices_tomorrow_after_13():
    morning = MockPrices(TZ, now=lambda: datetime(2026, 12, 6, 10, tzinfo=TZ))
    evening = MockPrices(TZ, now=lambda: datetime(2026, 12, 6, 14, tzinfo=TZ))
    import asyncio

    a = asyncio.run(morning.fetch(date(2026, 12, 6)))
    b = asyncio.run(evening.fetch(date(2026, 12, 6)))
    assert len(a) == 2 * 96 and len(b) == 3 * 96
    # Zomertijdwissel: 23 uur = 92 kwartieren
    assert len(morning.day_points(date(2026, 3, 29))) == 92


async def test_price_service_fetches_only_missing(tmp_path):
    st = Storage(tmp_path / "db.sqlite")
    calls = []

    class Counting(MockPrices):
        async def fetch(self, day):
            calls.append(day)
            return await super().fetch(day)

    now = datetime(2026, 12, 6, 14, tzinfo=TZ)
    ps = PriceService(st, Counting(TZ, now=lambda: now), TZ, "all_in_vat", markup=0.01)
    assert await ps.refresh(now) == 3 * 96
    assert await ps.refresh(now) == 0  # alles al binnen
    assert len(calls) == 1
    today = await ps.day(date(2026, 12, 6))
    assert len(today) == 96
    assert today[0]["price"] == pytest.approx(today[0]["all_in_vat"] + 0.01)
    assert price_at(today, today[5]["start"] + 100) == today[5]["price"]
    assert price_at(today, today[-1]["end"] + 1) is None
    st.close()


def snap(ts, imp_kwh, exp_kwh, solar_kwh):
    t = datetime.fromtimestamp(ts, timezone.utc)
    return Snapshot(
        ts=t,
        solar=SolarReading(power_w=0, energy_lifetime_kwh=solar_kwh, ts=t),
        meter=MeterReading(
            power_import_w=0,
            power_export_w=0,
            energy_import_t1_kwh=imp_kwh,
            energy_import_t2_kwh=0,
            energy_export_t1_kwh=exp_kwh,
            energy_export_t2_kwh=0,
            ts=t,
        ),
    )


async def test_daily_totals_and_costs(tmp_path):
    st = Storage(tmp_path / "db.sqlite")
    day = date(2026, 12, 6)
    start = int(datetime(2026, 12, 6, tzinfo=TZ).timestamp())
    # Twee uur: eerste uur 1 kWh afname, tweede uur 0,5 kWh teruglevering.
    snaps = []
    for i in range(0, 7201, 60):
        imp = 10 + min(i, 3600) / 3600
        exp = 5 + max(0, i - 3600) / 3600 * 0.5
        snaps.append(snap(start + i, imp, exp, 100 + i / 7200))
    await st.add_many(snaps)
    await st.rollup(start + 7300)
    # Prijs 0,30 in uur 1, 0,10 in uur 2
    await st.save_prices(
        [
            PricePoint(start + q * 900, start + (q + 1) * 900, all_in_vat=0.30 if q < 4 else 0.10)
            for q in range(96)
        ]
    )
    ps = PriceService(st, None, TZ)
    [d] = await daily_totals(st, ps, TZ, day, 1)
    assert d["import_kwh"] == pytest.approx(1.0, abs=0.02)
    assert d["export_kwh"] == pytest.approx(0.5, abs=0.02)
    assert d["solar_kwh"] == pytest.approx(1.0, abs=0.02)
    assert d["house_kwh"] == pytest.approx(1.5, abs=0.05)
    assert d["import_cost"] == pytest.approx(0.30, abs=0.01)
    assert d["export_revenue"] == pytest.approx(0.05, abs=0.01)
    assert d["net_cost"] == pytest.approx(0.25, abs=0.01)
    assert d["priced"]
    st.close()


def test_dashboard_and_price_api(tmp_path):
    st = Storage(tmp_path / "db.sqlite")
    col = Collector(st, None, None)
    ps = PriceService(st, MockPrices(TZ), TZ)
    app = create_app(Settings.from_env(), collector=col, prices=ps)
    with TestClient(app) as client:
        import asyncio

        asyncio.run(ps.refresh())
        html = client.get("/")
        assert html.status_code == 200 and "ThuisStroom" in html.text
        assert client.get("/static/app.js").status_code == 200
        r = client.get("/api/prices").json()
        assert len(r["points"]) >= 92
        assert r["current"] is not None
        assert r["price_type"] == "all_in_vat"
        assert client.get("/api/prices", params={"date": "gisteren"}).status_code == 400
        days = client.get("/api/days", params={"days": 3}).json()["days"]
        assert len(days) == 3
        assert days[-1]["date"] == datetime.now(TZ).date().isoformat()
    st.close()


def test_mock_backfill_counters_keep_rising():
    from app.sources.mock import MockHouse

    h = MockHouse(seed=2)
    snaps = h.backfill(1)
    assert 1440 <= len(snaps) <= 1441
    imp = [s.meter.energy_import_kwh for s in snaps]
    assert imp == sorted(imp)
    assert h.import_t1 + h.import_t2 == pytest.approx(imp[-1], abs=0.01)
