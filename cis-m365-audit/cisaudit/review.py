"""Beoordelingsstap door de auditor.

1. `review-export` maakt review/beoordeling.xlsx met per control het automatische
   resultaat en lege kolommen voor het oordeel van de auditor.
2. De auditor vult per control het eindoordeel in (verplicht), eventueel een
   aangepast risico en een toelichting.
3. `review-import` leest het bestand terug naar review/review.json.

Een rapport is pas definitief als iedere control een eindoordeel heeft.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from .evidence import build_manifest, now_iso, sha256_file, write_json
from .model import IMPACTS, VERDICTS

COLUMNS = [
    ("ID", 10), ("Control", 48), ("Niveau", 8), ("Automatisch resultaat", 16), ("Bevinding (automatisch)", 55),
    ("Risico (automatisch)", 12), ("Voorstel eindoordeel", 16),
    ("Eindoordeel *", 16), ("Risico (auditor)", 14), ("Toelichting auditor", 50), ("Beoordeeld door *", 18),
    ("Datum", 12), ("Bewijs", 26),
]
COL = {name: i + 1 for i, (name, _) in enumerate(COLUMNS)}
SUGGEST = {"PASS": "Voldoet", "FAIL": "Voldoet niet", "NOT_APPLICABLE": "N.v.t."}
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
STATUS_FILL = {"PASS": "C6EFCE", "FAIL": "FFC7CE", "MANUAL": "FFEB9C", "ERROR": "F4B183", "NOT_APPLICABLE": "D9D9D9"}

REVIEW_XLSX = "review/beoordeling.xlsx"
REVIEW_JSON = "review/review.json"


def load_findings(run_dir: Path) -> dict:
    return json.loads((Path(run_dir) / "results" / "findings.json").read_text(encoding="utf-8"))


def export_review(run_dir: Path) -> Path:
    run_dir = Path(run_dir)
    doc = load_findings(run_dir)
    existing = load_review(run_dir)
    wb = Workbook()
    ws = wb.active
    ws.title = "Beoordeling"
    for i, (name, width) in enumerate(COLUMNS, start=1):
        c = ws.cell(row=1, column=i, value=name)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEADER_FILL
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[c.column_letter].width = width
    ws.freeze_panes = "C2"

    dv_verdict = DataValidation(type="list", formula1='"' + ",".join(VERDICTS) + '"', allow_blank=True)
    dv_risk = DataValidation(type="list", formula1='"' + ",".join(IMPACTS + ["-"]) + '"', allow_blank=True)
    ws.add_data_validation(dv_verdict)
    ws.add_data_validation(dv_risk)

    for r, f in enumerate(doc["findings"], start=2):
        prev = existing.get("items", {}).get(f["id"], {})
        summary = f["summary"]
        if f["status"] in ("MANUAL", "ERROR") and f.get("manualInstructions"):
            summary += "\n\nInstructie: " + f["manualInstructions"]
        values = {
            "ID": f["id"], "Control": f["title_nl"], "Niveau": f["level"], "Automatisch resultaat": f["status_nl"],
            "Bevinding (automatisch)": summary, "Risico (automatisch)": f["risk"],
            "Voorstel eindoordeel": SUGGEST.get(f["status"], ""),
            "Eindoordeel *": prev.get("verdict"), "Risico (auditor)": prev.get("risk"),
            "Toelichting auditor": prev.get("comment"), "Beoordeeld door *": prev.get("reviewer"),
            "Datum": prev.get("date"), "Bewijs": f["evidenceFile"],
        }
        for name, v in values.items():
            c = ws.cell(row=r, column=COL[name], value=v)
            c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(row=r, column=COL["Automatisch resultaat"]).fill = PatternFill("solid", fgColor=STATUS_FILL[f["status"]])
        for name in ("Eindoordeel *", "Risico (auditor)", "Toelichting auditor", "Beoordeeld door *", "Datum"):
            ws.cell(row=r, column=COL[name]).fill = INPUT_FILL
        dv_verdict.add(ws.cell(row=r, column=COL["Eindoordeel *"]))
        dv_risk.add(ws.cell(row=r, column=COL["Risico (auditor)"]))
    ws.auto_filter.ref = ws.dimensions

    info = wb.create_sheet("Toelichting")
    lines = [
        "Beoordeling van de geautomatiseerde CIS-checks",
        "",
        f"Klant: {doc['run'].get('customer', '')}   Tenant: {doc['run'].get('tenantDomain', '')}",
        f"Benchmark: {doc['benchmark']['name']} v{doc['benchmark']['version']}",
        "",
        "Vul per control de gele kolommen in. 'Eindoordeel' en 'Beoordeeld door' zijn verplicht.",
        "'Voorstel eindoordeel' is alleen een suggestie op basis van de automatische check.",
        "Handmatige controls en fouten bij het ophalen moeten zelf worden beoordeeld; leg bewijs vast",
        "(bijv. screenshot) in de map review/bewijs/ van deze run en verwijs ernaar in de toelichting.",
        "Pas het risico alleen aan als de context van de klant daar aanleiding toe geeft, en licht dat toe.",
        "",
        "Lees het bestand daarna in met:  python -m cisaudit review-import <run-map>",
    ]
    for i, line in enumerate(lines, start=1):
        info.cell(row=i, column=1, value=line)
    info["A1"].font = Font(bold=True, size=14)
    info.column_dimensions["A"].width = 110

    out = run_dir / REVIEW_XLSX
    out.parent.mkdir(parents=True, exist_ok=True)
    (run_dir / "review" / "bewijs").mkdir(exist_ok=True)
    wb.save(out)
    build_manifest(run_dir)
    return out


def _cell_str(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d")
    s = str(v).strip()
    return s or None


def import_review(run_dir: Path, xlsx: Path | None = None) -> dict:
    run_dir = Path(run_dir)
    xlsx = Path(xlsx) if xlsx else run_dir / REVIEW_XLSX
    doc = load_findings(run_dir)
    ids = {f["id"] for f in doc["findings"]}
    wb = load_workbook(xlsx, data_only=True)
    ws = wb["Beoordeling"]
    header = [c.value for c in ws[1]]
    idx = {name: header.index(name) for name, _ in COLUMNS if name in header}
    missing_cols = [n for n in ("ID", "Eindoordeel *", "Beoordeeld door *") if n not in idx]
    if missing_cols:
        raise ValueError(f"Kolommen ontbreken in {xlsx.name}: {missing_cols}")

    items, errors = {}, []
    for row in ws.iter_rows(min_row=2, values_only=True):
        cid = _cell_str(row[idx["ID"]])
        if not cid:
            continue
        if cid not in ids:
            errors.append(f"{cid}: onbekende control")
            continue
        get = lambda name: _cell_str(row[idx[name]]) if name in idx else None  # noqa: E731
        verdict, risk, reviewer = get("Eindoordeel *"), get("Risico (auditor)"), get("Beoordeeld door *")
        if verdict and verdict not in VERDICTS:
            errors.append(f"{cid}: ongeldig eindoordeel '{verdict}'")
            continue
        if risk and risk not in IMPACTS + ["-"]:
            errors.append(f"{cid}: ongeldig risico '{risk}'")
            continue
        if verdict and not reviewer:
            errors.append(f"{cid}: eindoordeel zonder 'Beoordeeld door'")
            continue
        if verdict:
            items[cid] = {"verdict": verdict, "risk": risk, "comment": get("Toelichting auditor"),
                          "reviewer": reviewer, "date": get("Datum")}
    if errors:
        raise ValueError("Beoordeling bevat fouten:\n  " + "\n  ".join(errors))

    review = {
        "importedAt": now_iso(),
        "sourceFile": str(xlsx.name),
        "sourceSha256": sha256_file(xlsx),
        "findingsSha256": sha256_file(run_dir / "results" / "findings.json"),
        "items": items,
        "unreviewed": sorted(ids - set(items), key=lambda s: tuple(int(p) for p in s.split("."))),
    }
    write_json(run_dir / REVIEW_JSON, review)
    build_manifest(run_dir)
    return review


def load_review(run_dir: Path) -> dict:
    p = Path(run_dir) / REVIEW_JSON
    if not p.exists():
        return {"items": {}, "unreviewed": None}
    return json.loads(p.read_text(encoding="utf-8"))


VERDICT_RISK_DEFAULT = {"Voldoet": "-", "N.v.t.": "-"}


def merged_findings(run_dir: Path) -> tuple[dict, list[dict], list[str]]:
    """Combineert de automatische bevindingen met het oordeel van de auditor.
    Geeft (findings-doc, items, niet-beoordeelde id's) terug."""
    doc = load_findings(run_dir)
    review = load_review(run_dir)
    out, unreviewed = [], []
    for f in doc["findings"]:
        r = review["items"].get(f["id"])
        item = dict(f)
        if r:
            item["verdict"] = r["verdict"]
            item["finalRisk"] = r.get("risk") or VERDICT_RISK_DEFAULT.get(r["verdict"]) or f["impact"]
            item["auditorComment"] = r.get("comment") or ""
            item["reviewer"] = r.get("reviewer")
            item["reviewDate"] = r.get("date")
        else:
            unreviewed.append(f["id"])
            item["verdict"] = None
            item["finalRisk"] = f["risk"]
            item["auditorComment"] = ""
            item["reviewer"] = None
        out.append(item)
    return doc, out, unreviewed
