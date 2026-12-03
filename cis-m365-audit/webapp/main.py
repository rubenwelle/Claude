"""FastAPI-app: klanten, toestemming, audits, bevindingen per klant, beoordelen en rapport."""
from __future__ import annotations

import json
import re
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from starlette.exceptions import HTTPException
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select

from cisaudit.catalog import load_catalog
from cisaudit.evidence import verify_manifest
from cisaudit.model import IMPACTS, VERDICTS
from cisaudit.report import ReportNotFinal, build_report
from cisaudit.textreport import build_text_report
from cisaudit.review import SUGGEST, merged_findings

from . import entra
from .config import settings
from .db import Audit, AuditLog, Customer, Job, Review, SessionLocal, User, log_action, utcnow
from .reviews import sync_review_file
from .upload import UploadError, import_run_zip
from .security import (COOKIE, clear_failures, create_session, delete_session, get_session, hash_password,
                       record_failure, too_many_failures, verify_password)

HERE = Path(__file__).parent
TZ = ZoneInfo("Europe/Amsterdam")
STATUS_NL = {"PASS": "Voldoet", "FAIL": "Voldoet niet", "MANUAL": "Handmatig", "ERROR": "Fout",
             "NOT_APPLICABLE": "N.v.t."}
STATUS_ORDER = ["FAIL", "ERROR", "MANUAL", "PASS", "NOT_APPLICABLE"]
GLOBAL_READER = "f2ef992c-3afb-46b9-b7cf-a126ee74c451"

app = FastAPI(title="CIS M365 audit", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


def _local(dt: datetime | None, fmt: str = "%d-%m-%Y %H:%M") -> str:
    if not dt:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TZ).strftime(fmt)


templates.env.filters["local"] = _local
templates.env.filters["tojson_pretty"] = lambda v: json.dumps(v, indent=2, ensure_ascii=False, default=str)
templates.env.globals.update(STATUS_NL=STATUS_NL, VERDICTS=VERDICTS, IMPACTS=IMPACTS)


# ------------------------------------------------------------------ database en aanmelding
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class LoginRequired(Exception):
    pass


@app.exception_handler(HTTPException)
async def _http_error(request: Request, exc: HTTPException):
    """Fouten als nette pagina in plaats van JSON."""
    titles = {400: "Dat lukt niet", 403: "Geen toegang", 404: "Niet gevonden", 409: "Dat kan nu niet"}
    resp = templates.TemplateResponse(request, "error.html", {
        "user": None, "csrf": "", "title": titles.get(exc.status_code, "Er ging iets mis"),
        "message": exc.detail if exc.status_code != 404 or exc.detail != "Not Found" else "Deze pagina bestaat niet.",
        "back": request.headers.get("referer", "/")}, status_code=exc.status_code)
    return resp


@app.exception_handler(LoginRequired)
async def _login_redirect(request: Request, exc: LoginRequired):
    return RedirectResponse(f"/login?next={request.url.path}", status_code=303)


def current(request: Request, db=Depends(get_db)):
    sess = get_session(db, request.cookies.get(COOKIE))
    if not sess:
        raise LoginRequired()
    request.state.user = sess.user
    request.state.csrf = sess.csrf
    return sess


def admin(sess=Depends(current)):
    if not sess.user.is_admin:
        raise HTTPException(403, "Alleen voor beheerders")
    return sess


def check_csrf(sess, token: str) -> None:
    if not token or token != sess.csrf:
        raise HTTPException(400, "Ongeldig formulier (CSRF); herlaad de pagina")


def who(sess) -> str:
    return sess.user.display_name or sess.user.username


def render(request: Request, name: str, **ctx):
    ctx.setdefault("user", getattr(request.state, "user", None))
    ctx.setdefault("csrf", getattr(request.state, "csrf", ""))
    ctx.setdefault("sso", entra.sso_enabled())
    ctx.setdefault("local_login", "local" in settings().auth_modes)
    return templates.TemplateResponse(request, name, ctx)


def _set_cookie(resp, token: str):
    resp.set_cookie(COOKIE, token, httponly=True, samesite="lax", secure=settings().secure_cookies,
                    max_age=settings().session_hours * 3600)
    return resp


