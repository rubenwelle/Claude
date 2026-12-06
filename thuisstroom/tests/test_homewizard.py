import httpx
import pytest

from app.sources.base import SourceError
from app.sources.homewizard import HomeWizardSource, parse_homewizard

V1 = {
    "active_tariff": 1,
    "total_power_import_t1_kwh": 100.5,
    "total_power_import_t2_kwh": 200.25,
    "total_power_export_t1_kwh": 10.0,
    "total_power_export_t2_kwh": 20.0,
    "active_power_w": -850,
    "active_power_l1_w": -850,
    "active_voltage_l1_v": 231.2,
    "total_gas_m3": 1500.5,
}

V2 = {
    "power_w": 420,
    "energy_import_t1_kwh": 1.0,
    "energy_import_t2_kwh": 2.0,
    "energy_export_t1_kwh": 0.5,
    "energy_export_t2_kwh": 0.5,
    "tariff": 2,
    "external": [{"type": "gas_meter", "value": 99.9, "unit": "m3"}],
}


def test_parse_v1_export():
    r = parse_homewizard(V1)
    assert r.power_import_w == 0 and r.power_export_w == 850
    assert r.energy_import_kwh == 300.75
    assert r.gas_m3 == 1500.5 and r.tariff == 1


def test_parse_v2():
    r = parse_homewizard(V2)
    assert r.power_import_w == 420 and r.power_export_w == 0
    assert r.energy_export_kwh == 1.0 and r.gas_m3 == 99.9


async def test_source_v1_and_disabled_api():
    def handler(request: httpx.Request):
        assert request.url.path == "/api/v1/data"
        return httpx.Response(200, json=V1)

    src = HomeWizardSource("p1.local", transport=httpx.MockTransport(handler))
    assert (await src.read()).power_export_w == 850

    off = HomeWizardSource(
        "p1.local", transport=httpx.MockTransport(lambda r: httpx.Response(403))
    )
    with pytest.raises(SourceError, match="Lokale API"):
        await off.read()


async def test_source_v2_sends_token():
    def handler(request: httpx.Request):
        assert request.url.path == "/api/measurement"
        assert request.headers["authorization"] == "Bearer abc"
        assert request.headers["x-api-version"] == "2"
        return httpx.Response(200, json=V2)

    src = HomeWizardSource("p1.local", 2, "abc", transport=httpx.MockTransport(handler))
    assert (await src.read()).power_import_w == 420
