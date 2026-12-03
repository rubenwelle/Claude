"""Toegang tot de ruwe data die de collector (PowerShell) heeft opgehaald.

Elke dataset staat in raw/<naam>.json met de vorm:
    {"dataset": "...", "source": "...", "collectedAt": "...", "data": ...}
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class MissingDataset(Exception):
    def __init__(self, name: str, reason: str = "niet opgehaald", skipped: bool = False):
        super().__init__(f"Dataset '{name}' ontbreekt ({reason})")
        self.name = name
        self.reason = reason
        self.skipped = skipped  # bewust niet opgehaald (bijv. scope niet gevraagd): handmatig, geen fout


class RawData:
    def __init__(self, raw_dir: Path, collection_log: dict | None = None):
        self.raw_dir = Path(raw_dir)
        self._cache: dict[str, dict] = {}
        self.accessed: list[str] = []
        self._errors = {}
        self._skipped: set[str] = set()
        for entry in (collection_log or {}).get("datasets", []):
            if not entry.get("success", False):
                self._errors[entry["dataset"]] = entry.get("error", "onbekende fout")
                # Oudere collectors markeerden 'Fabric niet ingeschakeld' nog niet als overgeslagen
                if entry.get("skipped") or "niet ingeschakeld voor deze klant" in str(entry.get("error", "")):
                    self._skipped.add(entry["dataset"])

    def path(self, name: str) -> Path:
        return self.raw_dir / f"{name}.json"

    def envelope(self, name: str) -> dict:
        if name not in self._cache:
            p = self.path(name)
            if not p.exists():
                raise MissingDataset(name, self._errors.get(name, "niet opgehaald"), name in self._skipped)
            self._cache[name] = json.loads(p.read_text(encoding="utf-8-sig"))
        return self._cache[name]

    def get(self, name: str) -> Any:
        data = self.envelope(name)["data"]
        if name not in self.accessed:
            self.accessed.append(name)
        return data

    def list(self, name: str) -> list:
        """Zoals get(), maar altijd een lijst (PowerShell serialiseert één object niet als array)."""
        data = self.get(name)
        if data is None:
            return []
        if not isinstance(data, list):
            return [data]
        if len(data) == 1 and isinstance(data[0], list):
            # Oudere collector: een PowerShell-array die nog eens in een array zat ([[...]])
            return data[0]
        return data

    def reset_access(self) -> None:
        self.accessed = []