def _safe_next(nxt: str | None) -> str:
    return nxt if nxt and nxt.startswith("/") and not nxt.startswith("//") else "/"


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:")
    return resp


@app.get("/healthz", response_class=PlainTextResponse)
def healthz():
    return "ok"


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/", error: str = ""):
    return render(request, "login.html", next=_safe_next(next), error=error)


@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...), next: str = Form("/"), db=Depends(get_db)):
    if "local" not in settings().auth_modes:
        raise HTTPException(404)
    username = username.strip().lower()
    if too_many_failures(username):
        return render(request, "login.html", next=next, error="Te veel mislukte pogingen; probeer het over 15 minuten opnieuw")
    user = db.scalars(select(User).where(func.lower(User.username) == username)).first()
    if not user or not user.active or not verify_password(password, user.password_hash):
        record_failure(username)
        log_action(db, username, "login.failed")
        db.commit()
        return render(request, "login.html", next=next, error="Onjuiste gebruikersnaam of wachtwoord")
    clear_failures(username)
    log_action(db, user.username, "login", "wachtwoord")
    return _set_cookie(RedirectResponse(_safe_next(next), status_code=303), create_session(db, user))


@app.get("/login/entra")
def login_entra():
    if not entra.sso_enabled():
        raise HTTPException(404)
    url, state = entra.sso_start()
    resp = RedirectResponse(url, status_code=303)
    resp.set_cookie("cis_sso", state, httponly=True, samesite="lax", secure=settings().secure_cookies, max_age=600)
    return resp


@app.get("/login/entra/callback")
def login_entra_callback(request: Request, db=Depends(get_db)):
    if not entra.sso_enabled():
        raise HTTPException(404)
    try:
        info = entra.sso_finish(dict(request.query_params), request.cookies.get("cis_sso"))
    except ValueError as ex:
        return render(request, "login.html", next="/", error=str(ex))
    user = db.scalars(select(User).where(func.lower(User.username) == info["username"])).first()
    group = settings().sso_allowed_group
    if not user and group and group in info["groups"]:
        user = User(username=info["username"], display_name=info["name"])
        db.add(user)
        db.flush()
        log_action(db, info["username"], "user.created", "via SSO-groep")
    if not user or not user.active:
        log_action(db, info["username"], "login.denied", "SSO, geen account")
        db.commit()
        return render(request, "login.html", next="/",
                      error=f"{info['username']} heeft geen toegang. Vraag een beheerder om een account.")
    user.display_name = user.display_name or info["name"]
    log_action(db, user.username, "login", "Entra ID")
    resp = _set_cookie(RedirectResponse("/", status_code=303), create_session(db, user))
    resp.delete_cookie("cis_sso")
    return resp


@app.post("/logout")
def logout(request: Request, csrf: str = Form(""), sess=Depends(current), db=Depends(get_db)):
    check_csrf(sess, csrf)
    delete_session(db, request.cookies.get(COOKIE))
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(COOKIE)
    return resp


# ------------------------------------------------------------------ klanten
def _slug(name: str, db) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "klant"
    slug, i = base, 2
    while db.scalars(select(Customer).where(Customer.slug == slug)).first():
        slug, i = f"{base}-{i}", i + 1
    return slug


def _latest(c: Customer) -> Audit | None:
    return next((a for a in c.audits if a.status == "ready"), None)


def _progress(audit: Audit) -> dict:
    total = (audit.summary or {}).get("overall", {}).get("total", 0)
    done = len(audit.reviews)
    return {"done": done, "total": total, "pct": round(100 * done / total) if total else 0}


@app.get("/", response_class=HTMLResponse)
def home(request: Request, sess=Depends(current), db=Depends(get_db)):
    customers = db.scalars(select(Customer).order_by(Customer.name)).all()
    rows = []
    for c in customers:
        last = _latest(c)
        rows.append({"c": c, "last": last, "progress": _progress(last) if last else None,
                     "running": any(a.status in ("queued", "running") for a in c.audits)})
    return render(request, "home.html", rows=rows)


@app.get("/customers/new", response_class=HTMLResponse)
def customer_new(request: Request, sess=Depends(current)):
    return render(request, "customer_form.html", c=None, error="")


