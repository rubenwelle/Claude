"""Opslag in SQLite.

* ``samples``: ruwe momentopnames (standaard elke 10 s), na een paar weken opgeruimd.
* ``minutes``: minuutgemiddelden, blijven altijd bewaard (~0,5 miljoen rijen per jaar).

Tellerstanden (kWh, m3) gaan mee, zodat later per uur exact te berekenen is
hoeveel je hebt afgenomen en teruggeleverd. Dat is nodig voor de dynamische
prijzen in stap 2 en 3.
"""

from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path

from app.models import Snapshot

POWER_COLS = ["solar_w", "import_w", "export_w", "house_w"]
COUNTER_COLS = [
    "solar_kwh",
    "import_t1_kwh",
    "import_t2_kwh",
    "export_t1_kwh",
    "export_t2_kwh",
    "gas_m3",
]
ALL_COLS = POWER_COLS + COUNTER_COLS + ["tariff"]

RESOLUTIONS = {"raw": 0, "minute": 60, "15min": 900, "hour": 3600, "day": 86400}

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS samples (
    ts INTEGER PRIMARY KEY,
    {", ".join(f"{c} REAL" for c in ALL_COLS)}
);
CREATE TABLE IF NOT EXISTS minutes (
    ts INTEGER PRIMARY KEY,
    n INTEGER NOT NULL,
    {", ".join(f"{c} REAL" for c in ALL_COLS)}
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS prices (
    start INTEGER PRIMARY KEY,
    "end" INTEGER NOT NULL,
    market REAL,
    market_vat REAL,
    all_in REAL,
    all_in_vat REAL
);
"""
PRICE_COLS = ["market", "market_vat", "all_in", "all_in_vat"]


class Storage:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        self._lock = asyncio.Lock()

    def close(self) -> None:
        self._db.close()

    # ---- schrijven -------------------------------------------------------

    @staticmethod
    def snapshot_row(snap: Snapshot) -> dict:
        s, m = snap.solar, snap.meter
        return {
            "ts": int(snap.ts.timestamp()),
            "solar_w": s.power_w if s else None,
            "import_w": m.power_import_w if m else None,
            "export_w": m.power_export_w if m else None,
            "house_w": snap.house_power_w,
            "solar_kwh": s.energy_lifetime_kwh if s else None,
            "import_t1_kwh": m.energy_import_t1_kwh if m else None,
            "import_t2_kwh": m.energy_import_t2_kwh if m else None,
            "export_t1_kwh": m.energy_export_t1_kwh if m else None,
            "export_t2_kwh": m.energy_export_t2_kwh if m else None,
            "gas_m3": m.gas_m3 if m else None,
            "tariff": m.tariff if m else None,
        }

    def _insert(self, row: dict) -> None:
        cols = ["ts"] + ALL_COLS
        self._db.execute(
            f"INSERT OR REPLACE INTO samples ({', '.join(cols)}) "
            f"VALUES ({', '.join('?' for _ in cols)})",
            [row.get(c) for c in cols],
        )

    async def add(self, snap: Snapshot) -> None:
        row = self.snapshot_row(snap)
        async with self._lock:
            await asyncio.to_thread(self._insert, row)

    def _insert_many(self, rows: list[dict]) -> None:
        cols = ["ts"] + ALL_COLS
        with self._db:
            self._db.execute("BEGIN")
            self._db.executemany(
                f"INSERT OR REPLACE INTO samples ({', '.join(cols)}) "
                f"VALUES ({', '.join('?' for _ in cols)})",
                [[row.get(c) for c in cols] for row in rows],
            )

    async def add_many(self, snaps: list[Snapshot]) -> None:
        rows = [self.snapshot_row(s) for s in snaps]
        async with self._lock:
            await asyncio.to_thread(self._insert_many, rows)

    def _rollup(self, until_ts: int) -> int:
        """Maak minuutgemiddelden voor alle volledige minuten tot ``until_ts``."""
        cur = self._db.execute("SELECT value FROM meta WHERE key='rollup_until'")
        r = cur.fetchone()
        start = int(r[0]) if r else 0
        end = until_ts - until_ts % 60
        if end <= start:
            return 0
        aggs = [f"AVG({c})" for c in POWER_COLS] + [f"MAX({c})" for c in COUNTER_COLS]
        aggs.append("MAX(tariff)")
        with self._db:
            self._db.execute("BEGIN")
            cur = self._db.execute(
                f"INSERT OR REPLACE INTO minutes (ts, n, {', '.join(ALL_COLS)}) "
                f"SELECT (ts / 60) * 60 AS m, COUNT(*), {', '.join(aggs)} "
                "FROM samples WHERE ts >= ? AND ts < ? GROUP BY m",
                (start - start % 60, end),
            )
            self._db.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('rollup_until', ?)",
                (str(end),),
            )
        return cur.rowcount

    async def rollup(self, until_ts: int | None = None) -> int:
        async with self._lock:
            return await asyncio.to_thread(self._rollup, until_ts or int(time.time()))

    def _prune(self, keep_days: int) -> int:
        cutoff = int(time.time()) - keep_days * 86400
        return self._db.execute("DELETE FROM samples WHERE ts < ?", (cutoff,)).rowcount

    async def prune(self, keep_days: int) -> int:
        async with self._lock:
            return await asyncio.to_thread(self._prune, keep_days)

    # ---- lezen -----------------------------------------------------------

    def _history(self, start: int, end: int, resolution: str) -> list[dict]:
        step = RESOLUTIONS[resolution]
        if step == 0:
            rows = self._db.execute(
                f"SELECT ts, {', '.join(ALL_COLS)} FROM samples "
                "WHERE ts >= ? AND ts < ? ORDER BY ts",
                (start, end),
            ).fetchall()
            return [dict(r) for r in rows]

        aggs = [f"AVG({c}) AS {c}" for c in POWER_COLS]
        aggs += [f"MAX({c}) AS {c}" for c in COUNTER_COLS]
        aggs += [f"MIN({c}) AS {c}_first" for c in COUNTER_COLS]
        # Volledige uren/dagen in lokale tijd zou mooier zijn; voor nu in UTC.
        # Uur- en kwartierblokken vallen in NL toch op hele uren.
        rows = self._db.execute(
            f"SELECT (ts / {step}) * {step} AS bucket, {', '.join(aggs)} FROM minutes "
            "WHERE ts >= ? AND ts < ? GROUP BY bucket ORDER BY bucket",
            (start - start % step, end),
        ).fetchall()

        # Energie per blok = tellerstand einde blok - einde vorig blok.
        prev = self._db.execute(
            f"SELECT {', '.join(COUNTER_COLS)} FROM minutes WHERE ts < ? ORDER BY ts DESC LIMIT 1",
            (start - start % step,),
        ).fetchone()
        last = dict(prev) if prev else {}
        out = []
        for r in rows:
            d = {"ts": r["bucket"]}
            for c in POWER_COLS:
                d[c] = None if r[c] is None else round(r[c], 1)
            for c in COUNTER_COLS:
                d[c] = r[c]
                base = last.get(c)
                if base is None:
                    base = r[f"{c}_first"]
                delta = None if r[c] is None or base is None else round(r[c] - base, 4)
                d[f"{c.replace('_kwh', '').replace('_m3', '')}_delta"] = delta
                if r[c] is not None:
                    last[c] = r[c]
            out.append(_with_totals(d))
        return out

    async def history(self, start: int, end: int, resolution: str = "minute") -> list[dict]:
        if resolution not in RESOLUTIONS:
            raise ValueError(f"Onbekende resolutie: {resolution}")
        return await asyncio.to_thread(self._history, start, end, resolution)

    # ---- prijzen -----------------------------------------------------------

    def _save_prices(self, points: list) -> None:
        cols = ["start", '"end"'] + PRICE_COLS
        with self._db:
            self._db.execute("BEGIN")
            self._db.executemany(
                f"INSERT OR REPLACE INTO prices ({', '.join(cols)}) "
                f"VALUES ({', '.join('?' for _ in cols)})",
                [[p.start, p.end] + [getattr(p, c) for c in PRICE_COLS] for p in points],
            )

    async def save_prices(self, points: list) -> None:
        async with self._lock:
            await asyncio.to_thread(self._save_prices, points)

    def _prices(self, start: int, end: int) -> list[dict]:
        rows = self._db.execute(
            f'SELECT start, "end", {", ".join(PRICE_COLS)} FROM prices '
            "WHERE start >= ? AND start < ? ORDER BY start",
            (start, end),
        ).fetchall()
        return [dict(r) for r in rows]

    async def prices(self, start: int, end: int) -> list[dict]:
        return await asyncio.to_thread(self._prices, start, end)

    def _price_coverage(self, start: int, end: int) -> int:
        r = self._db.execute(
            'SELECT COALESCE(SUM("end" - start), 0) FROM prices WHERE start >= ? AND start < ?',
            (start, end),
        ).fetchone()
        return int(r[0])

    async def price_coverage(self, start: int, end: int) -> int:
        """Aantal seconden tussen ``start`` en ``end`` waarvoor een prijs bekend is."""
        return await asyncio.to_thread(self._price_coverage, start, end)

    def _has_samples(self) -> bool:
        return self._db.execute("SELECT 1 FROM samples LIMIT 1").fetchone() is not None

    async def has_samples(self) -> bool:
        return await asyncio.to_thread(self._has_samples)

    def _stats(self) -> dict:
        s = self._db.execute("SELECT COUNT(*), MIN(ts), MAX(ts) FROM samples").fetchone()
        m = self._db.execute("SELECT COUNT(*), MIN(ts), MAX(ts) FROM minutes").fetchone()
        return {
            "samples": {"count": s[0], "first": s[1], "last": s[2]},
            "minutes": {"count": m[0], "first": m[1], "last": m[2]},
            "prices": self._db.execute("SELECT COUNT(*) FROM prices").fetchone()[0],
            "db_bytes": self.path.stat().st_size if self.path.exists() else 0,
        }

    async def stats(self) -> dict:
        return await asyncio.to_thread(self._stats)


def _with_totals(d: dict) -> dict:
    """Tel T1 en T2 op tot totale import/export per blok (in kWh)."""

    def add(a, b):
        return None if a is None and b is None else round((a or 0) + (b or 0), 4)

    d["import_kwh"] = add(d.get("import_t1_delta"), d.get("import_t2_delta"))
    d["export_kwh"] = add(d.get("export_t1_delta"), d.get("export_t2_delta"))
    d["solar_kwh_delta"] = d.pop("solar_delta", None)
    d["gas_m3_delta"] = d.pop("gas_delta", None)
    return d
