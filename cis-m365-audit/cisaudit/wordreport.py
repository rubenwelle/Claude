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


def _fill_lines(p_proto, lines: list[str]):
    """Vervangt de alinea met een plaatshouder door één alinea per regel (zelfde opmaak)."""
    parent = p_proto.getparent()
    idx = parent.index(p_proto)
    for i, text in enumerate(lines):
        p = copy.deepcopy(p_proto)
        nodes = _texts(p)
        for t in nodes[1:]:
            t.text = ""
        if nodes:
            nodes[0].text = text
            nodes[0].set(XML_SPACE, "preserve")
        parent.insert(idx + i, p)
    parent.remove(p_proto)


PPR_ORDER = ["pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl", "numPr",
             "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap",
             "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd", "snapToGrid",
             "spacing", "ind", "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc", "textDirection",
             "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr", "pPrChange"]
TRPR_ORDER = ["cnfStyle", "divId", "gridBefore", "gridAfter", "wBefore", "wAfter", "cantSplit", "trHeight",
              "tblHeader", "tblCellSpacing", "jc", "hidden", "ins", "del", "trPrChange"]


def _ordered_child(parent, tag, order):
    """Geeft het kind-element tag (zonder 'w:'), en maakt het op de schema-volgorde aan als het ontbreekt."""
    el = parent.find(qn("w:" + tag))
    if el is not None:
        return el
    el = parent.makeelement(qn("w:" + tag), {})
    pos = order.index(tag)
    for i, child in enumerate(parent):
        name = child.tag.split("}")[-1]
        if name in order and order.index(name) > pos:
            parent.insert(i, el)
            return el
    parent.append(el)
    return el


def _set_ppr(p, tag):
    ppr = p.find(qn("w:pPr"))
    if ppr is None:
        ppr = p.makeelement(qn("w:pPr"), {})
        p.insert(0, ppr)
    return _ordered_child(ppr, tag.removeprefix("w:"), PPR_ORDER)


def _set_trpr(tr, tag):
    trpr = tr.find(qn("w:trPr"))
    if trpr is None:
        trpr = tr.makeelement(qn("w:trPr"), {})
        tr.insert(0, trpr)
    return _ordered_child(trpr, tag, TRPR_ORDER)


# ------------------------------------------------------------------------------------------------ inhoudsopgave
TOC_LEVEL = {"Heading1Numbered": 1, "Kop1": 1, "Appendix": 1, "Kop2": 2, "Heading2Numbered": 2, "Kop3": 3,
             "Heading3Numbered": 3}


def _style(p):
    ppr = p.find(qn("w:pPr"))
    st = ppr.find(qn("w:pStyle")) if ppr is not None else None
    return st.get(qn("w:val")) if st is not None else None


def _headings(body):
    """(alinea, niveau, nummer, tekst) voor alle koppen in de inhoudsopgave, met het nummer zoals Word het toont."""
    out, h1, h2, h3, app = [], 0, 0, 0, 0
    for p in body.iter(W_P):
        st = _style(p)
        lvl = TOC_LEVEL.get(st)
        text = "".join(t.text or "" for t in _texts(p)).strip()
        if not lvl or not text:
            continue
        if st == "Appendix":
            app += 1
            out.append((p, 1, f"APPENDIX {chr(64 + app)}.", text))
        elif lvl == 1:
            h1, h2, h3 = h1 + 1, 0, 0
            out.append((p, 1, f"{h1}.", text))
        elif lvl == 2:
            h2, h3 = h2 + 1, 0
            out.append((p, 2, "", text))  # nummer staat in de koptekst zelf ("1.1 Resultaten")
        else:
            h3 += 1
            out.append((p, 3, f"{h1}.{max(h2, 1)}.{h3}", text))
    return out


def _bookmark(p, name, bid):
    start = p.makeelement(qn("w:bookmarkStart"), {qn("w:id"): str(bid), qn("w:name"): name})
    end = p.makeelement(qn("w:bookmarkEnd"), {qn("w:id"): str(bid)})
    ppr = p.find(qn("w:pPr"))
    (ppr.addnext if ppr is not None else (lambda e: p.insert(0, e)))(start)
    p.append(end)


