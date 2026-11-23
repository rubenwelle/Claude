"""Bewijsvastlegging: per control een bewijsbestand, SHA-256 hashes en een manifest.

Het manifest bevat de hash van ieder ruw bestand, ieder bewijsbestand en de
bevindingen. De hash van het manifest zelf staat in manifest.sha256, zodat
achteraf aantoonbaar is dat niets is gewijzigd (`cisaudit verify`).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, obj) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=False, default=str) + "\n", encoding="utf-8")
    return sha256_file(path)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


TRACKED_DIRS = ["raw", "evidence", "results", "review"]


def build_manifest(run_dir: Path) -> dict:
    run_dir = Path(run_dir)
    files = []
    for top in ["run.json", "collection-log.json"]:
        if (run_dir / top).exists():
            files.append(top)
    for d in TRACKED_DIRS:
        base = run_dir / d
        if base.exists():
            files += sorted(str(p.relative_to(run_dir)).replace("\\", "/") for p in base.rglob("*") if p.is_file())
    manifest = {
        "generatedAt": now_iso(),
        "algorithm": "SHA-256",
        "files": [{"path": f, "sha256": sha256_file(run_dir / f), "bytes": (run_dir / f).stat().st_size} for f in files],
    }
    digest = write_json(run_dir / "manifest.json", manifest)
    (run_dir / "manifest.sha256").write_text(f"{digest}  manifest.json\n", encoding="utf-8")
    return manifest


def verify_manifest(run_dir: Path) -> list[str]:
    """Geeft een lijst met afwijkingen terug; leeg = integer."""
    run_dir = Path(run_dir)
    problems = []
    mpath = run_dir / "manifest.json"
    if not mpath.exists():
        return ["manifest.json ontbreekt"]
    expected = (run_dir / "manifest.sha256").read_text(encoding="utf-8").split()[0]
    if sha256_file(mpath) != expected:
        problems.append("manifest.json is gewijzigd (hash komt niet overeen met manifest.sha256)")
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    listed = set()
    for entry in manifest["files"]:
        p = run_dir / entry["path"]
        listed.add(entry["path"])
        if not p.exists():
            problems.append(f"ontbreekt: {entry['path']}")
        elif sha256_file(p) != entry["sha256"]:
            problems.append(f"gewijzigd: {entry['path']}")
    for d in TRACKED_DIRS:
        base = run_dir / d
        if base.exists():
            for p in base.rglob("*"):
                rel = str(p.relative_to(run_dir)).replace("\\", "/")
                if p.is_file() and rel not in listed:
                    problems.append(f"niet in manifest: {rel}")
    return problems
