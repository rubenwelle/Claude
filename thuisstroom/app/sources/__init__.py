"""Kiest de juiste bronnen op basis van de instellingen."""

from __future__ import annotations

from app.config import Settings
from app.sources.base import MeterSource, SolarSource, SourceError
from app.sources.mock import MockHouse, MockMeterSource, MockSolarSource

__all__ = ["build_sources", "SourceError", "SolarSource", "MeterSource"]


def build_sources(settings: Settings) -> tuple[SolarSource | None, MeterSource | None]:
    house = MockHouse()
    solar: SolarSource | None
    meter: MeterSource | None

    if settings.solar_source == "envoy":
        from app.sources.envoy import build_envoy

        solar = build_envoy(settings)
    elif settings.solar_source == "mock":
        solar = MockSolarSource(house)
    elif settings.solar_source == "none":
        solar = None
    else:
        raise ValueError(f"Onbekende TS_SOLAR_SOURCE: {settings.solar_source}")

    if settings.p1_source == "homewizard":
        from app.sources.homewizard import HomeWizardSource

        meter = HomeWizardSource(settings.p1_host, settings.p1_api_version, settings.p1_token)
    elif settings.p1_source == "dsmr_serial":
        from app.sources.dsmr import DsmrSerialSource

        meter = DsmrSerialSource(settings.p1_serial_port, settings.p1_baudrate)
    elif settings.p1_source == "dsmr_tcp":
        from app.sources.dsmr import DsmrTcpSource

        if not settings.p1_tcp_host:
            raise ValueError("TS_P1_TCP_HOST is verplicht voor dsmr_tcp")
        meter = DsmrTcpSource(settings.p1_tcp_host, settings.p1_tcp_port)
    elif settings.p1_source == "mock":
        meter = MockMeterSource(house)
    elif settings.p1_source == "none":
        meter = None
    else:
        raise ValueError(f"Onbekende TS_P1_SOURCE: {settings.p1_source}")

    return solar, meter
