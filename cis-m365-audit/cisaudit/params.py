"""Instelbare normwaarden uit catalog/parameters.yaml."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

PARAMS_FILE = Path(__file__).resolve().parent.parent / "catalog" / "parameters.yaml"


@lru_cache(maxsize=1)
def params() -> dict:
    return yaml.safe_load(PARAMS_FILE.read_text(encoding="utf-8"))


def param(name: str):
    return params()[name]