def _run(p, text=None, tab=False, fld=None, instr=None):
    r = p.makeelement(qn("w:r"), {})
    if tab:
        r.append(r.makeelement(qn("w:tab"), {}))
    if fld:
        r.append(r.makeelement(qn("w:fldChar"), {qn("w:fldCharType"): fld}))
    if instr is not None:
        it = r.makeelement(qn("w:instrText"), {})
        it.text = instr
        it.set(XML_SPACE, "preserve")
        r.append(it)
    if text is not None:
        t = r.makeelement(qn("w:t"), {})
        t.text = text
        t.set(XML_SPACE, "preserve")
        r.append(t)
    return r


def rebuild_toc(doc, pages: dict[str, int] | None = None) -> bool:
    """Bouwt de inhoudsopgave opnieuw op uit de koppen van het rapport: elke regel is een link naar de kop met een
    PAGEREF-veld voor het paginanummer. Geeft False als het document geen inhoudsopgave heeft."""
    body = doc.element.body
    sdt = next((s for s in body.iter(qn("w:sdt")) if s.find(".//" + qn("w:docPartGallery")) is not None
                and "TOC" in "".join(x.text or "" for x in s.iter(qn("w:instrText")))), None)
    if sdt is None:
        return False
    content = sdt.find(qn("w:sdtContent"))
    entries = [p for p in content.findall(W_P) if (_style(p) or "").startswith("Inhopg")]
    if not entries:
        return False
    protos = {}
    for p in entries:
        protos.setdefault(_style(p), p)
    # oude _Toc-bladwijzers weg (ook de gekopieerde dubbele), daarna nieuwe op elke kop
    for tag in ("w:bookmarkStart", "w:bookmarkEnd"):
        for b in list(body.iter(qn(tag))):
            if tag == "w:bookmarkStart" and not (b.get(qn("w:name")) or "").startswith("_Toc"):
                continue
            if tag == "w:bookmarkEnd":
                bid = b.get(qn("w:id"))
                if any(s.get(qn("w:id")) == bid and not (s.get(qn("w:name")) or "").startswith("_Toc")
                       for s in body.iter(qn("w:bookmarkStart"))):
                    continue
            b.getparent().remove(b)
    heads = _headings(body)
    insert_at = content.index(entries[0])
    last = entries[-1]
    for p in entries:
        content.remove(p)
    for i, (hp, lvl, num, text) in enumerate(heads):
        name = f"_TocCis{i + 1:04d}"
        _bookmark(hp, name, 90000 + i)
        # niveau 3 als ingesprongen niveau-2-regel: dezelfde tabstop voor het paginanummer
        style = "Inhopg1" if lvl == 1 else "Inhopg2"
        proto = protos.get(style)
        if proto is None:
            proto = next(iter(protos.values()))
        p = copy.deepcopy(proto)
        for child in list(p):
            if child.tag != qn("w:pPr"):
                p.remove(child)
        if lvl == 3:
            _set_ppr(p, "w:ind").set(qn("w:left"), "440")
        if i == 0:  # begin van het TOC-veld
            p.append(_run(p, fld="begin"))
            p.append(_run(p, instr=' TOC \\o "1-3" \\h \\z \\u '))
            p.append(_run(p, fld="separate"))
        link = p.makeelement(qn("w:hyperlink"), {qn("w:anchor"): name, qn("w:history"): "1"})
        if num and lvl == 1:
            link.append(_run(p, num))
            link.append(_run(p, tab=True))
        link.append(_run(p, f"{num} {text}" if num and lvl == 3 else text))
        link.append(_run(p, tab=True))
        link.append(_run(p, fld="begin"))
        link.append(_run(p, instr=f" PAGEREF {name} \\h "))
        link.append(_run(p, fld="separate"))
        link.append(_run(p, str((pages or {}).get(name, ""))))
        link.append(_run(p, fld="end"))
        p.append(link)
        if i == len(heads) - 1:
            p.append(_run(p, fld="end"))
        content.insert(insert_at + i, p)
    # het oorspronkelijke einde van het veld stond in de laatste regel of een losse alinea erna
    for p in content.findall(W_P):
        if p in [x for x in content.findall(W_P)][insert_at:insert_at + len(heads)]:
            continue
        for r in list(p.findall(qn("w:r"))):
            fc = r.find(qn("w:fldChar"))
            if fc is not None and fc.get(qn("w:fldCharType")) == "end":
                p.remove(r)
    return True