def _customer_fields(c: Customer, name, tenant_domain, fabric, levels, license_profile, contact, notes, spo_admin_url):
    c.name = name.strip()
    c.tenant_domain = tenant_domain.strip().lower()
    c.fabric = bool(fabric)
    c.levels = [lvl for lvl in ("L1", "L2") if lvl in levels] or ["L1"]
    c.license_profile = license_profile if license_profile in ("E3", "E5") else "E5"
    c.contact = contact.strip()
    c.notes = notes.strip()
    prefix = c.tenant_domain.split(".")[0]
    c.spo_admin_url = spo_admin_url.strip() or f"https://{prefix}-admin.sharepoint.com"


@app.post("/customers")
def customer_create(request: Request, name: str = Form(...), tenant_domain: str = Form(...), tenant_id: str = Form(""),
                    fabric: str = Form(""), levels: list[str] = Form(["L1", "L2"]), license_profile: str = Form("E5"),
                    contact: str = Form(""), notes: str = Form(""), spo_admin_url: str = Form(""), csrf: str = Form(""),
                    sess=Depends(current), db=Depends(get_db)):
    check_csrf(sess, csrf)
    c = Customer(created_by=who(sess))
    _customer_fields(c, name, tenant_domain, fabric, levels, license_profile, contact, notes, spo_admin_url)
    err = ""
    if not c.tenant_domain.endswith(".onmicrosoft.com"):
        err = "Gebruik het .onmicrosoft.com-domein van de klant (bijv. contoso.onmicrosoft.com)"
    elif tenant_id.strip():
        if not entra.GUID.match(tenant_id.strip()):
            err = "Tenant-ID moet een GUID zijn"
        c.tenant_id = tenant_id.strip().lower()
    else:
        try:
            c.tenant_id = entra.resolve_tenant_id(c.tenant_domain)
        except Exception as ex:  # noqa: BLE001
            err = f"{ex}. Vul de tenant-ID handmatig in."
    if not err and db.scalars(select(Customer).where(Customer.tenant_id == c.tenant_id)).first():
        err = "Er bestaat al een klant met deze tenant"
    if err:
        return render(request, "customer_form.html", c=c, error=err, tenant_id=tenant_id)
    c.slug = _slug(c.name, db)
    db.add(c)
    db.flush()
    log_action(db, who(sess), "customer.created", f"{c.name} ({c.tenant_domain})", c.id)
    db.commit()
    return RedirectResponse(f"/customers/{c.id}", status_code=303)


def _customer(db, cid: int) -> Customer:
    c = db.get(Customer, cid)
    if not c:
        raise HTTPException(404, "Klant niet gevonden")
    return c


@app.get("/customers/{cid}", response_class=HTMLResponse)
def customer_view(request: Request, cid: int, sess=Depends(current), db=Depends(get_db)):
    c = _customer(db, cid)
    jobs = db.scalars(select(Job).where(Job.customer_id == c.id).order_by(Job.created_at.desc()).limit(10)).all()
    pf = c.preflight or {}
    missing = [r for r in pf.get("results", []) if r.get("Status") == "ONTBREEKT"]
    audits = [{"a": a, "progress": _progress(a) if a.status == "ready" else None} for a in c.audits]
    return render(request, "customer.html", c=c, jobs=jobs, audits=audits, missing=missing,
                  consent_url=entra.consent_url(c.id, c.tenant_id) if settings().app_id else "",
                  app_id=settings().app_id, global_reader=GLOBAL_READER, demo=c.slug.startswith("contoso-demo"),
                  running=any(j.status in ("queued", "claimed", "running") for j in jobs))


@app.get("/customers/{cid}/edit", response_class=HTMLResponse)
def customer_edit_page(request: Request, cid: int, sess=Depends(current), db=Depends(get_db)):
    return render(request, "customer_form.html", c=_customer(db, cid), error="")


