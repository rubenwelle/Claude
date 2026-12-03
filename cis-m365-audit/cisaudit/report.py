"""Rapportage: Word-rapport (managementsamenvatting, scores, bevindingen met
bewijs en advies) en een Excel-bijlage met alle controls."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from .evidence import build_manifest, sha256_file
from .review import merged_findings

RISK_ORDER = {"Hoog": 0, "Midden": 1, "Laag": 2}
VERDICT_COLOR = {"Voldoet": "C6EFCE", "Deels": "FFEB9C", "Voldoet niet": "FFC7CE", "N.v.t.": "D9D9D9", None: "F4B183"}


class ReportNotFinal(Exception):
    pass


def _key(cid: str):
    return tuple(int(p) for p in cid.split("."))


def _verdict(item) -> str:
    return item["verdict"] or "Niet beoordeeld"


def _scores(items, sections):
    rows = []
    for sid, name in sections.items():
        sub = [i for i in items if i["section"] == sid]
        if not sub:
            continue
        c = Counter(i["verdict"] for i in sub)
        scored = c["Voldoet"] + c["Deels"] + c["Voldoet niet"]
        pct = round(100 * (c["Voldoet"] + 0.5 * c["Deels"]) / scored) if scored else None
        rows.append({"section": sid, "name": name, "total": len(sub), "pass": c["Voldoet"], "partial": c["Deels"],
                     "fail": c["Voldoet niet"], "na": c["N.v.t."], "open": c[None], "pct": pct})
    return rows


def _shade(cell, hex_color):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def _table(doc, header, rows, widths=None):
    t = doc.add_table(rows=1, cols=len(header))
    try:
        t.style = "Table Grid"
    except KeyError:
        pass
    for i, h in enumerate(header):
        cell = t.rows[0].cells[i]
        cell.text = ""
        run = cell.paragraphs[0].add_run(str(h))
        run.bold = True
        _shade(cell, "D9E2F3")
    for r in rows:
        cells = t.add_row().cells
        for i, v in enumerate(r):
            cells[i].text = "" if v is None else str(v)
    if widths is None and len(header) == 2:
        widths = [4.0, 12.5]
    if widths:
        t.autofit = False
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Cm(w)
    return t


def _heading(doc, text, level):
    try:
        return doc.add_heading(text, level=level)
    except KeyError:
        p = doc.add_paragraph()
        r = p.add_run(text)
        r.bold = True
        r.font.size = Pt(16 - 2 * level)
        return p


def _access(run: dict) -> str:
    if run.get("authMode") == "interactive":
        return f"Ingelogd met account van de klant: {run.get('account') or 'onbekend'} (gedelegeerd, met MFA)"
    return f"App-registratie met certificaat (app-ID {run['appId']})" if run.get("appId") else "-"


def _fmt_date(iso):
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%d-%m-%Y")
    except Exception:
        return iso or ""


def build_word(run_dir: Path, out: Path, doc_findings: dict, items: list[dict], unreviewed: list[str],
               template: Path | None = None, screenshots: bool = True) -> None:
    run = doc_findings["run"]
    bm = doc_findings["benchmark"]
    sections = {s["section"]: s["name"] for s in doc_findings["summary"]["sections"]}
    draft = bool(unreviewed)

    doc = Document(str(template)) if template else Document()
    if not template:
        doc.styles["Normal"].font.name = "Calibri"
        doc.styles["Normal"].font.size = Pt(10)

    # ------------------------------------------------------------ titel
    title = doc.add_paragraph()
    r = title.add_run("CIS Microsoft 365 Benchmark audit")
    r.bold = True
    r.font.size = Pt(24)
    sub = doc.add_paragraph()
    sub.add_run(f"{run.get('customer', '')}  |  {run.get('tenantDomain', '')}").font.size = Pt(14)
    if draft:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        rr = p.add_run(f"CONCEPT: {len(unreviewed)} control(s) zijn nog niet door de auditor beoordeeld.")
        rr.bold = True
        rr.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
    _table(doc, ["Onderdeel", "Waarde"], [
        ["Klant", run.get("customer")],
        ["Tenant", f"{run.get('tenantDomain', '')} ({run.get('tenantId', '')})"],
        ["Benchmark", f"{bm['name']} v{bm['version']}"],
        ["Niveaus", ", ".join(doc_findings["levels"])],
        ["Gegevens opgehaald", _fmt_date(run.get("finishedAt") or run.get("startedAt"))],
        ["Uitgevoerd door", run.get("operator")],
        ["Toegang", _access(run)],
        ["Beoordeeld door", ", ".join(sorted({i["reviewer"] for i in items if i.get("reviewer")})) or "-"],
    ])

    # ------------------------------------------------------------ managementsamenvatting
    _heading(doc, "1. Managementsamenvatting", 1)
    c = Counter(i["verdict"] for i in items)
    scored = c["Voldoet"] + c["Deels"] + c["Voldoet niet"]
    pct = round(100 * (c["Voldoet"] + 0.5 * c["Deels"]) / scored) if scored else 0
    fails = sorted([i for i in items if i["verdict"] in ("Voldoet niet", "Deels")],
                   key=lambda i: (RISK_ORDER.get(i["finalRisk"], 9), _key(i["id"])))
    high = [i for i in fails if i["finalRisk"] == "Hoog"]
    doc.add_paragraph(
        f"Van de {len(items)} beoordeelde controls voldoet de omgeving aan {c['Voldoet']} controls, "
        f"gedeeltelijk aan {c['Deels']} en niet aan {c['Voldoet niet']}. {c['N.v.t.']} controls zijn niet van "
        f"toepassing. De totale score is {pct}%. Er zijn {len(high)} afwijkingen met een hoog risico."
    )
    _heading(doc, "Score per onderdeel", 2)
    score_rows = _scores(items, sections)
    _table(doc, ["Onderdeel", "Controls", "Voldoet", "Deels", "Voldoet niet", "N.v.t.", "Open", "Score"],
           [[s["name"], s["total"], s["pass"], s["partial"], s["fail"], s["na"], s["open"],
             f"{s['pct']}%" if s["pct"] is not None else "-"] for s in score_rows],
           widths=[5.0, 1.6, 1.6, 1.6, 1.8, 1.6, 1.6, 1.6])
    if fails:
        _heading(doc, "Belangrijkste bevindingen", 2)
        _table(doc, ["ID", "Bevinding", "Risico"], [[i["id"], i["title_nl"], i["finalRisk"]] for i in fails[:10]],
               widths=[2.0, 12.0, 2.5])

    # ------------------------------------------------------------ scope en methode
    _heading(doc, "2. Scope en werkwijze", 1)
    doc.add_paragraph(
        f"De audit is uitgevoerd aan de hand van de {bm['name']} versie {bm['version']}, niveau(s) "
        f"{', '.join(doc_findings['levels'])}. De configuratie is met alleen-lezen-rechten uitgelezen via een "
        "app-registratie met certificaatauthenticatie (Microsoft Graph, Exchange Online en Microsoft Teams). "
        "Iedere control is automatisch getoetst aan de eis uit de benchmark of, waar dat niet via een API kan, "
        "handmatig beoordeeld. Alle uitkomsten zijn vervolgens door de auditor beoordeeld en waar nodig "
        "aangepast."
    )
    doc.add_paragraph(
        "Het bewijs per control (ruwe configuratiegegevens, tijdstip en tenant) is vastgelegd met een SHA-256-hash. "
        "In bijlage A staat het overzicht van bewijsbestanden en hashes, zodat achteraf aantoonbaar is dat het "
        "bewijs niet is gewijzigd."
    )
    if screenshots and any(i.get("evidenceImage") for i in items):
        doc.add_paragraph(
            "Bij iedere control waarvoor gegevens zijn opgehaald is het bewijs ook weergegeven als terminalvenster: het "
            "commando waarmee de gegevens zijn opgehaald, de relevante uitvoer, de tenant en het tijdstip. Deze "
            "weergave is gemaakt uit het vastgelegde bewijsbestand; de hash daarvan staat onder iedere afbeelding."
        )
    if doc_findings.get("collectionErrors"):
        doc.add_paragraph("Bij het ophalen van de volgende gegevens zijn fouten opgetreden; de betreffende controls "
                          "zijn handmatig beoordeeld:")
        for e in doc_findings["collectionErrors"]:
            doc.add_paragraph(f"{e['dataset']}: {e.get('error', '')}", style="List Bullet")

    # ------------------------------------------------------------ bevindingen
    _heading(doc, "3. Bevindingen per onderdeel", 1)
    n = 0
    for sid, name in sections.items():
        sub = sorted([i for i in items if i["section"] == sid], key=lambda i: _key(i["id"]))
        if not sub:
            continue
        n += 1
        _heading(doc, f"3.{n} {name}", 2)
        for i in sub:
            _heading(doc, f"{i['id']} {i['title_nl']}", 3)
            t = _table(doc, ["Onderdeel", "Toelichting"], [
                ["CIS-control", f"{i['title']} ({i['level']}, {i['profile']})"],
                ["Oordeel", _verdict(i)],
                ["Risico", i["finalRisk"]],
                ["Waarneming", i["summary"]],
                ["Norm", i["expected"]],
                ["Toelichting auditor", i["auditorComment"] or "-"],
                ["Advies", (i["advice"] if i["verdict"] in ("Voldoet niet", "Deels", None) else "-") or "-"],
                ["Bewijs", f"{i['evidenceFile']} (SHA-256 {i['evidenceSha256'][:16]}…)" if i.get("evidenceFile")
                           else "Geen opgehaalde gegevens (handmatige beoordeling)"],
            ])
            _shade(t.rows[2].cells[1], VERDICT_COLOR.get(i["verdict"], "FFFFFF"))
            img = run_dir / i["evidenceImage"] if screenshots and i.get("evidenceImage") else None
            if img and img.exists():
                doc.add_picture(str(img), width=Cm(16.5))
                cap = doc.add_paragraph()
                cr = cap.add_run(f"Bewijs {i['id']}: weergave van {i['evidenceFile']}")
                cr.italic = True
                cr.font.size = Pt(8)
            if i["verdict"] in ("Voldoet niet", "Deels") and i.get("rationale"):
                doc.add_paragraph(f"Waarom dit belangrijk is: {i['rationale']}")

    # ------------------------------------------------------------ bijlage
    _heading(doc, "Bijlage A. Bewijsoverzicht", 1)
    manifest_hash = (run_dir / "manifest.sha256").read_text(encoding="utf-8").split()[0]
    doc.add_paragraph(f"Hash van het bewijsmanifest (manifest.json): {manifest_hash}")
    _table(doc, ["Control", "Bewijsbestand", "SHA-256"],
           [[i["id"], i["evidenceFile"], i["evidenceSha256"]]
            for i in sorted(items, key=lambda i: _key(i["id"])) if i.get("evidenceFile")],
           widths=[1.8, 4.2, 10.5])

    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)


def build_excel(out: Path, doc_findings: dict, items: list[dict]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Controls"
    header = ["ID", "Onderdeel", "Control (NL)", "CIS-titel", "Niveau", "Licentie", "Automatisch resultaat",
              "Eindoordeel", "Risico", "Waarneming", "Norm", "Toelichting auditor", "Advies", "Beoordeeld door",
              "Bewijsbestand", "SHA-256 bewijs", "Screenshot"]
    widths = [9, 22, 40, 50, 7, 8, 14, 14, 9, 50, 40, 40, 50, 16, 24, 66, 24]
    for col, (h, w) in enumerate(zip(header, widths), start=1):
        c = ws.cell(row=1, column=col, value=h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3864")
        ws.column_dimensions[c.column_letter].width = w
    for r, i in enumerate(sorted(items, key=lambda i: _key(i["id"])), start=2):
        row = [i["id"], i["sectionName"], i["title_nl"], i["title"], i["level"], i["profile"], i["status_nl"],
               _verdict(i), i["finalRisk"], i["summary"], i["expected"], i["auditorComment"], i["advice"],
               i.get("reviewer") or "", i["evidenceFile"], i["evidenceSha256"]]
        for col, v in enumerate(row, start=1):
            c = ws.cell(row=r, column=col, value=v)
            c.alignment = Alignment(wrap_text=True, vertical="top")
        if i.get("evidenceImage"):
            # de bijlage staat in report/, het bewijs in evidence/
            link = ws.cell(row=r, column=17, value=i["evidenceImage"])
            link.hyperlink = f"../{i['evidenceImage']}"
            link.font = Font(color="0563C1", underline="single")
        ws.cell(row=r, column=8).fill = PatternFill("solid", fgColor=VERDICT_COLOR.get(i["verdict"], "FFFFFF"))
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions

    s = wb.create_sheet("Samenvatting")
    sections = {x["section"]: x["name"] for x in doc_findings["summary"]["sections"]}
    s.append(["Onderdeel", "Controls", "Voldoet", "Deels", "Voldoet niet", "N.v.t.", "Open", "Score %"])
    for cell in s[1]:
        cell.font = Font(bold=True)
    for row in _scores(items, sections):
        s.append([row["name"], row["total"], row["pass"], row["partial"], row["fail"], row["na"], row["open"], row["pct"]])
    s.column_dimensions["A"].width = 32
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)


def _house_chapters(items: list[dict], text: str | None):
    """Bevindingen per hoofdstuk: uit de bevindingen zelf, of uit een (bijgewerkt) conceptrapport in .txt."""
    from .textreport import chapters
    from .wordreport import CHAPTER_TITLES, Chapter, chapter_impact, finding_refs, parse_text_report

    risk = {i["id"]: (i["finalRisk"] if i.get("finalRisk") in ("Hoog", "Midden", "Laag") else i["impact"]) for i in items}
    if text:
        _, out = parse_text_report(text, risk)
    else:
        out = [Chapter(number=c["section"], title=CHAPTER_TITLES.get(c["section"], c["sectionName"]), intro=c["intro"],
                       cis_lines=c["cis"], risk=c["risk"], advice=c["advice"], impact=chapter_impact(c["ids"], risk),
                       control_ids=c["ids"]) for c in chapters(items)]
    finding_refs(out)
    return out


def build_report(run_dir: Path, final: bool = False, template: Path | None = None, screenshots: bool = True,
                 house: bool = True, author: str | None = None, doc_code: str | None = None,
                 text: str | None = None) -> dict:
    """house=True (standaard): rapport in het eigen sjabloon (templates/rapport-template.docx), met per hoofdstuk
    één bevinding. text = optioneel een bijgewerkt conceptrapport (.txt) als bron voor de bevindingen."""
    from .wordreport import DEFAULT_TEMPLATE, build_template_report, date_nl, document_code

    run_dir = Path(run_dir)
    doc_findings, items, unreviewed = merged_findings(run_dir)
    if final and unreviewed:
        raise ReportNotFinal(f"{len(unreviewed)} control(s) zijn nog niet beoordeeld: {', '.join(unreviewed)}")
    build_manifest(run_dir)  # manifest vastleggen vóór het rapport, zodat de hash in het rapport klopt
    run = doc_findings["run"]
    stamp = datetime.now().strftime("%Y%m%d")
    base = f"CIS-M365-audit_{(run.get('customer') or 'klant').replace(' ', '-')}_{stamp}"
    suffix = "" if not unreviewed else "_CONCEPT"
    word = run_dir / "report" / f"{base}{suffix}.docx"
    excel = run_dir / "report" / f"{base}{suffix}_bijlage.xlsx"
    house_template = template if (house and template) else DEFAULT_TEMPLATE
    if house and house_template.exists():
        try:
            collected = datetime.fromisoformat((run.get("finishedAt") or run.get("startedAt") or "").replace("Z", "+00:00"))
        except ValueError:
            collected = None
        today = datetime.now()
        reviewers = sorted({i["reviewer"] for i in items if i.get("reviewer")})
        values = {
            "klant": run.get("customer") or "",
            "startdatum": date_nl(collected or today),
            "rapportdatum": date_nl(today),
            "auteur": author or (", ".join(reviewers) if reviewers else run.get("operator") or ""),
            "documentcode": doc_code or document_code(run.get("customer") or "", today),
            "bijlage": excel.name,
            "systeem": f"Microsoft 365 tenant {run.get('tenantDomain') or ''}".strip(),
        }
        build_template_report(word, _house_chapters(items, text), values, house_template)
    else:
        build_word(run_dir, word, doc_findings, items, unreviewed, template, screenshots)
    build_excel(excel, doc_findings, items)
    return {"word": word, "excel": excel, "draft": bool(unreviewed), "unreviewed": unreviewed,
            "manifestSha256": sha256_file(run_dir / "manifest.json")}
