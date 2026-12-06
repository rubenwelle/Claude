import base64
import json
import time

import httpx
import pytest

from app.sources.base import SourceError
from app.sources.envoy import EnvoySource
from app.sources.envoy_auth import (
    EnvoyTokenManager,
    jwt_expiry,
    parse_serial_from_info,
    token_is_fresh,
)


def make_jwt(exp: float) -> str:
    def b64(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

    return f"{b64({'alg': 'ES256'})}.{b64({'exp': exp})}.sig"


def test_jwt_expiry_and_freshness():
    now = time.time()
    assert jwt_expiry(make_jwt(1234)) == 1234
    assert token_is_fresh(make_jwt(now + 30 * 86400))
    assert not token_is_fresh(make_jwt(now + 86400))
    assert not token_is_fresh(None)


def test_parse_serial():
    assert parse_serial_from_info("<envoy_info><device><sn>122312345678</sn>") == "122312345678"


async def test_read_production_with_token(tmp_path):
    token = make_jwt(time.time() + 300 * 86400)
    now = time.time()

    def handler(request: httpx.Request):
        assert request.headers["authorization"] == f"Bearer {token}"
        if request.url.path == "/api/v1/production":
            return httpx.Response(
                200,
                json={"wattsNow": 2345, "wattHoursToday": 4200, "wattHoursLifetime": 12345678},
            )
        if request.url.path == "/api/v1/production/inverters":
            return httpx.Response(
                200,
                json=[
                    {"serialNumber": "1", "lastReportDate": now - 60, "lastReportWatts": 200},
                    {"serialNumber": "2", "lastReportDate": now - 7200, "lastReportWatts": 0},
                ],
            )
        return httpx.Response(404)

    tm = EnvoyTokenManager(tmp_path / "t.json", static_token=token)
    src = EnvoySource("envoy.local", tm, transport=httpx.MockTransport(handler))
    r = await src.read()
    assert r.power_w == 2345
    assert r.energy_today_kwh == 4.2
    assert r.energy_lifetime_kwh == 12345.678
    assert r.inverters_reporting == 1
    assert len(src.inverter_list()) == 2


async def test_401_without_credentials_gives_clear_error(tmp_path):
    tm = EnvoyTokenManager(tmp_path / "t.json")
    src = EnvoySource(
        "envoy.local", tm, transport=httpx.MockTransport(lambda r: httpx.Response(401))
    )
    with pytest.raises(SourceError, match="401"):
        await src.read()
