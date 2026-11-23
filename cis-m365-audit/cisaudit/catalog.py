from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

DEFAULT_CATALOG = Path(__file__).resolve().parent.parent / "catalog" / "controls.yaml"


@dataclass
class Control:
    id: str
    title: str
    title_nl: str
    section: str
    level: str
    profile: str
    automated: bool
    impact: str
    datasets: list[str] = field(default_factory=list)
    rationale_nl: str = ""
    remediation_nl: str = ""
    manual_nl: str = ""

    @property
    def sort_key(self) -> tuple[int, ...]:
        return tuple(int(p) for p in self.id.split("."))


@dataclass
class Catalog:
    benchmark: dict
    sections: dict[str, str]
    controls: list[Control]

    def select(self, levels: list[str] | None = None, profile: str | None = None) -> list[Control]:
        out = []
        for c in self.controls:
            if levels and c.level not in levels:
                continue
            if profile == "E3" and c.profile == "E5":
                continue
            out.append(c)
        return sorted(out, key=lambda c: c.sort_key)

    def get(self, control_id: str) -> Control:
        for c in self.controls:
            if c.id == control_id:
                return c
        raise KeyError(control_id)


def load_catalog(path: Path | str = DEFAULT_CATALOG) -> Catalog:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    controls = [Control(**{k: v for k, v in c.items()}) for c in doc["controls"]]
    ids = [c.id for c in controls]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"Dubbele control-id's in catalogus: {sorted(dupes)}")
    for c in controls:
        if c.level not in ("L1", "L2"):
            raise ValueError(f"{c.id}: onbekend niveau {c.level}")
        if c.impact not in ("Hoog", "Midden", "Laag"):
            raise ValueError(f"{c.id}: onbekende impact {c.impact}")
        if c.section not in doc["sections"]:
            raise ValueError(f"{c.id}: onbekende sectie {c.section}")
        if not c.automated and not c.manual_nl:
            raise ValueError(f"{c.id}: handmatige control zonder instructie (manual_nl)")
    return Catalog(benchmark=doc["benchmark"], sections={str(k): v for k, v in doc["sections"].items()}, controls=controls)