@app.post("/customers/{cid}/edit")
def customer_edit(cid: int, name: str = Form(...), tenant_domain: str = Form(...), fabric: str = Form(""),
                  levels: list[str] = Form(["L1", "L2"]), license_profile: str = Form("E5"), contact: str = Form(""),
                  notes: str = Form(""), spo_admin_url: str = Form(""), csrf: str = Form(""),
                  sess=Depends(current), db=Depends(get_db)):
    check_csrf(sess, csrf)
    c = _customer(db, cid)
    _customer_fields(c, name, tenant_domain, fabric, levels, license_profile, contact, notes, spo_admin_url)
    log_action(db, who(sess), "customer.updated", c.name, c.id)
    db.commit()
    return RedirectResponse(f"/customers/{c.id}", status_code=303)


@app.post("/customers/{cid}/revoke")
def customer_revoke(cid: int, csrf: str = Form(""), sess=Depends(current), db=Depends(get_db)):
    check_csrf(sess, csrf)
    c = _customer(db, cid)
    c.access_revoked_at, c.consent_at, c.preflight = utcnow(), None, None
    log_action(db, who(sess), "customer.access_revoked", "klant verwijdert de enterprise app", c.id)
    db.commit()
    return RedirectResponse(f"/customers/{c.id}", status_code=303)


def _queue(db, sess, c: Customer, kind: str) -> Job:
    if c.slug.startswith("contoso-demo"):
        raise HTTPException(400, "Dit is een democlient met voorbeelddata; daarvoor kun je geen audit of pre-flight starten.")
    if not settings().app_id:
        raise HTTPException(400, "De app-registratie is nog niet ingesteld (CIS_APP_ID ontbreekt). Zie docs/webapp-installatie.md, stap 3.")
    busy = db.scalars(select(Job).where(Job.customer_id == c.id, Job.status.in_(["queued", "claimed", "running"]))).first()
    if busy:
        raise HTTPException(409, "Er loopt al een taak voor deze klant")
    job = Job(kind=kind, customer_id=c.id, created_by=who(sess))
    if kind == "audit":
        audit = Audit(customer_id=c.id, created_by=who(sess))
        db.add(audit)
        db.flush()
        job.audit_id = audit.id
    db.add(job)
    db.flush()
    log_action(db, who(sess), f"{kind}.queued", f"taak {job.id}", c.id)
    db.commit()
    return job


@app.post("/customers/{cid}/preflight")
def customer_preflight(cid: int, csrf: str = Form(""), sess=Depends(current), db=Depends(get_db)):
    check_csrf(sess, csrf)
    job = _queue(db, sess, _customer(db, cid), "preflight")
    return RedirectResponse(f"/jobs/{job.id}", status_code=303)


@app.post("/customers/{cid}/audits")
def customer_audit(cid: int, csrf: str = Form(""), sess=Depends(current), db=Depends(get_db)):
    check_csrf(sess, csrf)
    job = _queue(db, sess, _customer(db, cid), "audit")
    return RedirectResponse(f"/jobs/{job.id}", status_code=303)


@app.post("/customers/{cid}/audits/upload")
async def customer_audit_upload(cid: int, file: UploadFile = File(...), csrf: str = Form(""),
                                sess=Depends(current), db=Depends(get_db)):
    """Run die de auditor zelf heeft opgehaald met een account van de klant (Start-CisAudit.ps1 -Interactive)."""
    check_csrf(sess, csrf)
    c = _customer(db, cid)
    if c.slug.startswith("contoso-demo"):
        raise HTTPException(400, "Dit is een democlient met voorbeelddata; daarvoor kun je geen run uploaden.")
    data = await file.read()
    audit = Audit(customer_id=c.id, created_by=who(sess), status="running")
    db.add(audit)
    db.flush()
    try:
        run_dir, summary = import_run_zip(data, c, settings().runs_dir / c.slug / f"audit-{audit.id}", who(sess))
    except UploadError as ex:
        db.rollback()
        raise HTTPException(400, str(ex))
    audit.run_dir, audit.summary, audit.status, audit.finished_at = str(run_dir), summary, "ready", utcnow()
    log_action(db, who(sess), "audit.uploaded", f"{file.filename} ({len(data)} bytes)", c.id)
    db.commit()
    return RedirectResponse(f"/audits/{audit.id}", status_code=303)


@app.get("/jobs/{jid}", response_class=HTMLResponse)
def job_view(request: Request, jid: int, sess=Depends(current), db=Depends(get_db)):
    job = db.get(Job, jid)
    if not job:
        raise HTTPException(404)
    return render(request, "job.html", job=job, active=job.status in ("queued", "claimed", "running"))


