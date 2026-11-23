"""Worker: voert audits en pre-flight checks uit met de bestaande PowerShell-scripts en de cisaudit-code.

Start met `python -m webapp worker`. De worker pakt taken met status 'queued' uit de database op,
één tegelijk, en schrijft de uitvoer naar CIS_DATA_DIR/runs/<klant>/.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import traceback
from pathlib import Path

from sqlalchemy import select

from cisaudit.engine import evaluate_run
from cisaudit.evidence import build_manifest

from .config import ROOT, settings
from .db import Audit, Customer, Job, SessionLocal, utcnow

COLLECTOR = ROOT / "collector" / "Invoke-CisCollection.ps1"
PREFLIGHT = ROOT / "setup" / "Test-CisAuditAccess.ps1"


def tenant_config(c: Customer) -> dict:
    s = settings()
    return {"customer": c.name, "tenantId": c.tenant_id, "tenantDomain": c.tenant_domain, "appId": s.app_id,
            "certificateThumbprint": None, "certificatePath": s.cert_path, "spoAdminUrl": c.spo_admin_url,
            "fabric": c.fabric, "levels": c.levels, "licenseProfile": c.license_profile}


def run_process(args: list[str], on_output) -> int:
    """Draait een proces, geeft iedere uitvoerregel door en levert de exitcode op. Het wachtwoord van het
    certificaat gaat via de omgeving mee, niet via de opdrachtregel."""
    env = dict(os.environ, CIS_CERT_PASSWORD=settings().cert_password)
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, cwd=ROOT)
    for line in p.stdout:
        on_output(line.rstrip("\n"))
    return p.wait()


def _pwsh(script: Path, *args: str) -> list[str]:
    return [settings().pwsh, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(script), *args]


class _Log:
    """Schrijft de uitvoer van een taak regelmatig weg zodat de voortgang in de webapp te volgen is."""

    def __init__(self, db, job: Job):
        self.db, self.job, self.lines, self.last = db, job, [], 0.0

    def __call__(self, line: str):
        self.lines.append(line)
        if time.time() - self.last > 2:
            self.flush()

    def flush(self):
        self.job.log = "\n".join(self.lines[-2000:])
        self.db.commit()
        self.last = time.time()


def _with_config(c: Customer):
    cert = settings().cert_path
    if not cert or not Path(cert).is_file():
        raise RuntimeError(f"Certificaat van de audit-app niet gevonden ({cert or 'CIS_CERT_PATH niet ingesteld'})")
    tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, dir=settings().data_dir)
    json.dump(tenant_config(c), tmp)
    tmp.close()
    os.chmod(tmp.name, 0o600)
    return Path(tmp.name)


def do_audit(db, job: Job, log: _Log) -> None:
    c, audit = job.customer, db.get(Audit, job.audit_id)
    audit.status = "running"
    db.commit()
    out_root = settings().runs_dir / c.slug / f"audit-{audit.id}"
    out_root.mkdir(parents=True, exist_ok=True)
    cfg = _with_config(c)
    try:
        code = run_process(_pwsh(COLLECTOR, "-ConfigPath", str(cfg), "-OutputRoot", str(out_root)), log)
    finally:
        cfg.unlink(missing_ok=True)
    runs = [d for d in out_root.iterdir() if d.is_dir() and (d / "run.json").exists()]
    if not runs:
        raise RuntimeError(f"Collector gaf geen run terug (exitcode {code})")
    run_dir = max(runs, key=lambda d: d.stat().st_mtime)
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    run["operator"] = job.created_by or run.get("operator")
    (run_dir / "run.json").write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
    log("Checks uitvoeren en bewijs vastleggen")
    doc = evaluate_run(run_dir, levels=c.levels)
    build_manifest(run_dir)
    audit.run_dir = str(run_dir)
    audit.summary = doc["summary"]
    audit.status = "ready"
    audit.finished_at = utcnow()
    o = doc["summary"]["overall"]
    log(f"Klaar: {o['total']} controls, {o['pass']} voldoet, {o['fail']} voldoet niet, {o['error']} fout, "
        f"{o['manual']} handmatig")


def do_preflight(db, job: Job, log: _Log) -> None:
    c = job.customer
    cfg = _with_config(c)
    out = cfg.with_suffix(".preflight.json")
    try:
        code = run_process(_pwsh(PREFLIGHT, "-ConfigPath", str(cfg), "-OutFile", str(out)), log)
        if not out.exists():
            raise RuntimeError(f"Pre-flight gaf geen resultaat (exitcode {code})")
        res = json.loads(out.read_text(encoding="utf-8-sig"))
    finally:
        cfg.unlink(missing_ok=True)
        out.unlink(missing_ok=True)
    rows = res.get("results") or []
    c.preflight = {"ok": code == 0, "results": rows if isinstance(rows, list) else [rows]}
    c.preflight_at = utcnow()


HANDLERS = {"audit": do_audit, "preflight": do_preflight}


def run_job(job_id: int) -> None:
    db = SessionLocal()
    try:
        job = db.get(Job, job_id)
        job.status, job.started_at = "running", utcnow()
        db.commit()
        log = _Log(db, job)
        try:
            HANDLERS[job.kind](db, job, log)
            job.status = "done"
        except Exception as ex:  # noqa: BLE001 - de fout hoort in de taak, niet in een gecrashte worker
            log(f"FOUT: {ex}")
            log(traceback.format_exc(limit=3))
            job.status = "failed"
            if job.audit_id:
                a = db.get(Audit, job.audit_id)
                a.status, a.error, a.finished_at = "failed", str(ex), utcnow()
        job.finished_at = utcnow()
        log.flush()
    finally:
        db.close()


def claim_next() -> int | None:
    db = SessionLocal()
    try:
        q = select(Job).where(Job.status == "queued").order_by(Job.created_at)
        if db.bind.dialect.name == "postgresql":
            q = q.with_for_update(skip_locked=True)
        job = db.scalars(q.limit(1)).first()
        if not job:
            return None
        job.status = "claimed"
        db.commit()
        return job.id
    finally:
        db.close()


def recover_stale() -> None:
    """Taken die bij een herstart van de worker nog 'running' waren, worden als mislukt gemarkeerd."""
    db = SessionLocal()
    for job in db.scalars(select(Job).where(Job.status.in_(["running", "claimed"]))):
        job.status, job.finished_at = "failed", utcnow()
        job.log += "\nFOUT: worker is herstart tijdens deze taak"
        if job.audit_id:
            a = db.get(Audit, job.audit_id)
            a.status, a.error = "failed", "Worker herstart tijdens de audit"
    db.commit()
    db.close()


def worker_loop(poll_seconds: float = 3.0) -> None:
    if not shutil.which(settings().pwsh):
        print(f"Waarschuwing: '{settings().pwsh}' niet gevonden; audits zullen mislukken")
    recover_stale()
    print("Worker gestart")
    while True:
        job_id = claim_next()
        if job_id is None:
            time.sleep(poll_seconds)
            continue
        print(f"Taak {job_id} gestart")
        run_job(job_id)
        print(f"Taak {job_id} klaar")
