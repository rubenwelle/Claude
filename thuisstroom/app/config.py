"""Instellingen, gelezen uit omgevingsvariabelen (zie .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def _env_int(name: str, default: int) -> int:
    return int(_env(name, str(default)))


def _env_float(name: str, default: float) -> float:
    return float(_env(name, str(default)))


def _env_bool(name: str, default: bool) -> bool:
    return (_env(name, "1" if default else "0") or "").lower() in {"1", "true", "yes", "ja", "on"}


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    host: str
    port: int
    sample_seconds: float
    raw_retention_days: int

    # Zonnepanelen
    solar_source: str  # envoy | mock | none
    envoy_host: str
    envoy_token: str | None
    envoy_serial: str | None
    enlighten_email: str | None
    enlighten_password: str | None
    envoy_poll_seconds: float
    envoy_verify_tls: bool

    # Slimme meter
    p1_source: str  # homewizard | dsmr_serial | dsmr_tcp | mock | none
    p1_host: str | None
    p1_api_version: int
    p1_token: str | None
    p1_serial_port: str
    p1_baudrate: int
    p1_tcp_host: str | None
    p1_tcp_port: int
    p1_poll_seconds: float

    # Stroomprijzen en dashboard
    price_source: str  # energyzero | mock | none
    price_type: str  # market | market_vat | all_in | all_in_vat
    price_markup: float  # extra euro per kWh bovenop price_type
    timezone: str
    mock_history_days: float

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            data_dir=Path(_env("TS_DATA_DIR", "./data")),
            host=_env("TS_HOST", "0.0.0.0"),
            port=_env_int("TS_PORT", 8002),
            sample_seconds=_env_float("TS_SAMPLE_SECONDS", 10),
            raw_retention_days=_env_int("TS_RAW_RETENTION_DAYS", 14),
            solar_source=(_env("TS_SOLAR_SOURCE", "mock") or "mock").lower(),
            envoy_host=_env("TS_ENVOY_HOST", "envoy.local"),
            envoy_token=_env("TS_ENVOY_TOKEN"),
            envoy_serial=_env("TS_ENVOY_SERIAL"),
            enlighten_email=_env("TS_ENLIGHTEN_EMAIL"),
            enlighten_password=_env("TS_ENLIGHTEN_PASSWORD"),
            envoy_poll_seconds=_env_float("TS_ENVOY_POLL_SECONDS", 10),
            envoy_verify_tls=_env_bool("TS_ENVOY_VERIFY_TLS", False),
            p1_source=(_env("TS_P1_SOURCE", "mock") or "mock").lower(),
            p1_host=_env("TS_P1_HOST"),
            p1_api_version=_env_int("TS_P1_API_VERSION", 1),
            p1_token=_env("TS_P1_TOKEN"),
            p1_serial_port=_env("TS_P1_SERIAL_PORT", "/dev/ttyUSB0"),
            p1_baudrate=_env_int("TS_P1_BAUDRATE", 115200),
            p1_tcp_host=_env("TS_P1_TCP_HOST"),
            p1_tcp_port=_env_int("TS_P1_TCP_PORT", 8088),
            p1_poll_seconds=_env_float("TS_P1_POLL_SECONDS", 5),
            price_source=(_env("TS_PRICE_SOURCE", "energyzero") or "energyzero").lower(),
            price_type=(_env("TS_PRICE_TYPE", "all_in_vat") or "all_in_vat").lower(),
            price_markup=_env_float("TS_PRICE_MARKUP", 0.0),
            timezone=_env("TS_TIMEZONE", _env("TZ", "Europe/Amsterdam")),
            mock_history_days=_env_float("TS_MOCK_HISTORY_DAYS", 14),
        )