# ------------------------------------------------------------------ toestemming (publiek: de beheerder van de klant komt hier terug)
@app.get("/consent/callback", response_class=HTMLResponse)
def consent_callback(request: Request, db=Depends(get_db)):
    try:
        cid, tenant = entra.check_consent_callback(dict(request.query_params))
        c = db.get(Customer, cid)
        if not c or c.tenant_id != tenant.lower():
            raise ValueError("Onbekende klant")
    except ValueError as ex:
        return render(request, "consent_done.html", ok=False, error=str(ex), customer=None)
    c.consent_at, c.access_revoked_at = utcnow(), None
    log_action(db, "klant", "consent.granted", c.tenant_id, c.id)
    db.commit()
    return render(request, "consent_done.html", ok=True, error="", customer=c, global_reader=GLOBAL_READER)


# ------------------------------------------------------------------ audits en bevindingen
def _audit(db, aid: int) -> Audit:
    a = db.get(Audit, aid)
    if not a:
        raise HTTPException(404, "Audit niet gevonden")
    return a


def _previous(db, a: Audit) -> Audit | None:
    return db.scalars(select(Audit).where(Audit.customer_id == a.customer_id, Audit.status == "ready",
                                          Audit.created_at < a.created_at).order_by(Audit.created_at.desc())).first()


def _prev_statuses(prev: Audit | None) -> dict:
    if not prev or not prev.run_dir or not Path(prev.run_dir).exists():
        return {}
    _, items, _ = merged_findings(Path(prev.run_dir))
    return {i["id"]: i for i in items}


@app.get("/audits/{aid}", response_class=HTMLResponse)
def audit_view(request: Request, aid: int, status: str = "", section: str = "", risk: str = "", open: str = "",
               q: str = "", sess=Depends(current), db=Depends(get_db)):
    a = _audit(db, aid)
    if a.status != "ready":
        job = db.scalars(select(Job).where(Job.audit_id == a.id)).first()
        return RedirectResponse(f"/jobs/{job.id}" if job else f"/customers/{a.customer_id}", status_code=303)
    doc, items, unreviewed = merged_findings(Path(a.run_dir))
    prev = _previous(db, a)
    prev_items = _prev_statuses(prev)
    changes = {"better": 0, "worse": 0}
    for i in items:
        p = prev_items.get(i["id"])
        i["prevStatus"] = p["status"] if p else None
        if p and p["status"] != i["status"]:
            if i["status"] == "PASS" and p["status"] == "FAIL":
                i["change"] = "better"
                changes["better"] += 1
            elif i["status"] == "FAIL" and p["status"] == "PASS":
                i["change"] = "worse"
                changes["worse"] += 1
        i["suggest"] = SUGGEST.get(i["status"], "")
    shown = [i for i in items
             if (not status or i["status"] == status) and (not section or i["section"] == section)
             and (not risk or i["finalRisk"] == risk) and (not open or not i["verdict"])
             and (not q or q.lower() in (i["id"] + " " + i.get("title_nl", "") + " " + i.get("title", "")).lower())]
    groups: OrderedDict[str, dict] = OrderedDict()
    for s in doc["summary"]["sections"]:
        groups[s["section"]] = {"name": s["name"], "summary": s, "items": []}
    for i in shown:
        groups[i["section"]]["items"].append(i)
    for g in groups.values():
        g["items"].sort(key=lambda i: (STATUS_ORDER.index(i["status"]), tuple(int(p) for p in i["id"].split("."))))
    reports = sorted((Path(a.run_dir) / "report").glob("*.*"), key=lambda p: p.stat().st_mtime, reverse=True) \
        if (Path(a.run_dir) / "report").exists() else []
    return render(request, "audit.html", a=a, c=a.customer, doc=doc, groups=groups, total=len(items), shown=len(shown),
                  unreviewed=len(unreviewed), prev=prev, changes=changes,
                  filters={"status": status, "section": section, "risk": risk, "open": open, "q": q},
                  reports=[p.name for p in reports[:6]], errors=doc.get("collectionErrors") or [])


