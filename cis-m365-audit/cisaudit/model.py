from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Automatische statussen (uitkomst van een check)
PASS = "PASS"
FAIL = "FAIL"
MANUAL = "MANUAL"
NOT_APPLICABLE = "NOT_APPLICABLE"
ERROR = "ERROR"

STATUS_NL = {
    PASS: "Voldoet",
    FAIL: "Voldoet niet",
    MANUAL: "Handmatig",
    NOT_APPLICABLE: "N.v.t.",
    ERROR: "Fout bij ophalen",
}

# Eindoordelen die de auditor kan geven
VERDICTS = ["Voldoet", "Deels", "Voldoet niet", "N.v.t."]
IMPACTS = ["Hoog", "Midden", "Laag"]


@dataclass
class CheckResult:
    status: str
    summary: str
    expected: str = ""
    actual: Any = None
    evidence: dict[str, Any] = field(default_factory=dict)


def passed(summary: str, **kw) -> CheckResult:
    return CheckResult(PASS, summary, **kw)


def failed(summary: str, **kw) -> CheckResult:
    return CheckResult(FAIL, summary, **kw)


def not_applicable(summary: str, **kw) -> CheckResult:
    return CheckResult(NOT_APPLICABLE, summary, **kw)
