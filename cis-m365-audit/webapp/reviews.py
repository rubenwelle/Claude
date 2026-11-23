"""Beoordelingen uit de webapp vastleggen in de runmap (review/review.json), in hetzelfde formaat als
`cisaudit review-import`, zodat rapport, manifest en verify ongewijzigd werken."""
from __future__ import annotations

from pathlib import Path

from cisaudit.evidence import build_manifest, now_iso, sha256_file, write_json
from cisaudit.review import REVIEW_JSON, load_findings

from .db import Audit


def _key(cid: str):
    return tuple(int(p) for p in cid.split("."))


def sync_review_file(audit: Audit) -> dict:
    run_dir = Path(audit.run_dir)
    ids = {f["id"] for f in load_findings(run_dir)["findings"]}
    items = {r.control_id: {"verdict": r.verdict, "risk": r.risk, "comment": r.comment or None, "reviewer": r.reviewer,
                            "date": r.reviewed_at.date().isoformat()}
             for r in audit.reviews if r.control_id in ids}
    review = {
        "importedAt": now_iso(),
        "sourceFile": "webapp",
        "sourceSha256": None,
        "findingsSha256": sha256_file(run_dir / "results" / "findings.json"),
        "items": items,
        "unreviewed": sorted(ids - set(items), key=_key),
    }
    write_json(run_dir / REVIEW_JSON, review)
    build_manifest(run_dir)
    return review
