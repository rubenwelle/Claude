"""Run uploaden die buiten de webapp is opgehaald (interactieve modus: inloggen met een account van de klant).

Uit de zip worden alleen run.json, collection-log.json en raw/<dataset>.json overgenomen. Checks, bewijs,
screenshots en manifest worden hier opnieuw gemaakt, zodat het bewijs dezelfde herkomst heeft als bij een
audit die de webapp zelf draait.
"""
from __future__ import annotations

import io
import json
import re
import shutil
import zipfile
from pathlib import Path

from cisaudit.engine import evaluate_run
from cisaudit.evidence import build_manifest

MAX_ZIP = 100 * 1024 * 1024
MAX_UNPACKED = 500 * 1024 * 1024
RAW_NAME = re.compile(r"^[A-Za-z0-9][\w.\-]*\.json$")


class UploadError(ValueError):
    pass


def _target(name: str) -> str | None:
    """Pad binnen de run voor een zip-item, of None om het over te slaan. Eén bovenliggende map is toegestaan."""
    parts = [p for p in name.replace("\\", "/").split("/") if p]
    if not parts or ".." in parts:
        return None
    if len(parts) > 1 and parts[-2] == "raw" and len(parts) <= 3 and RAW_NAME.match(parts[-1]):
        return f"raw/{parts[-1]}"
    if len(parts) <= 2 and parts[-1] in ("run.json", "collection-log.json"):
        return parts[-1]
    return None


def import_run_zip(data: bytes, customer, out_root: Path, uploaded_by: str) -> tuple[Path, dict]:
    if not data:
        raise UploadError("Leeg bestand")
    if len(data) > MAX_ZIP:
        raise UploadError("Bestand is te groot (maximaal 100 MB)")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise UploadError("Dit is geen zip-bestand. Upload de .zip die Start-CisAudit.ps1 naast de runmap zet.") from None
    files: dict[str, bytes] = {}
    total = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        target = _target(info.filename)
        if not target:
            continue
        total += info.file_size
        if total > MAX_UNPACKED:
            raise UploadError("Uitgepakte inhoud is te groot")
        files[target] = zf.read(info)
    if "run.json" not in files:
        raise UploadError("run.json ontbreekt in de zip")
    if not any(k.startswith("raw/") for k in files):
        raise UploadError("Geen ruwe gegevens (raw/*.json) in de zip")
    try:
        run = json.loads(files["run.json"].decode("utf-8-sig"))
        for k, v in files.items():
            if k != "run.json":
                json.loads(v.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as ex:
        raise UploadError(f"Ongeldige JSON in de zip: {ex}") from None
    tenant = str(run.get("tenantId") or "").lower()
    if tenant != customer.tenant_id.lower():
        raise UploadError(f"Deze run is van tenant {tenant or 'onbekend'}, niet van {customer.name} ({customer.tenant_id}).")

    started = re.sub(r"[^0-9]", "", str(run.get("startedAt", "")))[:14] or "upload"
    run_dir = out_root / f"{customer.slug}_{started}"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    (run_dir / "raw").mkdir(parents=True)
    run["uploadedBy"] = uploaded_by
    run.setdefault("authMode", "interactive" if not run.get("appId") else "app")
    files["run.json"] = (json.dumps(run, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    for k, v in files.items():
        (run_dir / k).write_bytes(v)
    try:
        doc = evaluate_run(run_dir, levels=customer.levels)
        build_manifest(run_dir)
    except Exception as ex:  # noqa: BLE001 - nette melding in plaats van een 500
        shutil.rmtree(out_root, ignore_errors=True)
        raise UploadError(f"Checks uitvoeren op deze run mislukt: {ex}") from None
    return run_dir, doc["summary"]