@app.post("/audits/{aid}/review/{control_id}")
def review_save(request: Request, aid: int, control_id: str, verdict: str = Form(""), risk: str = Form(""),
                comment: str = Form(""), back: str = Form(""), csrf: str = Form(""),
                sess=Depends(current), db=Depends(get_db)):
    check_csrf(sess, csrf)
    a = _audit(db, aid)
    if a.final_report_at:
        raise HTTPException(409, "Er is al een definitief rapport; beoordeling is vergrendeld")
    r = next((x for x in a.reviews if x.control_id == control_id), None)
    if not verdict:
        if r:
            db.delete(r)
            a.reviews.remove(r)
            log_action(db, who(sess), "review.cleared", f"audit {a.id} {control_id}", a.customer_id)
    else:
        if verdict not in VERDICTS or (risk and risk not in IMPACTS + ["-"]):
            raise HTTPException(400, "Ongeldig oordeel of risico")
        if not r:
            r = Review(audit_id=a.id, control_id=control_id)
            a.reviews.append(r)
        r.verdict, r.risk, r.comment, r.reviewer, r.reviewed_at = verdict, risk or None, comment.strip(), who(sess), utcnow()
        log_action(db, who(sess), "review.saved", f"audit {a.id} {control_id}: {verdict}", a.customer_id)
    db.commit()
    sync_review_file(a)
    return RedirectResponse(_safe_next(back) + f"#c-{control_id}" if back else f"/audits/{a.id}#c-{control_id}", status_code=303)


@app.post("/audits/{aid}/accept-suggestions")
def review_accept(aid: int, csrf: str = Form(""), sess=Depends(current), db=Depends(get_db)):
    """Neemt voor alle nog niet beoordeelde controls met status Voldoet of N.v.t. het voorstel over, op naam van de auditor."""
    check_csrf(sess, csrf)
    a = _audit(db, aid)
    if a.final_report_at:
        raise HTTPException(409, "Beoordeling is vergrendeld")
    _, items, _ = merged_findings(Path(a.run_dir))
    done = {r.control_id for r in a.reviews}
    n = 0
    for i in items:
        if i["id"] not in done and i["status"] in ("PASS", "NOT_APPLICABLE"):
            a.reviews.append(Review(audit_id=a.id, control_id=i["id"], verdict=SUGGEST[i["status"]], risk="-",
                                    comment="Automatisch resultaat overgenomen", reviewer=who(sess)))
            n += 1
    log_action(db, who(sess), "review.accepted_suggestions", f"audit {a.id}: {n} controls", a.customer_id)
    db.commit()
    sync_review_file(a)
    return RedirectResponse(f"/audits/{a.id}", status_code=303)


@app.post("/audits/{aid}/report")
async def report_make(request: Request, aid: int, final: str = Form(""), kind: str = Form("txt"),
                      documentcode: str = Form(""), tekst: UploadFile | None = File(None), csrf: str = Form(""),
                      sess=Depends(current), db=Depends(get_db)):
    """kind=txt: conceptrapport als tekst. kind=word (of final): rapport in het eigen Word-sjabloon, optioneel met
    een bijgewerkt conceptrapport (.txt) als bron voor de bevindingen."""
    check_csrf(sess, csrf)
    a = _audit(db, aid)
    sync_review_file(a)
    if not final and kind != "word":
        out = build_text_report(Path(a.run_dir))
        log_action(db, who(sess), "report.draft", out.name, a.customer_id)
        db.commit()
        return RedirectResponse(f"/audits/{a.id}/files/report/{out.name}", status_code=303)
    text = None
    if tekst is not None and tekst.filename:
        raw = await tekst.read()
        if len(raw) > 1_000_000:
            raise HTTPException(400, "Tekstbestand is te groot")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
        if "Risico:" not in text:
            raise HTTPException(400, "Dit is geen conceptrapport (.txt) van de tool: 'Risico:' ontbreekt")
    try:
        res = build_report(Path(a.run_dir), final=bool(final), author=who(sess),
                           doc_code=documentcode.strip() or None, text=text)
    except ReportNotFinal as ex:
        raise HTTPException(409, f"Geen definitief rapport: {ex}")
    if final:
        a.final_report_at = utcnow()
    log_action(db, who(sess), "report.final" if final else "report.draft", Path(res["word"]).name, a.customer_id)
    db.commit()
    return RedirectResponse(f"/audits/{a.id}/files/report/{Path(res['word']).name}", status_code=303)


