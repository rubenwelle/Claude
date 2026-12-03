"""Bewijs als terminal-screenshot (PNG).

Per control wordt het bewijsdocument (evidence/<id>.json) weergegeven als een
PowerShell-venster: de tenant, het tijdstip, de commando's waarmee de gegevens
zijn opgehaald, de relevante uitvoer en de uitkomst van de check. De PNG wordt
uitsluitend uit het JSON-bewijs opgebouwd, zodat de afbeelding altijd overeenkomt
met het onderliggende (gehashte) bewijs. Onderaan staat daarom de SHA-256 van
het JSON-bestand waaruit de afbeelding is gemaakt.
"""
from __future__ import annotations

import os
import textwrap
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from . import __version__

COLS = 118            # tekens per regel in het venster
MAX_OUTPUT_LINES = 48  # daarna afkappen met een verwijzing naar het JSON-bestand
FONT_SIZE = 15
PAD = 18
TITLE_H = 34
FOOTER_H = 46
PROMPT = "PS /cis-audit> "

# Windows Terminal "Campbell"
BG = (12, 12, 12)
FG = (204, 204, 204)
DIM = (118, 118, 118)
YELLOW = (249, 241, 165)
GREEN = (22, 198, 12)
RED = (231, 72, 86)
CYAN = (97, 214, 214)
BLUE = (59, 120, 255)
TITLE_BG = (32, 32, 32)
FOOTER_BG = (240, 240, 240)
FOOTER_FG = (70, 70, 70)

STATUS_STYLE = {
    "PASS": ("VOLDOET", GREEN),
    "FAIL": ("VOLDOET NIET", RED),
    "NOT_APPLICABLE": ("N.V.T.", CYAN),
    "ERROR": ("FOUT BIJ OPHALEN", RED),
    "MANUAL": ("HANDMATIG", YELLOW),
}

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    "C:/Windows/Fonts/consola.ttf",
    "/System/Library/Fonts/Menlo.ttc",
    "/Library/Fonts/Menlo.ttc",
]
_font_cache: dict[int, ImageFont.ImageFont] = {}


def _font(size: int = FONT_SIZE):
    if size not in _font_cache:
        paths = [os.environ.get("CIS_SCREENSHOT_FONT")] + FONT_CANDIDATES
        font = None
        for p in paths:
            if p and Path(p).exists():
                try:
                    font = ImageFont.truetype(p, size)
                    break
                except OSError:
                    continue
        _font_cache[size] = font or ImageFont.load_default(size=size)
    return _font_cache[size]


# ---------------------------------------------------------------- commando's

def command_for(source: str | None) -> str:
    """Zet de bron uit de collector om naar het commando zoals de auditor het zou typen."""
    if not source:
        return "# bron onbekend"
    s = source.strip()
    if s.upper().startswith("GET /"):
        path, _, note = s[4:].strip().partition(" ")
        cmd = f"Invoke-MgGraphRequest -Method GET -Uri 'https://graph.microsoft.com{path}'"
        return f"{cmd}  # {note.strip('() ')}" if note else cmd
    return s


# ---------------------------------------------------------------- PowerShell-achtige opmaak

def _scalar(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, (list, tuple)) and not v:
        return "(geen)"
    if isinstance(v, (list, tuple)):
        return "{" + ", ".join(_scalar(x) for x in v) + "}"
    if isinstance(v, dict):
        return "@{" + "; ".join(f"{k}={_scalar(x)}" for k, x in v.items()) + "}"
    return str(v).replace("\r", " ").replace("\n", " ")


def _is_scalar(v: Any) -> bool:
    return not isinstance(v, (dict, list, tuple)) or (isinstance(v, (list, tuple)) and all(
        not isinstance(x, (dict, list, tuple)) for x in v))


def _format_list(obj: dict) -> list[str]:
    if not obj:
        return []
    w = max(len(str(k)) for k in obj)
    out = []
    for k, v in obj.items():
        head = f"{str(k):<{w}} : "
        val = _scalar(v)
        wrapped = textwrap.wrap(val, COLS - len(head)) or [""]
        out.append(head + wrapped[0])
        out += [" " * len(head) + x for x in wrapped[1:]]
    return out


def _format_table(rows: list[dict]) -> list[str] | None:
    keys: list[str] = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    cells = [[_scalar(r.get(k)) for k in keys] for r in rows]
    widths = [max([len(k)] + [len(c[i]) for c in cells]) for i, k in enumerate(keys)]
    if sum(widths) + len(widths) - 1 > COLS:
        return None
    line = lambda vals: " ".join(f"{v:<{widths[i]}}" for i, v in enumerate(vals)).rstrip()
    return [line(keys), line(["-" * len(k) for k in keys])] + [line(c) for c in cells]


def format_value(v: Any) -> list[str]:
    """Weergave zoals PowerShell die standaard zou tonen (Format-Table / Format-List)."""
    if isinstance(v, list):
        if not v:
            return ["(geen)"]
        if all(isinstance(x, dict) for x in v):
            if all(_is_scalar(val) for x in v for val in x.values()):
                t = _format_table(v)
                if t:
                    return t
            out = []
            for x in v:
                out += _format_list(x) + [""]
            return out[:-1]
        return [_scalar(x) for x in v]
    if isinstance(v, dict):
        if not v:
            return ["(geen)"]
        if all(_is_scalar(x) for x in v.values()):
            return _format_list(v)
        out = []
        scalars = {k: x for k, x in v.items() if _is_scalar(x)}
        if scalars:
            out += _format_list(scalars) + [""]
        for k, x in v.items():
            if k in scalars:
                continue
            out.append(("#", f"── {k} ──"))
            out += format_value(x) + [""]
        return out[:-1] if out and out[-1] == "" else out
    return [_scalar(v)]


