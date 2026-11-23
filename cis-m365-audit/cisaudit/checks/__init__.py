"""Registry van checks. Een check is een functie (RawData) -> CheckResult,
gekoppeld aan een CIS-control-id met de @check-decorator."""
from __future__ import annotations

from typing import Callable

from ..model import CheckResult
from ..rawdata import RawData

CheckFn = Callable[[RawData], CheckResult]
REGISTRY: dict[str, CheckFn] = {}


def check(control_id: str):
    def deco(fn: CheckFn) -> CheckFn:
        if control_id in REGISTRY:
            raise ValueError(f"Check voor {control_id} is dubbel geregistreerd")
        REGISTRY[control_id] = fn
        return fn

    return deco


def mail_domains(raw: RawData) -> list[str]:
    """Geverifieerde domeinen met e-mail, zonder de door Microsoft beheerde *.onmicrosoft.com."""
    out = []
    for d in raw.list("graph.domains"):
        if not d.get("isVerified"):
            continue
        if "Email" not in (d.get("supportedServices") or []):
            continue
        if d["id"].lower().endswith(".onmicrosoft.com"):
            continue
        out.append(d["id"].lower())
    return sorted(out)


# Importeren registreert de checks
from . import admin_center, defender, purview, entra, exchange, sharepoint, teams  # noqa: E402,F401
