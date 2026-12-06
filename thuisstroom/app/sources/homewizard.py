"""HomeWizard Wi-Fi P1 Meter via de lokale API.

* API v1 (standaard): ``http://<ip>/api/v1/data``. Zet eerst in de HomeWizard
  Energy-app bij de meter "Lokale API" aan.
* API v2: ``https://<ip>/api/measurement`` met een token. Een token vraag je aan
  met ``python -m app.tools.homewizard_token <ip>`` en dan binnen 30 seconden
  op de knop van de meter drukken.
"""

from __future__ import annotations

from datetime import datetime, timezone

import httpx

from app.models import MeterReading
from app.sources.base import MeterSource, SourceError


def _f(data: dict, *keys: str) -> float | None:
    for key in keys:
        value = data.get(key)
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
    return None


def _gas(data: dict) -> float | None:
    # v1: total_gas_m3; nieuwere firmware/v2: lijst 'external' met type gas_meter.
    gas = _f(data, "total_gas_m3")
    if gas is not None:
        return gas
    for ext in data.get("external") or []:
        if ext.get("type") == "gas_meter":
            return _f(ext, "value")
    return None


def parse_homewizard(data: dict) -> MeterReading:
    # v1 gebruikt 'active_power_w', v2 gebruikt 'power_w'.
    net = _f(data, "active_power_w", "power_w")
    if net is None:
        raise SourceError("HomeWizard-antwoord bevat geen vermogen")
    tariff = _f(data, "active_tariff", "tariff")
    return MeterReading(
        power_import_w=max(net, 0.0),
        power_export_w=max(-net, 0.0),
        energy_import_t1_kwh=_f(data, "total_power_import_t1_kwh", "energy_import_t1_kwh"),
        energy_import_t2_kwh=_f(data, "total_power_import_t2_kwh", "energy_import_t2_kwh"),
        energy_export_t1_kwh=_f(data, "total_power_export_t1_kwh", "energy_export_t1_kwh"),
        energy_export_t2_kwh=_f(data, "total_power_export_t2_kwh", "energy_export_t2_kwh"),
        tariff=int(tariff) if tariff is not None else None,
        gas_m3=_gas(data),
        voltage_l1_v=_f(data, "active_voltage_l1_v", "voltage_l1_v"),
        voltage_l2_v=_f(data, "active_voltage_l2_v", "voltage_l2_v"),
        voltage_l3_v=_f(data, "active_voltage_l3_v", "voltage_l3_v"),
        power_l1_w=_f(data, "active_power_l1_w", "power_l1_w"),
        power_l2_w=_f(data, "active_power_l2_w", "power_l2_w"),
        power_l3_w=_f(data, "active_power_l3_w", "power_l3_w"),
        ts=datetime.now(timezone.utc),
    )


class HomeWizardSource(MeterSource):
    name = "homewizard"

    def __init__(
        self,
        host: str,
        api_version: int = 1,
        token: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not host:
            raise ValueError("TS_P1_HOST is verplicht voor de HomeWizard-bron")
        self.host, self.api_version = host, api_version
        if api_version >= 2:
            if not token:
                raise ValueError("TS_P1_TOKEN is verplicht voor HomeWizard API v2")
            self.path = "/api/measurement"
            # Het apparaat gebruikt een eigen certificaat; binnen het thuisnetwerk.
            self.client = httpx.AsyncClient(
                base_url=f"https://{host}",
                verify=False,
                timeout=10,
                transport=transport,
                headers={"Authorization": f"Bearer {token}", "X-Api-Version": "2"},
            )
        else:
            self.path = "/api/v1/data"
            self.client = httpx.AsyncClient(
                base_url=f"http://{host}", timeout=10, transport=transport
            )

    def describe(self) -> dict:
        return {"type": self.name, "host": self.host, "api_version": self.api_version}

    async def close(self) -> None:
        await self.client.aclose()

    async def read(self) -> MeterReading:
        try:
            resp = await self.client.get(self.path)
        except httpx.HTTPError as exc:
            raise SourceError(f"HomeWizard niet bereikbaar: {exc}") from exc
        if resp.status_code == 403 and self.api_version == 1:
            raise SourceError("Lokale API staat uit; zet hem aan in de HomeWizard Energy-app")
        if resp.status_code == 401:
            raise SourceError("HomeWizard weigert het token (401)")
        if resp.is_error:
            raise SourceError(f"HomeWizard gaf HTTP {resp.status_code}")
        return parse_homewizard(resp.json())
