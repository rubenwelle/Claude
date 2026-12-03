"""Evalueert een run: voert alle checks uit op de ruwe data, legt bewijs vast
en schrijft results/findings.json."""
from __future__ import annotations

import json
import traceback
from collections import Counter
from pathlib import Path

from . import __version__
from .catalog import Catalog, Control, load_catalog
from .checks import REGISTRY
from .evidence import build_manifest, now_iso, sha256_file, write_json
from .model import ERROR, FAIL, MANUAL, NOT_APPLICABLE, PASS, STATUS_NL, CheckResult
from .rawdata import MissingDataset, RawData
from .screenshot import render_evidence_png


def load_json(path: Path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _run_control(control: Control, raw: RawData) -> CheckResult:
    if not control.automated:
        return CheckResult(MANUAL, "Handmatige beoordeling vereist", expected="Zie instructie")
    fn = REGISTRY.get(control.id)
    if fn is None:
        return CheckResult(MANUAL, "Nog geen geautomatiseerde check beschikbaar", expected="Zie CIS-benchmark")
    try:
        return fn(raw)
    except MissingDataset as e:
        if e.skipped:
            return CheckResult(MANUAL, f"Handmatig beoordelen: {e.reason}", expected="Zie instructie")
        return CheckResult(ERROR, f"Gegevens niet beschikbaar: dataset '{e.name}' ({e.reason})")
    except Exception as e:  # een fout in één check mag de run niet stoppen
        return CheckResult(ERROR, f"Fout in check: {type(e).__name__}: {e}",
                           evidence={"traceback": traceback.format_exc()})


def _risk(control: Control, status: str) -> str:
    if status == FAIL:
        return control.impact
    if status == ERROR:
        return "Onbekend"
    return "-"


def summarize(findings: list[dict], sections: dict[str, str]) -> dict:
    def stats(items):
        c = Counter(f["status"] for f in items)
        scored = c[PASS] + c[FAIL]
        return {
            "total": len(items),
            "pass": c[PASS], "fail": c[FAIL], "manual": c[MANUAL],
            "notApplicable": c[NOT_APPLICABLE], "error": c[ERROR],
            "compliancePct": round(100 * c[PASS] / scored, 1) if scored else None,
        }

    per_section = []
    for sid, name in sections.items():
        items = [f for f in findings if f["section"] == sid]
        if items:
            per_section.append({"section": sid, "name": name, **stats(items)})
    risk = Counter(f["risk"] for f in findings if f["status"] == FAIL)
    return {"overall": stats(findings), "sections": per_section,
            "failByRisk": {k: risk.get(k, 0) for k in ("Hoog", "Midden", "Laag")}}


def evaluate_run(run_dir: Path, catalog: Catalog | None = None, levels: list[str] | None = None) -> dict:
    """Bewijs alleen waar echt gegevens zijn opgehaald: dan altijd evidence/<id>.json mét evidence/<id>.png
    (terminalweergave). Controls zonder opgehaalde gegevens (puur handmatig, dataset niet opgehaald)
    krijgen geen bewijsbestanden."""
    run_dir = Path(run_dir)
    catalog = catalog or load_catalog()
    run_info = load_json(run_dir / "run.json", {})
    log = load_json(run_dir / "collection-log.json", {"datasets": []})
    levels = levels or run_info.get("levels") or ["L1", "L2"]
    raw = RawData(run_dir / "raw", log)

    findings = []
    for control in catalog.select(levels=levels, profile=run_info.get("licenseProfile")):
        raw.reset_access()
        result = _run_control(control, raw)
        datasets = []
        for name in raw.accessed:
            env = raw.envelope(name)
            datasets.append({"name": name, "file": f"raw/{name}.json", "sha256": sha256_file(raw.path(name)),
                             "source": env.get("source"), "collectedAt": env.get("collectedAt")})
        evidence_doc = {
            "control": {"id": control.id, "title": control.title, "level": control.level},
            "tenant": {k: run_info.get(k) for k in ("customer", "tenantId", "tenantDomain")},
            "evaluatedAt": now_iso(),
            "status": result.status,
            "summary": result.summary,
            "expected": result.expected,
            "actual": result.actual,
            "evidence": result.evidence,
            "sourceDatasets": datasets,
        }
        ev_path = run_dir / "evidence" / f"{control.id}.json"
        png = run_dir / "evidence" / f"{control.id}.png"
        for stale in (ev_path, png):
            if stale.exists():
                stale.unlink()  # nooit verouderd bewijs laten staan
        ev_rel = ev_hash = img_rel = img_hash = None
        if datasets:  # er is daadwerkelijk een respons opgehaald en gebruikt
            ev_rel = f"evidence/{control.id}.json"
            ev_hash = write_json(ev_path, evidence_doc)
            render_evidence_png(evidence_doc, ev_rel, ev_hash, png)
            img_rel, img_hash = f"evidence/{control.id}.png", sha256_file(png)
        findings.append({
            "id": control.id,
            "title": control.title,
            "title_nl": control.title_nl,
            "section": control.section,
            "sectionName": catalog.sections[control.section],
            "level": control.level,
            "profile": control.profile,
            "impact": control.impact,
            "status": result.status,
            "status_nl": STATUS_NL[result.status],
            "summary": result.summary,
            "expected": result.expected,
            "actual": result.actual,
            "risk": _risk(control, result.status),
            "rationale": control.rationale_nl,
            "advice": control.remediation_nl if result.status in (FAIL, ERROR, MANUAL) else "",
            "manualInstructions": control.manual_nl,
            "evidenceFile": ev_rel,
            "evidenceSha256": ev_hash,
            "evidenceImage": img_rel,
            "evidenceImageSha256": img_hash,
            "datasets": datasets,
        })

    doc = {
        "tool": {"name": "cisaudit", "version": __version__},
        "benchmark": catalog.benchmark,
        "run": run_info,
        "levels": levels,
        "evaluatedAt": now_iso(),
        "collectionErrors": [d for d in log.get("datasets", []) if not d.get("success", False)],
        "summary": summarize(findings, catalog.sections),
        "findings": findings,
    }
    write_json(run_dir / "results" / "findings.json", doc)
    build_manifest(run_dir)
    return doc
