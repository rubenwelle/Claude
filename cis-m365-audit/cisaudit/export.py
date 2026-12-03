"""Export van alle afwijkingen met het bijbehorende bewijs, als basis voor een rapport (bijv. met Claude).

Inhoud van het zip-bestand:

    LEESMIJ.md          wat erin zit en een voorstel voor de opdracht aan Claude
    afwijkingen.md      leesbaar overzicht per hoofdstuk: per control oordeel, waarneming, norm, waarde, advies
    afwijkingen.json    hetzelfde, gestructureerd (incl. de opgehaalde waarden)
    bewijs/<id>.json    bewijsbestand per control (met SHA-256 in het manifest van de run)
    bewijs/<id>.png     terminalweergave van dat bewijs
    raw/<dataset>.json  de ruwe gegevens die de checks van deze afwijkingen gebruikten
    review/bewijs/...   handmatig bewijs dat de auditor bij de run heeft gezet
    SHA256SUMS          hash van ieder bestand in de export

Alleen controls die niet voldoen: het oordeel van de auditor gaat voor ('Voldoet niet' en 'Deels'); zonder
oordeel telt de automatische uitkomst 'Voldoet niet'.
"""
from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime
from pathlib import Path

from .review import merged_findings
from .textreport import BLOCK_NUMBER, BLOCK_ORDER, WORD_TITLES, block_of, is_deviation


class ExportNotReady(Exception):
    pass


def _key(cid: str):
    return tuple(int(p) for p in cid.split("."))


def _record(i: dict) -> dict:
    return {
        "id": i["id"],
        "cisTitel": i["title"],
        "titel": i["title_nl"],
        "hoofdstuk": WORD_TITLES[block_of(i["id"])],
        "hoofdstukNummer": BLOCK_NUMBER[block_of(i["id"])],
        "niveau": i["level"],
        "licentie": i["profile"],
        "automatischResultaat": i["status_nl"],
        "oordeelAuditor": i.get("verdict"),
        "risico": i.get("finalRisk") or i.get("impact"),
        "waarneming": i["summary"],
        "norm": i["expected"],
        "opgehaaldeWaarde": i.get("actual"),
        "waaromBelangrijk": i.get("rationale") or "",
        "advies": i.get("advice") or "",
        "notitieAuditor": i.get("auditorComment") or "",
        "beoordeeldDoor": i.get("reviewer") or "",
        "bewijs": [f"bewijs/{Path(p).name}" for p in (i.get("evidenceFile"), i.get("evidenceImage")) if p],
        "ruweGegevens": [{"bestand": f"raw/{d['name']}.json", "bron": d.get("source"), "opgehaald": d.get("collectedAt")}
                         for d in i.get("datasets") or []],
    }


def _value(v) -> str:
    s = json.dumps(v, ensure_ascii=False, indent=2, default=str)
    return s if len(s) <= 3000 else s[:3000] + "\n... (ingekort; volledige waarde in afwijkingen.json en het bewijsbestand)"


def _markdown(run: dict, records: list[dict]) -> str:
    out = [f"# Afwijkingen {run.get('customer') or ''}".rstrip(), "",
           f"- Tenant: {run.get('tenantDomain') or ''} ({run.get('tenantId') or ''})",
           f"- Gegevens opgehaald: {run.get('finishedAt') or run.get('startedAt') or ''}",
           f"- Aantal afwijkingen: {len(records)}", ""]
    for key in BLOCK_ORDER:
        sub = [r for r in records if block_of(r["id"]) == key]
        if not sub:
            continue
        out += [f"## {BLOCK_NUMBER[key]} {WORD_TITLES[key]}", ""]
        for r in sub:
            out += [f"### CIS {r['id']} {r['cisTitel']}", "",
                    f"- Titel (NL): {r['titel']}",
                    f"- Oordeel: {r['oordeelAuditor'] or r['automatischResultaat']} (automatisch: {r['automatischResultaat']})",
                    f"- Risico: {r['risico']}",
                    f"- Waarneming: {r['waarneming']}",
                    f"- Norm: {r['norm']}"]
            if r["notitieAuditor"]:
                out.append(f"- Notitie auditor (werknotitie, niet letterlijk overnemen): {r['notitieAuditor']}")
            if r["bewijs"]:
                out.append(f"- Bewijs: {', '.join(r['bewijs'])}")
            if r["ruweGegevens"]:
                out.append(f"- Ruwe gegevens: {', '.join(d['bestand'] for d in r['ruweGegevens'])}")
            if r["waaromBelangrijk"]:
                out.append(f"- Waarom belangrijk: {r['waaromBelangrijk']}")
            if r["advies"]:
                out.append(f"- Advies: {r['advies']}")
            if r["opgehaaldeWaarde"] not in (None, "", [], {}):
                out += ["", "Opgehaalde waarde:", "", "```json", _value(r["opgehaaldeWaarde"]), "```"]
            out.append("")
    return "\n".join(out) + "\n"


