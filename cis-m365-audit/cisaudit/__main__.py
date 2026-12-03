"""Opdrachtregel:

    python -m cisaudit evaluate      <run-map>     checks uitvoeren + bewijs vastleggen
    python -m cisaudit review-export <run-map>     beoordelingsbestand voor de auditor maken
    python -m cisaudit review-import <run-map>     ingevuld beoordelingsbestand inlezen
    python -m cisaudit report        <run-map>     Word-rapport + Excel-bijlage maken
    python -m cisaudit concept       <run-map>     conceptrapport als tekst (per hoofdstuk, alleen afwijkingen)
    python -m cisaudit verify        <run-map>     integriteit van het bewijs controleren
    python -m cisaudit catalog                     overzicht van controls en checkdekking
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .catalog import load_catalog
from .checks import REGISTRY
from .engine import evaluate_run
from .evidence import verify_manifest
from .export import ExportNotReady, build_export
from .report import ReportNotFinal, build_report
from .review import export_review, import_review
from .textreport import build_text_report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="cisaudit", description="CIS Microsoft 365 audit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("evaluate", help="checks uitvoeren op opgehaalde data")
    e.add_argument("run_dir", type=Path)
    e.add_argument("--levels", nargs="+", choices=["L1", "L2"])
    e.add_argument("--catalog", type=Path)
    sub.add_parser("review-export").add_argument("run_dir", type=Path)
    ri = sub.add_parser("review-import")
    ri.add_argument("run_dir", type=Path)
    ri.add_argument("--file", type=Path, help="ander pad naar het ingevulde xlsx-bestand")
    r = sub.add_parser("report")
    r.add_argument("run_dir", type=Path)
    r.add_argument("--final", action="store_true", help="weiger als er nog controls onbeoordeeld zijn")
    r.add_argument("--template", type=Path, help="ander Word-sjabloon met plaatshouders (zie cisaudit/wordreport.py)")
    r.add_argument("--tekst", type=Path, help="bijgewerkt conceptrapport (.txt) als bron voor de bevindingen")
    r.add_argument("--auteur", help="naam op voorblad en in de versietabel")
    r.add_argument("--documentcode", help="code in de koptekst, bijv. SHR_M365_Q4_2026")
    r.add_argument("--oud", action="store_true", help="het oude uitgebreide Word-rapport (zonder sjabloon)")
    r.add_argument("--no-screenshots", action="store_true", help="geen terminal-screenshots (alleen bij --oud)")
    sub.add_parser("concept", help="conceptrapport als tekstbestand").add_argument("run_dir", type=Path)
    x = sub.add_parser("export", help="zip met alle afwijkingen en het bewijs, als basis voor een rapport")
    x.add_argument("run_dir", type=Path)
    x.add_argument("--ook-onbeoordeeld", action="store_true", help="ook exporteren als nog niet alles beoordeeld is")
    sub.add_parser("verify").add_argument("run_dir", type=Path)
    c = sub.add_parser("catalog")
    c.add_argument("--catalog", type=Path)
    a = ap.parse_args(argv)

    if a.cmd == "evaluate":
        cat = load_catalog(a.catalog) if a.catalog else load_catalog()
        doc = evaluate_run(a.run_dir, cat, a.levels)
        o = doc["summary"]["overall"]
        print(f"{o['total']} controls: {o['pass']} voldoet, {o['fail']} voldoet niet, {o['manual']} handmatig, "
              f"{o['notApplicable']} n.v.t., {o['error']} fout")
        print(f"Bevindingen: {a.run_dir / 'results' / 'findings.json'}")
    elif a.cmd == "review-export":
        print(f"Beoordelingsbestand: {export_review(a.run_dir)}")
    elif a.cmd == "review-import":
        try:
            rv = import_review(a.run_dir, a.file)
        except ValueError as ex:
            print(ex, file=sys.stderr)
            return 2
        print(f"{len(rv['items'])} controls beoordeeld, {len(rv['unreviewed'])} nog open")
    elif a.cmd == "report":
        try:
            res = build_report(a.run_dir, final=a.final, template=a.template, screenshots=not a.no_screenshots,
                               house=not a.oud, author=a.auteur, doc_code=a.documentcode,
                               text=a.tekst.read_text(encoding="utf-8-sig") if a.tekst else None)
        except ReportNotFinal as ex:
            print(f"Geen definitief rapport: {ex}", file=sys.stderr)
            return 3
        print(f"Rapport: {res['word']}\nBijlage: {res['excel']}")
        if res["draft"]:
            print(f"Let op: CONCEPT, {len(res['unreviewed'])} controls nog niet beoordeeld")
    elif a.cmd == "concept":
        print(f"Conceptrapport: {build_text_report(a.run_dir)}")
    elif a.cmd == "export":
        try:
            print(f"Export: {build_export(a.run_dir, require_reviewed=not a.ook_onbeoordeeld)}")
        except ExportNotReady as ex:
            print(f"Nog geen export: {ex}", file=sys.stderr)
            return 3
    elif a.cmd == "verify":
        problems = verify_manifest(a.run_dir)
        if problems:
            print("Integriteitscontrole MISLUKT:")
            for p in problems:
                print(f"  - {p}")
            return 1
        print("Integriteitscontrole geslaagd: alle bestanden komen overeen met het manifest")
    elif a.cmd == "catalog":
        cat = load_catalog(a.catalog) if a.catalog else load_catalog()
        auto = sum(1 for x in cat.controls if x.automated and x.id in REGISTRY)
        print(f"{cat.benchmark['name']} v{cat.benchmark['version']} (catalogus {cat.benchmark['catalog_version']})")
        print(f"{len(cat.controls)} controls, {auto} geautomatiseerd")
        for x in cat.select():
            mark = "auto" if x.automated and x.id in REGISTRY else "hand"
            print(f"  {x.id:<9} {x.level} {x.profile} [{mark}] {x.title_nl}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
