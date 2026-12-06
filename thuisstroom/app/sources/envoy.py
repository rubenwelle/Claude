"""Enphase Envoy / IQ Gateway: lokale uitlezing van de micro-omvormers."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from app.models import SolarReading
from app.sources.base import SolarSource, SourceError
from app.sources.envoy_auth import EnvoyTokenManager

log = logging.getLogger(__name__)

# Een omvormer die langer dan dit niets meldde, telt niet als 'actief'.
INVERTER_STALE_SECONDS = 20 * 60


class EnvoySource(SolarSource):
    name = "envoy"

    def __init__(
        self,
        host: str,
        tokens: EnvoyTokenManager,
        verify_tls: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.host = host
        self.tokens = tokens
        base = host if host.startswith("http") else f"https://{host}"
        # De Envoy gebruikt een zelfondertekend certificaat, daarom standaard
        # geen TLS-controle. Het verkeer blijft binnen je thuisnetwerk.
        self.client = httpx.AsyncClient(
            base_url=base, verify=verify_tls, timeout=15, transport=transport
        )
        self.inverters: list[dict] = []

    def describe(self) -> dict:
        return {
            "type": self.name,
            "host": self.host,
            "token": "ingesteld" if self.tokens.token else "geen",
            "auto_token": self.tokens.can_fetch,
        }

    async def close(self) -> None:
        await self.client.aclose()

    async def _get(self, path: str) -> httpx.Response:
        token = await self.tokens.ensure(self.client)
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        resp = await self.client.get(path, headers=headers)
        if resp.status_code == 401 and token:
            # Sommige firmware wil eerst een sessie via check_jwt.
            await self.client.get("/auth/check_jwt", headers=headers)
            resp = await self.client.get(path, headers=headers)
        if resp.status_code == 401 and self.tokens.can_fetch:
            token = await self.tokens.refresh(self.client)
            headers = {"Authorization": f"Bearer {token}"}
            resp = await self.client.get(path, headers=headers)
        if resp.status_code == 401:
            raise SourceError(
                "Envoy weigert toegang (401). Zet TS_ENVOY_TOKEN of je Enlighten-login."
            )
        resp.raise_for_status()
        return resp

    async def read(self) -> SolarReading:
        try:
            prod = (await self._get("/api/v1/production")).json()
        except httpx.HTTPError as exc:
            raise SourceError(f"Envoy niet bereikbaar: {exc}") from exc

        reporting = None
        try:
            self.inverters = (await self._get("/api/v1/production/inverters")).json()
            now = time.time()
            reporting = sum(
                1
                for inv in self.inverters
                if now - float(inv.get("lastReportDate", 0)) < INVERTER_STALE_SECONDS
            )
        except (httpx.HTTPError, SourceError, ValueError) as exc:
            log.debug("Omvormerlijst niet beschikbaar: %s", exc)

        return SolarReading(
            power_w=max(0.0, float(prod.get("wattsNow", 0))),
            energy_lifetime_kwh=_wh_to_kwh(prod.get("wattHoursLifetime")),
            energy_today_kwh=_wh_to_kwh(prod.get("wattHoursToday")),
            inverters_reporting=reporting,
            ts=datetime.now(timezone.utc),
        )

    def inverter_list(self) -> list[dict]:
        return [
            {
                "serial": inv.get("serialNumber"),
                "power_w": inv.get("lastReportWatts"),
                "max_power_w": inv.get("maxReportWatts"),
                "last_report": datetime.fromtimestamp(
                    float(inv.get("lastReportDate", 0)), timezone.utc
                ).isoformat(),
            }
            for inv in self.inverters
        ]


def _wh_to_kwh(value) -> float | None:
    return None if value is None else round(float(value) / 1000.0, 3)


def build_envoy(settings) -> EnvoySource:
    tokens = EnvoyTokenManager(
        cache_file=Path(settings.data_dir) / "envoy_token.json",
        static_token=settings.envoy_token,
        email=settings.enlighten_email,
        password=settings.enlighten_password,
        serial=settings.envoy_serial,
    )
    return EnvoySource(settings.envoy_host, tokens, verify_tls=settings.envoy_verify_tls)