def _dedupe_para_ids(doc):
    """Gekopieerde alinea's hebben dezelfde w14:paraId; Word wil die uniek. Dubbele worden weggelaten."""
    w14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"
    seen = set()
    for p in doc.element.body.iter(W_P, W_TR):
        pid = p.get(w14 + "paraId")
        if pid is None:
            continue
        if pid in seen:
            p.attrib.pop(w14 + "paraId", None)
            p.attrib.pop(w14 + "textId", None)
        else:
            seen.add(pid)


def _page_numbers(docx: Path) -> dict[str, int]:
    """Paginanummers van de koppen via LibreOffice (PDF) en pdftotext, als die beschikbaar zijn."""
    import shutil
    import subprocess
    import tempfile
    if not (shutil.which("soffice") and shutil.which("pdftotext")):
        return {}
    doc = Document(str(docx))
    heads = _headings(doc.element.body)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", tmp, str(docx)],
                           check=True, capture_output=True, timeout=180)
            pdf = Path(tmp) / (docx.stem + ".pdf")
            txt = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], check=True, capture_output=True,
                                 timeout=60).stdout.decode("utf-8", "replace")
        except Exception:
            return {}
    pages = [re.sub(r"\s+", " ", pg) for pg in txt.split("\f")]
    out, start = {}, 3  # na voorblad, versiebeheer en inhoudsopgave
    for i, (_, lvl, num, text) in enumerate(heads):
        needle = re.sub(r"\s+", " ", text)
        for n in range(start, len(pages)):
            if needle in pages[n]:
                out[f"_TocCis{i + 1:04d}"] = n + 1
                start = n
                break
    return out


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
        for n, c in enumerate(chapters):
            fills = {"{{b.samenvatting}}": [c.intro, "", *c.cis_lines] if c.intro else list(c.cis_lines),
                     "{{b.risico}}": [c.risk], "{{b.aanbeveling}}": [c.advice]}
            for proto in [head, *between, tbl]:
                el = copy.deepcopy(proto)
                if el.tag == W_P and n > 0 and proto is head:
                    _set_ppr(el, "w:pageBreakBefore")  # elke bevinding op een eigen pagina
                for p in list(el.iter(W_P)) if el.tag != W_P else [el]:
                    key = next((k for k in fills if k in _text(p)), None)
                    if key:
                        _fill_lines(p, fills[key])
                        continue
                    for k, v in (("{{b.titel}}", c.title), ("{{b.ref}}", c.number), ("{{b.impact}}", c.impact),
                                 ("{{b.systeem}}", values.get("systeem", ""))):
                        replace_in_paragraph(p, k, v)
                if el.tag == W_TBL:
                    rows = list(el.iter(W_TR))
                    if len(rows) > 1:  # POC-rij niet los op de volgende pagina
                        for p in rows[-2].iter(W_P):
                            _set_ppr(p, "w:keepNext")
                        _set_trpr(rows[-1], "cantSplit")
                    first_row = rows[0]
                    cells = list(first_row.iter(qn("w:tc")))
                    if cells:
                        _set_fill(cells[-1], c.impact)
                anchor.addnext(el)
                anchor = el
        for el in [head, *between, tbl]:
            el.getparent().remove(el)

    mapping.update({f"{{{{{k}}}}}": v for k, v in values.items()})
    replace_everywhere(doc, mapping)

    doc.core_properties.title = f"M365 configuratiereview {values.get('klant', '')}".strip()
    out.parent.mkdir(parents=True, exist_ok=True)
    settings = doc.settings.element
    for uf in settings.findall(qn("w:updateFields")):
        settings.remove(uf)
    has_toc = rebuild_toc(doc)
    _dedupe_para_ids(doc)
    doc.save(str(out))
    if has_toc:
        # paginanummers invullen; lukt dat niet (geen LibreOffice), dan werkt Word ze bij het openen bij
        pages = _page_numbers(out)
        doc = Document(str(out))
        rebuild_toc(doc, pages)
        if not pages:
            settings = doc.settings.element
            settings.append(settings.makeelement(qn("w:updateFields"), {qn("w:val"): "true"}))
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
