"""Rapport in het eigen Word-sjabloon van het team (templates/rapport-template.docx).

Het sjabloon is een gewoon Word-document met plaatshouders tussen dubbele accolades. Tekst, opmaak, voorblad,
koppen en vaste hoofdstukken kunnen in Word worden aangepast, zolang de plaatshouders blijven staan:

    {{klant}} {{startdatum}} {{einddatum}} {{rapportdatum}} {{auteur}} {{documentcode}} {{bijlage}}

    Telling per impact (tabel in de managementsamenvatting):
    {{n.kritiek}} {{n.hoog}} {{n.middel}} {{n.laag}} {{n.informatief}}

    Resultatentabel (de rij met deze plaatshouders wordt per bevinding herhaald):
    {{r.ref}} {{r.impact}} {{r.titel}}

    Bevinding (de kop met {{b.titel}} en de tabel erna worden per hoofdstuk herhaald):
    {{b.titel}} {{b.ref}} {{b.impact}} {{b.systeem}} {{b.samenvatting}}

{{b.samenvatting}} wordt vervangen door de blokken Beschrijving, CIS-regels, Risico en Aanbeveling. De POC en de
CVSS-score vult het team zelf in; die tekst uit het sjabloon blijft staan.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

DEFAULT_TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "rapport-template.docx"

# impact uit de catalogus -> indeling van het rapport, en de kleur van de impactcel
IMPACT_NL = {"Kritiek": "Kritiek", "Hoog": "Hoog", "Midden": "Middel", "Middel": "Middel", "Laag": "Laag",
             "Informatief": "Informatief"}
IMPACT_ORDER = ["Kritiek", "Hoog", "Middel", "Laag", "Informatief"]
IMPACT_FILL = {"Kritiek": "7030A0", "Hoog": "FF0000", "Middel": "FFC000", "Laag": "92D050", "Informatief": "00B0F0"}

W_P, W_T, W_TR, W_TBL = qn("w:p"), qn("w:t"), qn("w:tr"), qn("w:tbl")
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


@dataclass
class Chapter:
    """Eén bevinding in het rapport = één CIS-hoofdstuk met afwijkingen."""
    number: str
    title: str                      # bijv. "Microsoft 365 Admin Center"
    intro: str
    cis_lines: list[str]            # "CIS 1.1.1 Ensure ..."
    risk: str
    advice: str
    impact: str = "Middel"
    control_ids: list[str] = field(default_factory=list)


# ------------------------------------------------------------------------------------------------ tekst vervangen
def _texts(p):
    """w:t-elementen die echt bij deze alinea horen (niet bij een tekstvak dat erin genest is)."""
    out = []
    for t in p.iter(W_T):
        anc = t.getparent()
        while anc is not None and anc.tag != W_P:
            anc = anc.getparent()
        if anc is p:
            out.append(t)
    return out


def replace_in_paragraph(p, old: str, new: str) -> bool:
    """Vervangt tekst in een alinea, ook als Word de tekst over meerdere runs heeft verdeeld. De opmaak van de
    eerste run van de match blijft behouden."""
    nodes = _texts(p)
    full = "".join(t.text or "" for t in nodes)
    if old not in full:
        return False
    for start in reversed([m.start() for m in re.finditer(re.escape(old), full)]):
        end = start + len(old)
        pos, first = 0, None
        for t in nodes:
            txt = t.text or ""
            a, b = pos, pos + len(txt)
            if b > start and a < end:
                if first is None:
                    first = t
                    t.text = txt[:start - a] + new + (txt[end - a:] if end <= b else "")
                else:
                    t.text = txt[end - a:] if end < b else ""
                t.set(XML_SPACE, "preserve")
            pos = b
    return True


def _parts(doc):
    seen = set()
    for rel in doc.part.package.iter_parts():
        el = getattr(rel, "_element", None)
        if el is not None and id(el) not in seen:
            seen.add(id(el))
            yield el


def replace_everywhere(doc, mapping: dict[str, str]) -> None:
    for el in _parts(doc):
        for p in el.iter(W_P):
            for old, new in mapping.items():
                if "{{" in "".join(t.text or "" for t in _texts(p)):
                    replace_in_paragraph(p, old, new)


# ------------------------------------------------------------------------------------------------ hulpfuncties
def _text(el) -> str:
    return "".join(t.text or "" for t in el.iter(W_T))


def _find(body, tag, needle):
    return next((el for el in body.iter(tag) if needle in _text(el)), None)


def _set_fill(cell_el, impact):
    """Achtergrond van de impactcel in de kleur van de impact, met leesbare tekstkleur."""
    for shd in cell_el.iter(qn("w:shd")):
        shd.set(qn("w:fill"), IMPACT_FILL.get(impact, "FFC000"))
    color = "FFFFFF" if impact in ("Kritiek", "Hoog") else "000000"
    for run in cell_el.iter(qn("w:r")):
        rpr = run.find(qn("w:rPr"))
        if rpr is None:
            rpr = run.makeelement(qn("w:rPr"), {})
            run.insert(0, rpr)
        for c in rpr.findall(qn("w:color")):
            rpr.remove(c)
        rpr.append(rpr.makeelement(qn("w:color"), {qn("w:val"): color}))


def _fill_samenvatting(p_proto, chapter: Chapter):
    """Vervangt de alinea met {{b.samenvatting}} door de tekstblokken van het hoofdstuk."""
    blocks: list[tuple[str, bool]] = [("Beschrijving:", True), (chapter.intro, False), ("", False)]
    blocks += [(line, False) for line in chapter.cis_lines]
    blocks += [("", False), ("Risico:", True), (chapter.risk, False), ("", False),
               ("Aanbeveling:", True), (chapter.advice, False)]
    parent = p_proto.getparent()
    idx = parent.index(p_proto)
    for i, (text, bold) in enumerate(blocks):
        p = copy.deepcopy(p_proto)
        nodes = _texts(p)
        for t in nodes[1:]:
            t.text = ""
        if nodes:
            nodes[0].text = text
            nodes[0].set(XML_SPACE, "preserve")
            run = nodes[0].getparent()
            rpr = run.find(qn("w:rPr"))
            if bold:
                if rpr is None:
                    rpr = run.makeelement(qn("w:rPr"), {})
                    run.insert(0, rpr)
                if rpr.find(qn("w:b")) is None:
                    rpr.append(rpr.makeelement(qn("w:b"), {}))
        parent.insert(idx + i, p)
    parent.remove(p_proto)


# ------------------------------------------------------------------------------------------------ rapport
def build_template_report(out: Path, chapters: list[Chapter], values: dict[str, str],
                          template: Path | None = None) -> Path:
    doc = Document(str(template or DEFAULT_TEMPLATE))
    body = doc.element.body

    # telling per impact
    counts = {k: 0 for k in IMPACT_ORDER}
    for c in chapters:
        counts[c.impact] = counts.get(c.impact, 0) + 1
    mapping = {f"{{{{n.{k.lower()}}}}}": str(v) for k, v in counts.items()}

    # resultatentabel: rij per bevinding
    row = _find(body, W_TR, "{{r.ref}}")
    if row is not None:
        for c in chapters:
            new = copy.deepcopy(row)
            for p in new.iter(W_P):
                for k, v in (("{{r.ref}}", c.number), ("{{r.impact}}", c.impact), ("{{r.titel}}", c.title)):
                    replace_in_paragraph(p, k, v)
            for tc in new.iter(qn("w:tc")):
                if c.impact in _text(tc) and _text(tc).strip() == c.impact:
                    _set_fill(tc, c.impact)
            row.addprevious(new)
        row.getparent().remove(row)

    # bevindingen: kop + tabel per hoofdstuk
    head = _find(body, W_P, "{{b.titel}}")
    if head is not None:
        tbl = head.getnext()
        between = []
        while tbl is not None and tbl.tag != W_TBL:
            between.append(tbl)
            tbl = tbl.getnext()
        anchor = head
        for c in chapters:
            for proto in [head, *between, tbl]:
                el = copy.deepcopy(proto)
                for p in list(el.iter(W_P)) if el.tag != W_P else [el]:
                    if "{{b.samenvatting}}" in _text(p):
                        _fill_samenvatting(p, c)
                        continue
                    for k, v in (("{{b.titel}}", c.title), ("{{b.ref}}", c.number), ("{{b.impact}}", c.impact),
                                 ("{{b.systeem}}", values.get("systeem", ""))):
                        replace_in_paragraph(p, k, v)
                if el.tag == W_TBL:
                    first_row = next(el.iter(W_TR))
                    cells = list(first_row.iter(qn("w:tc")))
                    if cells:
                        _set_fill(cells[-1], c.impact)
                anchor.addnext(el)
                anchor = el
            if between:  # witregel na de tabel, zoals tussen kop en tabel
                spacer = copy.deepcopy(between[0])
                anchor.addnext(spacer)
                anchor = spacer
        for el in [head, *between, tbl]:
            el.getparent().remove(el)

    mapping.update({f"{{{{{k}}}}}": v for k, v in values.items()})
    replace_everywhere(doc, mapping)

    # inhoudsopgave en paginanummers bijwerken bij openen
    settings = doc.settings.element
    if settings.find(qn("w:updateFields")) is None:
        uf = settings.makeelement(qn("w:updateFields"), {qn("w:val"): "true"})
        settings.append(uf)
    doc.core_properties.title = f"M365 configuratiereview {values.get('klant', '')}".strip()
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


# ------------------------------------------------------------------------------------------------ invoer
CHAPTER_TITLES = {
    "1": "Microsoft 365 Admin Center", "2": "Microsoft 365 Defender", "3": "Microsoft Purview",
    "4": "Microsoft Intune", "5": "Microsoft Entra ID", "6": "Exchange Online", "7": "SharePoint en OneDrive",
    "8": "Microsoft Teams", "9": "Microsoft Fabric (Power BI)",
}


def chapter_impact(control_ids, impacts: dict[str, str]) -> str:
    """Hoogste catalogus-impact van de afwijkingen in het hoofdstuk (voorstel; het team stelt de CVSS-score vast)."""
    found = [IMPACT_NL.get(impacts.get(cid, ""), None) for cid in control_ids]
    found = [f for f in found if f]
    return min(found, key=IMPACT_ORDER.index) if found else "Middel"


def parse_text_report(text: str, impacts: dict[str, str] | None = None) -> tuple[dict, list[Chapter]]:
    """Leest een (eventueel met de hand bijgewerkt) conceptrapport in .txt-formaat terug."""
    impacts = impacts or {}
    lines = text.replace("\r\n", "\n").split("\n")
    meta = {}
    for line in lines[:8]:
        m = re.match(r"(Klant|Datum dataverzameling):\s*(.+)", line)
        if m:
            meta[m.group(1)] = m.group(2).strip()
    chapters, cur, mode = [], None, None
    for line in lines:
        m = re.match(r"^(\d+) ([A-Z0-9 ()&,/-]+)$", line.strip())
        if m and line.strip().isupper():
            cur = {"number": m.group(1), "intro": [], "cis": [], "risk": [], "advice": []}
            chapters.append(cur)
            mode = None
            continue
        if cur is None:
            continue
        s = line.strip()
        if s in ("Beschrijving:", "Risico:", "Aanbeveling:"):
            mode = {"Beschrijving:": "intro", "Risico:": "risk", "Aanbeveling:": "advice"}[s]
            continue
        if not s:
            continue
        if s.startswith("CIS ") and mode == "intro":
            cur["cis"].append(s)
        elif mode:
            cur[mode].append(s)
    out = []
    for c in chapters:
        ids = [l.split()[1] for l in c["cis"]]
        out.append(Chapter(number=c["number"], title=CHAPTER_TITLES.get(c["number"], c["number"]),
                           intro=" ".join(c["intro"]), cis_lines=c["cis"], risk=" ".join(c["risk"]),
                           advice=" ".join(c["advice"]), impact=chapter_impact(ids, impacts), control_ids=ids))
    return meta, out


def finding_refs(chapters: list[Chapter], prefix: str = "RT") -> None:
    for i, c in enumerate(chapters, start=1):
        c.number = f"{prefix}-{i:03d}"


def date_nl(d: date | datetime | None) -> str:
    return f"{d.day}-{d.month}-{d.year}" if d else ""


def document_code(customer: str, when: date) -> str:
    letters = re.sub(r"[^A-Za-z]", "", customer or "KLANT").upper()
    code = (letters[0] + re.sub(r"[AEIOU]", "", letters[1:]))[:3] if letters else "KLT"
    return f"{code}_M365_Q{(when.month - 1) // 3 + 1}_{when.year}"
