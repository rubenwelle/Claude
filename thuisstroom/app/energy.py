"""Energie en kosten per dag (in lokale tijd), voor het dashboard."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from datetime import time as dtime
from zoneinfo import ZoneInfo

from app.prices import PriceService, price_at
from app.storage import Storage


def day_start(day: date, tz: ZoneInfo) -> int:
    return int(datetime.combine(day, dtime(0), tz).timestamp())


async def daily_totals(
    storage: Storage, prices: PriceService, tz: ZoneInfo, first: date, days: int
) -> list[dict]:
    """kWh opgewekt/afgenomen/teruggeleverd/verbruikt en geschatte kosten per dag.

    Kosten: afname x prijs van dat kwartier, min teruglevering x dezelfde prijs
    (zo werkt het met saldering; vanaf 2027 vervalt die, dan wordt dit anders).
    """
    start = day_start(first, tz)
    end = day_start(first + timedelta(days=days), tz)
    await storage.rollup()
    rows = await storage.history(start, end, "15min")
    pts = await prices.points(start - 3600, end)

    out: dict[date, dict] = {}
    for i in range(days):
        d = first + timedelta(days=i)
        out[d] = {
            "date": d.isoformat(),
            "solar_kwh": None,
            "import_kwh": None,
            "export_kwh": None,
            "house_kwh": None,
            "import_cost": None,
            "export_revenue": None,
            "net_cost": None,
            "priced": True,
        }

    def add(d: dict, key: str, value):
        if value is not None:
            d[key] = round((d[key] or 0.0) + value, 4)

    for r in rows:
        d = out.get(datetime.fromtimestamp(r["ts"], tz).date())
        if d is None:
            continue
        add(d, "solar_kwh", r.get("solar_kwh_delta"))
        add(d, "import_kwh", r.get("import_kwh"))
        add(d, "export_kwh", r.get("export_kwh"))
        if not (r.get("import_kwh") or r.get("export_kwh")):
            continue
        price = price_at(pts, r["ts"])
        if price is None:
            d["priced"] = False
            continue
        add(d, "import_cost", (r.get("import_kwh") or 0) * price)
        add(d, "export_revenue", (r.get("export_kwh") or 0) * price)

    for d in out.values():
        if d["import_kwh"] is not None or d["export_kwh"] is not None:
            d["house_kwh"] = round(
                max(0.0, (d["solar_kwh"] or 0) + (d["import_kwh"] or 0) - (d["export_kwh"] or 0)),
                3,
            )
        if d["import_cost"] is not None or d["export_revenue"] is not None:
            d["net_cost"] = round((d["import_cost"] or 0) - (d["export_revenue"] or 0), 4)
        for k in ("import_cost", "export_revenue"):
            if d[k] is not None:
                d[k] = round(d[k], 4)
    return list(out.values())
