"""Demodata: een fictieve klant met twee voorbeeldaudits (Contoso), zodat de webapp zonder tenant te
bekijken is. Start met `python -m webapp demo`."""
from __future__ import annotations

import json
import secrets
import shutil
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from cisaudit.engine import evaluate_run
from cisaudit.evidence import build_manifest

from .config import ROOT, settings
from .db import Audit, Customer, SessionLocal, User, log_action, utcnow
from .security import hash_password

SAMPLE = ROOT / "tests" / "fixtures" / "sample-run"
TENANT = "00000000-0000-0000-0000-000000000000"


def _copy_run(dest: Path, tweak=None) -> dict:
    shutil.copytree(SAMPLE, dest)
    if tweak:
        tweak(dest)
    doc = evaluate_run(dest)
    build_manifest(dest)
    return doc


def _older(run: Path) -> None:
    """Vorige audit: een paar instellingen stonden toen nog slechter, zodat de vergelijking iets laat zien."""
    p = run / "raw" / "exo.transportConfig.json"
    d = json.loads(p.read_text())
    d["data"]["SmtpClientAuthenticationDisabled"] = False
    p.write_text(json.dumps(d, indent=2))
    p = run / "raw" / "spo.tenant.json"
    d = json.loads(p.read_text())
    d["data"]["DisallowInfectedFileDownload"] = False
    p.write_text(json.dumps(d, indent=2))


def load_demo() -> list[str]:
    if not SAMPLE.exists():
        raise SystemExit(f"Voorbeelddata niet gevonden: {SAMPLE}")
    out = []
    db = SessionLocal()
    try:
        if not db.scalars(select(User)).first():
            pw = secrets.token_urlsafe(12)
            db.add(User(username="demo", display_name="Demo-auditor", password_hash=hash_password(pw), is_admin=True))
            out.append(f"Gebruiker aangemaakt: demo / {pw}")
        if db.scalars(select(Customer).where(Customer.tenant_id == TENANT)).first():
            out.append("Democlient bestaat al; niets toegevoegd")
            db.commit()
            return out
        c = Customer(name="Contoso BV (demo)", slug="contoso-demo", tenant_domain="contoso.onmicrosoft.com", tenant_id=TENANT,
                     spo_admin_url="https://contoso-admin.sharepoint.com", consent_at=utcnow(), created_by="demo",
                     notes="Fictieve klant met voorbeelddata. Audits starten werkt hier niet.",
                     preflight={"ok": False, "results": [
                         {"Onderdeel": "Microsoft Graph", "Controle": "Directory.Read.All", "Status": "OK", "Toelichting": "toegekend", "Controls": ""},
                         {"Onderdeel": "Microsoft Teams", "Controle": "verbinden en lezen", "Status": "ONTBREEKT",
                          "Toelichting": "Rol Global Reader niet toegekend", "Controls": "8.x"},
                         {"Onderdeel": "Fabric / Power BI", "Controle": "niet ingeschakeld", "Status": "OVERGESLAGEN",
                          "Toelichting": "fabric = false", "Controls": "9.1.x"}]},
                     preflight_at=utcnow())
        db.add(c)
        db.flush()
        base = settings().runs_dir / c.slug
        if base.exists():
            shutil.rmtree(base)
        now = utcnow()
        for i, (name, tweak, when) in enumerate([("demo-vorige", _older, now - timedelta(days=90)), ("demo-huidige", None, now)]):
            doc = _copy_run(base / name, tweak)
            db.add(Audit(customer_id=c.id, status="ready", run_dir=str(base / name), summary=doc["summary"],
                         created_by="demo", created_at=when, finished_at=when))
        log_action(db, "demo", "demo.loaded", "voorbeeldklant en twee audits", c.id)
        db.commit()
        out.append("Democlient 'Contoso BV (demo)' met twee audits toegevoegd")
        return out
    finally:
        db.close()