# ---------------------------------------------------------------- tekening

def _fmt_ts(iso: str | None) -> str:
    if not iso:
        return "onbekend"
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%d-%m-%Y %H:%M:%S %Z").strip()
    except ValueError:
        return iso


def _wrap(text: str, width: int = COLS) -> list[str]:
    return textwrap.wrap(text, width, break_long_words=True, break_on_hyphens=False) or [""]


def build_lines(ev: dict, evidence_file: str) -> list[tuple[tuple[int, int, int], str]]:
    """Regels (kleur, tekst) van het terminalvenster."""
    lines: list[tuple[tuple[int, int, int], str]] = []

    def add(color, text):
        for i, part in enumerate(_wrap(text)):
            lines.append((color, part if i == 0 else "  " + part))

    t = ev.get("tenant") or {}
    c = ev.get("control") or {}
    datasets = ev.get("sourceDatasets") or []
    collected = sorted(d.get("collectedAt") for d in datasets if d.get("collectedAt"))
    add(GREEN, f"# Tenant    : {t.get('customer') or ''} ({t.get('tenantDomain') or ''}, {t.get('tenantId') or ''})")
    add(GREEN, f"# Control   : CIS {c.get('id')} ({c.get('level')}) {c.get('title')}")
    add(GREEN, f"# Opgehaald : {_fmt_ts(collected[0]) if collected else 'n.v.t.'}")
    lines.append((FG, ""))
    if datasets:
        for d in datasets:
            add(YELLOW, PROMPT + command_for(d.get("source")))
    else:
        add(YELLOW, PROMPT + "# geen gegevens opgehaald voor deze control")

    body = ev.get("evidence") or {}
    body = {k: v for k, v in body.items() if k != "traceback"}
    if not body and ev.get("actual") is not None and ev.get("status") != "ERROR":
        body = ev.get("actual")
    out = format_value(body) if body not in ({}, None) else []
    if out:
        lines.append((FG, ""))
        shown = 0
        for item in out:
            color, text = (DIM, item[1]) if isinstance(item, tuple) else (FG, item)
            for part in _wrap(text) if text else [""]:
                if shown >= MAX_OUTPUT_LINES:
                    break
                lines.append((color, part))
                shown += 1
        total = sum(len(_wrap(x[1] if isinstance(x, tuple) else x)) for x in out)
        if total > shown:
            lines.append((DIM, f"... nog {total - shown} regel(s); volledige uitvoer in {evidence_file}"))

    lines.append((FG, ""))
    label, color = STATUS_STYLE.get(ev.get("status"), (ev.get("status") or "?", FG))
    add(color, f"{PROMPT}# Resultaat : {label} - {ev.get('summary') or ''}")
    if ev.get("expected"):
        add(FG, f"{PROMPT}# Norm      : {ev['expected']}")
    return lines


def render_evidence_png(ev: dict, evidence_file: str, evidence_sha256: str, out: Path) -> Path:
    """Maakt de PNG voor één bewijsdocument en geeft het pad terug."""
    font = _font()
    small = _font(12)
    lines = build_lines(ev, evidence_file)
    cw = font.getlength("M")
    lh = int(FONT_SIZE * 1.45)
    width = int(PAD * 2 + cw * COLS)
    height = TITLE_H + PAD + lh * len(lines) + PAD + FOOTER_H

    img = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(img)

    # titelbalk met tabblad, zoals Windows Terminal
    d.rectangle([0, 0, width, TITLE_H], fill=TITLE_BG)
    tenant = (ev.get("tenant") or {}).get("tenantDomain") or ""
    tab = f"PowerShell  |  CIS {(ev.get('control') or {}).get('id')}  |  {tenant}"
    tab_w = int(small.getlength(tab)) + 28
    d.rounded_rectangle([8, 6, 8 + tab_w, TITLE_H + 6], radius=6, fill=BG)
    d.text((22, 11), tab, font=small, fill=FG)
    for i, sym in enumerate(("✕", "□", "–")):
        d.text((width - 30 - i * 40, 9), sym, font=small, fill=DIM)

    y = TITLE_H + PAD
    for color, text in lines:
        d.text((PAD, y), text, font=font, fill=color)
        y += lh

    # voettekst: herleidbaar naar het JSON-bewijs
    d.rectangle([0, height - FOOTER_H, width, height], fill=FOOTER_BG)
    foot = f"Weergave van {evidence_file}  ·  SHA-256 {evidence_sha256}"
    d.text((PAD, height - FOOTER_H + 7), foot, font=small, fill=FOOTER_FG)
    foot2 = f"Gemaakt uit het vastgelegde bewijs op {_fmt_ts(ev.get('evaluatedAt'))}  ·  cisaudit {__version__}"
    d.text((PAD, height - FOOTER_H + 25), foot2, font=small, fill=FOOTER_FG)

    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.quantize(colors=64, method=Image.Quantize.MEDIANCUT).save(out, format="PNG", optimize=True)
    return out