README = """# Export CIS Microsoft 365-audit: {customer}

Deze export bevat alle instellingen die niet voldoen ({count} controls), met het bijbehorende bewijs.

| Bestand | Inhoud |
|---|---|
| `afwijkingen.md` | Overzicht per hoofdstuk: oordeel, waarneming, norm, opgehaalde waarde en advies per control |
| `afwijkingen.json` | Hetzelfde, gestructureerd |
| `bewijs/` | Per control het bewijsbestand (`.json`) en de terminalweergave (`.png`) |
| `raw/` | De ruwe gegevens uit de tenant die de checks gebruikten |
| `review/bewijs/` | Handmatig bewijs van de auditor (als dat er is) |
| `SHA256SUMS` | Hash van ieder bestand in deze export |

Klant: {customer} ({domain}). Gegevens opgehaald: {collected}. Export gemaakt: {made}.

## Voorstel voor de opdracht aan Claude

Upload deze export (of `afwijkingen.md` met de bestanden uit `raw/`) en gebruik bijvoorbeeld:

> Maak op basis van deze export een opzet voor de rapportage. Eén blok per hoofdstuk zoals in
> `afwijkingen.md`. Per blok: "Beschrijving:" met een inleiding van maximaal twee zinnen over wat het hoofdstuk
> behandelt, gevolgd door de regels "CIS <nummer> <CIS-titel>" van de afwijkingen. Daarna één "Risico:": wat er
> concreet mis kan gaan voor deze organisatie, op basis van de opgehaalde waarden (aantallen, namen,
> instellingen). Geen opsomming van de afwijkingen die al in de beschrijving staan. Daarna één "Aanbeveling:",
> kort en bondig. Strikt feitelijk en alleen gebaseerd op de gegevens in de export, geen aannames. Verwijs niet
> naar CIS, behalve met de nummers in de beschrijving. Notities van de auditor zijn werknotities: gebruik ze als
> context, maar neem ze niet letterlijk over. Maak geen proof-of-concept; die voegt het team zelf toe.
"""


def build_export(run_dir: Path, require_reviewed: bool = True) -> Path:
    run_dir = Path(run_dir)
    doc, items, unreviewed = merged_findings(run_dir)
    if require_reviewed and unreviewed:
        raise ExportNotReady(f"{len(unreviewed)} control(s) zijn nog niet beoordeeld")
    run = doc.get("run") or {}
    devs = sorted([i for i in items if is_deviation(i)], key=lambda i: _key(i["id"]))
    records = [_record(i) for i in devs]

    files: dict[str, Path] = {}
    for i in devs:
        for rel in (i.get("evidenceFile"), i.get("evidenceImage")):
            if rel and (run_dir / rel).is_file():
                files[f"bewijs/{Path(rel).name}"] = run_dir / rel
        for d in i.get("datasets") or []:
            p = run_dir / "raw" / f"{d['name']}.json"
            if p.is_file():
                files[f"raw/{d['name']}.json"] = p
    manual = run_dir / "review" / "bewijs"
    if manual.is_dir():
        for p in sorted(manual.rglob("*")):
            if p.is_file():
                files[f"review/bewijs/{p.relative_to(manual).as_posix()}"] = p

    now = datetime.now()
    customer = run.get("customer") or "klant"
    texts = {
        "LEESMIJ.md": README.format(customer=customer, count=len(records), domain=run.get("tenantDomain") or "",
                                    collected=run.get("finishedAt") or run.get("startedAt") or "",
                                    made=now.strftime("%Y-%m-%d %H:%M")),
        "afwijkingen.md": _markdown(run, records),
        "afwijkingen.json": json.dumps({"klant": customer, "tenant": run.get("tenantDomain"),
                                        "tenantId": run.get("tenantId"),
                                        "gegevensOpgehaald": run.get("finishedAt") or run.get("startedAt"),
                                        "benchmark": doc.get("benchmark"), "niveaus": doc.get("levels"),
                                        "afwijkingen": records}, ensure_ascii=False, indent=2, default=str),
    }

    base = f"Export_{customer.replace(' ', '-')}_{now.strftime('%Y%m%d')}"
    out = run_dir / "export" / f"{base}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    sums = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in texts.items():
            data = text.encode("utf-8")
            z.writestr(f"{base}/{name}", data)
            sums.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
        for name, path in sorted(files.items()):
            data = path.read_bytes()
            z.writestr(f"{base}/{name}", data)
            sums.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
        z.writestr(f"{base}/SHA256SUMS", "\n".join(sums) + "\n")
    return out