@app.get("/audits/{aid}/files/{path:path}")
def audit_file(aid: int, path: str, sess=Depends(current), db=Depends(get_db)):
    a = _audit(db, aid)
    root = Path(a.run_dir).resolve()
    target = (root / path).resolve()
    if root not in target.parents or not target.is_file():
        raise HTTPException(404)
    inline = target.suffix.lower() in (".png", ".json")  # bewijs in de browser tonen i.p.v. downloaden
    return FileResponse(target, filename=target.name, content_disposition_type="inline" if inline else "attachment")


@app.get("/audits/{aid}/verify", response_class=HTMLResponse)
def audit_verify(request: Request, aid: int, sess=Depends(current), db=Depends(get_db)):
    a = _audit(db, aid)
    problems = verify_manifest(Path(a.run_dir))
    return render(request, "verify.html", a=a, c=a.customer, problems=problems)


# ------------------------------------------------------------------ gebruikers en logboek
@app.get("/users", response_class=HTMLResponse)
def users_page(request: Request, error: str = "", sess=Depends(admin), db=Depends(get_db)):
    return render(request, "users.html", users=db.scalars(select(User).order_by(User.username)).all(), error=error)


@app.post("/users")
def users_create(username: str = Form(...), display_name: str = Form(""), password: str = Form(""),
                 is_admin: str = Form(""), csrf: str = Form(""), sess=Depends(admin), db=Depends(get_db)):
    check_csrf(sess, csrf)
    username = username.strip().lower()
    if db.scalars(select(User).where(func.lower(User.username) == username)).first():
        return RedirectResponse("/users?error=Gebruiker+bestaat+al", status_code=303)
    try:
        pw = hash_password(password) if password else None
    except ValueError as ex:
        return RedirectResponse(f"/users?error={ex}", status_code=303)
    db.add(User(username=username, display_name=display_name.strip(), password_hash=pw, is_admin=bool(is_admin)))
    log_action(db, who(sess), "user.created", username)
    db.commit()
    return RedirectResponse("/users", status_code=303)


@app.post("/users/{uid}/toggle")
def users_toggle(uid: int, csrf: str = Form(""), sess=Depends(admin), db=Depends(get_db)):
    check_csrf(sess, csrf)
    u = db.get(User, uid)
    if not u or u.id == sess.user.id:
        raise HTTPException(400, "Je kunt jezelf niet uitschakelen")
    u.active = not u.active
    log_action(db, who(sess), "user.enabled" if u.active else "user.disabled", u.username)
    db.commit()
    return RedirectResponse("/users", status_code=303)


@app.get("/account", response_class=HTMLResponse)
def account_page(request: Request, msg: str = "", sess=Depends(current)):
    return render(request, "account.html", msg=msg)


@app.post("/account/password")
def account_password(current_password: str = Form(""), new_password: str = Form(...), csrf: str = Form(""),
                     sess=Depends(current), db=Depends(get_db)):
    check_csrf(sess, csrf)
    u = db.get(User, sess.user.id)
    if u.password_hash and not verify_password(current_password, u.password_hash):
        return RedirectResponse("/account?msg=Huidig+wachtwoord+onjuist", status_code=303)
    try:
        u.password_hash = hash_password(new_password)
    except ValueError as ex:
        return RedirectResponse(f"/account?msg={ex}", status_code=303)
    log_action(db, u.username, "user.password_changed")
    db.commit()
    return RedirectResponse("/account?msg=Wachtwoord+gewijzigd", status_code=303)


@app.get("/log", response_class=HTMLResponse)
def log_page(request: Request, sess=Depends(admin), db=Depends(get_db)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.at.desc()).limit(500)).all()
    names = {c.id: c.name for c in db.scalars(select(Customer))}
    return render(request, "log.html", rows=rows, names=names)


@app.get("/catalog", response_class=HTMLResponse)
def catalog_page(request: Request, sess=Depends(current)):
    return render(request, "catalog.html", cat=load_catalog())
