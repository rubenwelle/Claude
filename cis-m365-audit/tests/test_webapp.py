"""Tests van de webapp met SQLite en een gesimuleerde collector (kopie van de voorbeeldrun)."""
import json
import re
import shutil
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "sample-run"
TENANT = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CIS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CIS_DATABASE_URL", f"sqlite:///{tmp_path / 'data' / 'test.db'}")
    monkeypatch.setenv("CIS_APP_ID", "11111111-1111-1111-1111-111111111111")
    monkeypatch.setenv("CIS_CERT_PATH", str(tmp_path / "cert.pfx"))
    (tmp_path / "cert.pfx").write_bytes(b"test")
    monkeypatch.setenv("CIS_BASE_URL", "https://audit.example.nl")
    monkeypatch.setenv("CIS_AUTH_MODES", "local,entra")
    monkeypatch.setenv("CIS_SSO_TENANT_ID", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    monkeypatch.setenv("CIS_SSO_CLIENT_ID", "sso-client")
    monkeypatch.setenv("CIS_SSO_CLIENT_SECRET", "geheim")
    from webapp import config, db, security
    security._failures.clear()
    config.reset_settings()
    db.reset_engine()
    from webapp.db import SessionLocal, User
    from webapp.security import hash_password
    s = SessionLocal()
    s.add(User(username="auditor", display_name="A. Auditor", password_hash=hash_password("een-lang-wachtwoord"), is_admin=True))
    s.commit()
    s.close()

    def fake_collector(args, on_output):
        if "Invoke-CisCollection.ps1" in args[5]:
            out = Path(args[args.index("-OutputRoot") + 1])
            cfg = json.loads(Path(args[args.index("-ConfigPath") + 1]).read_text())
            assert cfg["certificatePath"].endswith("cert.pfx") and cfg["tenantId"] == TENANT
            shutil.copytree(FIXTURE, out / "contoso_20261123-090000")
            for p in (out / "contoso_20261123-090000").glob("results"):
                shutil.rmtree(p)
            on_output("Gegevens opgehaald")
            return 0
        out = Path(args[args.index("-OutFile") + 1])
        out.write_text(json.dumps({"results": [
            {"Onderdeel": "Microsoft Graph", "Controle": "Directory.Read.All", "Status": "OK", "Toelichting": "", "Controls": ""},
            {"Onderdeel": "Entra-rol", "Controle": "Global Reader", "Status": "ONTBREEKT", "Toelichting": "Niet toegekend", "Controls": "8.x"}]}))
        return 1

    from webapp import jobs
    monkeypatch.setattr(jobs, "run_process", fake_collector)
    from webapp.main import app
    yield TestClient(app, base_url="https://audit.example.nl")
    db.reset_engine()
    config.reset_settings()


def csrf_of(html: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def login(c):
    r = c.post("/login", data={"username": "auditor", "password": "een-lang-wachtwoord"}, follow_redirects=False)
    assert r.status_code == 303
    return csrf_of(c.get("/").text)


def new_customer(c, csrf):
    r = c.post("/customers", data={"name": "Contoso BV", "tenant_domain": "contoso.onmicrosoft.com", "tenant_id": TENANT,
                                   "levels": ["L1", "L2"], "license_profile": "E5", "csrf": csrf}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return int(r.headers["location"].rsplit("/", 1)[1])


def run_queued():
    from webapp.jobs import claim_next, run_job
    while (jid := claim_next()) is not None:
        run_job(jid)


def test_requires_login(env):
    r = env.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert env.get("/healthz").text == "ok"


def test_wrong_password_and_lockout(env):
    for _ in range(5):
        r = env.post("/login", data={"username": "auditor", "password": "fout"})
        assert "Onjuiste" in r.text
    r = env.post("/login", data={"username": "auditor", "password": "een-lang-wachtwoord"})
    assert "Te veel mislukte pogingen" in r.text


def test_csrf_required(env):
    login(env)
    r = env.post("/customers", data={"name": "X", "tenant_domain": "x.onmicrosoft.com", "tenant_id": TENANT, "csrf": "fout"})
    assert r.status_code == 400


def test_full_flow(env):
    csrf = login(env)
    cid = new_customer(env, csrf)
    page = env.get(f"/customers/{cid}").text
    assert "adminconsent?client_id=11111111" in page and "redirect_uri=https%3A%2F%2Faudit.example.nl%2Fconsent%2Fcallback" in page

    # toestemming: de beheerder van de klant komt terug op de callback
    state = re.search(r"state=([^\"&]+)", page).group(1)
    from urllib.parse import unquote
    r = env.get("/consent/callback", params={"admin_consent": "True", "tenant": TENANT, "state": unquote(state)})
    assert "toestemming is gegeven" in r.text
    r = env.get("/consent/callback", params={"admin_consent": "True", "tenant": "11111111-0000-0000-0000-000000000000",
                                             "state": unquote(state)})
    assert "andere tenant" in r.text

    # pre-flight
    r = env.post(f"/customers/{cid}/preflight", data={"csrf": csrf}, follow_redirects=False)
    assert r.status_code == 303
    run_queued()
    page = env.get(f"/customers/{cid}").text
    assert "Er ontbreekt iets" in page and "Niet toegekend" in page

    # audit
    r = env.post(f"/customers/{cid}/audits", data={"csrf": csrf}, follow_redirects=False)
    job_url = r.headers["location"]
    assert env.post(f"/customers/{cid}/audits", data={"csrf": csrf}).status_code == 409  # al een taak bezig
    run_queued()
    assert "Klaar: 160 controls" in env.get(job_url).text
    from webapp.db import Audit, SessionLocal
    s = SessionLocal()
    audit = s.query(Audit).one()
    aid = audit.id
    assert audit.status == "ready" and audit.summary["overall"]["total"] == 160
    run = json.loads((Path(audit.run_dir) / "run.json").read_text())
    assert run["operator"] == "A. Auditor"
    s.close()

    page = env.get(f"/audits/{aid}").text
    assert "Microsoft 365 admin center" in page and 'id="c-1.1.1"' in page
    assert "160 van 160" in page
    assert "4 van 160" not in env.get(f"/audits/{aid}", params={"status": "FAIL", "section": "1"}).text

    # beoordelen
    r = env.post(f"/audits/{aid}/review/1.1.1", data={"verdict": "Voldoet niet", "risk": "Hoog", "comment": "Jan is synced",
                                                       "csrf": csrf}, follow_redirects=False)
    assert r.status_code == 303
    review_file = Path(audit.run_dir) / "review" / "review.json"
    rv = json.loads(review_file.read_text())
    assert rv["items"]["1.1.1"]["reviewer"] == "A. Auditor"
    assert env.post(f"/audits/{aid}/review/1.1.1", data={"verdict": "Onzin", "csrf": csrf}).status_code == 400

    # export kan pas als alles beoordeeld is; de oude rapportknoppen zijn weg
    page = env.get(f"/audits/{aid}").text
    assert "Export afwijkingen" in page and "Conceptrapport" not in page and "Rapport (Word)" not in page
    assert env.post(f"/audits/{aid}/export", data={"csrf": csrf}).status_code == 409
    assert env.post(f"/audits/{aid}/report", data={"csrf": csrf}).status_code in (404, 405)

    env.post(f"/audits/{aid}/accept-suggestions", data={"csrf": csrf})
    from cisaudit.review import merged_findings
    _, its, _ = merged_findings(Path(audit.run_dir))
    fails = {i["id"]: i for i in its if i["status"] == "FAIL" and i["id"] != "1.1.1"}
    assert fails and env.post(f"/audits/{aid}/accept-suggestions", data={"csrf": csrf, "which": "x"}).status_code == 400
    r = env.post(f"/audits/{aid}/accept-suggestions", data={"csrf": csrf, "which": "fail", "section": "1"},
                 follow_redirects=False)
    assert r.headers["location"].endswith("?section=1")
    rv = json.loads(review_file.read_text())
    assert all((c in rv["items"]) == (f["section"] == "1") for c, f in fails.items())
    env.post(f"/audits/{aid}/accept-suggestions", data={"csrf": csrf, "which": "fail"})
    rv = json.loads(review_file.read_text())
    assert all(rv["items"][c]["verdict"] == "Voldoet niet" for c in fails)
    assert rv["items"]["1.1.1"]["comment"] == "Jan is synced"
    _, its, _ = merged_findings(Path(audit.run_dir))
    assert all(i["finalRisk"] == i["impact"] for i in its if i["id"] in fails)
    open_ids = rv["unreviewed"]
    assert "1.1.3" in rv["items"] and open_ids
    for cid_ in open_ids:
        env.post(f"/audits/{aid}/review/{cid_}", data={"verdict": "Deels", "csrf": csrf})
    r = env.post(f"/audits/{aid}/export", data={"csrf": csrf}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith(".zip") and "/files/export/Export_" in r.headers["location"]
    z = env.get(r.headers["location"])
    assert z.status_code == 200 and z.headers["content-disposition"].startswith("attachment")
    import io
    import zipfile
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert any(n.endswith("/afwijkingen.md") for n in names) and any(n.endswith("/bewijs/1.1.1.json") for n in names)
    assert "Export_" in env.get(f"/audits/{aid}").text
    # beoordeling blijft na een export aanpasbaar
    assert env.post(f"/audits/{aid}/review/1.1.1", data={"verdict": "Voldoet niet", "csrf": csrf}).status_code == 200

    assert "komen overeen met het manifest" in env.get(f"/audits/{aid}/verify").text
    assert env.get(f"/audits/{aid}/files/..%2F..%2F..%2Fsecret.key").status_code == 404
    assert env.get(f"/audits/{aid}/files/../../secret.key").status_code in (404, 422)
    assert env.get(f"/audits/{aid}/files/evidence/1.1.1.json").json()["control"]["id"] == "1.1.1"
    r = env.get(f"/audits/{aid}/files/evidence/6.2.1.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.headers["content-disposition"].startswith("inline")

    # overzicht en logboek
    assert "Contoso BV" in env.get("/").text
    log = env.get("/log").text
    assert "review.saved" in log and "export" in log and "consent.granted" in log


def test_sso_login(env, monkeypatch):
    import base64

    import httpx

    from webapp import entra

    r = env.get("/login/entra", follow_redirects=False)
    assert r.headers["location"].startswith("https://login.microsoftonline.com/aaaaaaaa-")
    state = re.search(r"state=([^&]+)", r.headers["location"]).group(1)
    nonce = entra.unsign(env.cookies.get("cis_sso"))["n"]

    def idtoken(upn):
        body = {"tid": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "aud": "sso-client", "nonce": nonce,
                "preferred_username": upn, "name": "Piet"}
        p = base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
        return f"x.{p}.y"

    upn = {"v": "onbekend@bureau.nl"}
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"id_token": idtoken(upn["v"])}))
    real = httpx.Client
    monkeypatch.setattr(entra.httpx, "Client", lambda **kw: real(transport=transport))
    r = env.get("/login/entra/callback", params={"code": "abc", "state": state})
    assert "heeft geen toegang" in r.text

    upn["v"] = "auditor"
    r = env.get("/login/entra/callback", params={"code": "abc", "state": state}, follow_redirects=False)
    assert r.status_code == 303
    assert "Klanten" in env.get("/").text


def test_user_management(env):
    csrf = login(env)
    r = env.post("/users", data={"username": "nieuw@bureau.nl", "display_name": "Nieuw", "password": "kort", "csrf": csrf})
    assert "minimaal 12" in r.text
    env.post("/users", data={"username": "sso@bureau.nl", "display_name": "SSO", "password": "", "csrf": csrf})
    assert "alleen Microsoft" in env.get("/users").text


def test_demo_data(env):
    from webapp.demo import load_demo
    out = load_demo()
    assert any("twee audits" in line for line in out)
    assert load_demo() == ["Democlient bestaat al; niets toegevoegd"]
    csrf = login(env)
    page = env.get("/customers/1").text
    assert "democlient met voorbeelddata" in page
    r = env.post("/customers/1/audits", data={"csrf": csrf})
    assert r.status_code == 400 and "democlient" in r.text and "<html" in r.text
    audits = env.get("/").text
    assert "Contoso BV (demo)" in audits
    from webapp.db import Audit, SessionLocal
    s = SessionLocal()
    newest = max(s.query(Audit).all(), key=lambda a: a.created_at)
    s.close()
    assert "▲2" in env.get(f"/audits/{newest.id}").text   # verbeterd t.o.v. de vorige audit


def _run_zip(tenant: str, extra: dict | None = None) -> bytes:
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        run = json.loads((FIXTURE / "run.json").read_text(encoding="utf-8-sig"))
        run.update({"tenantId": tenant, "authMode": "interactive", "account": "auditor@contoso.onmicrosoft.com", "appId": None})
        z.writestr("run.json", json.dumps(run))
        z.writestr("collection-log.json", (FIXTURE / "collection-log.json").read_text(encoding="utf-8-sig"))
        for f in (FIXTURE / "raw").glob("*.json"):
            z.writestr(f"raw\\{f.name}", f.read_bytes())  # Windows-scheidingsteken
        z.writestr("../../evil.json", "{}")
        z.writestr("results/findings.json", "{}")
        for k, v in (extra or {}).items():
            z.writestr(k, v)
    return buf.getvalue()


def test_upload_interactive_run(env, monkeypatch):
    monkeypatch.delenv("CIS_APP_ID")
    from webapp import config
    config.reset_settings()
    csrf = login(env)
    cid = new_customer(env, csrf)
    page = env.get(f"/customers/{cid}").text
    assert "Run uploaden" in page and "-Interactive -TenantDomain contoso.onmicrosoft.com" in page

    def up(data, token=csrf):
        return env.post(f"/customers/{cid}/audits/upload", data={"csrf": token},
                        files={"file": ("run.zip", data, "application/zip")}, follow_redirects=False)

    assert up(_run_zip(TENANT), token="fout").status_code == 400
    r = up(_run_zip("99999999-0000-0000-0000-000000000000"))
    assert r.status_code == 400 and "niet van Contoso BV" in r.text
    assert "geen zip" in up(b"geen zip").text

    r = up(_run_zip(TENANT))
    assert r.status_code == 303, r.text
    from webapp.db import Audit, SessionLocal
    s = SessionLocal()
    audit = s.query(Audit).one()
    assert audit.status == "ready" and audit.summary["overall"]["total"] == 160
    run_dir = Path(audit.run_dir)
    run = json.loads((run_dir / "run.json").read_text())
    assert run["uploadedBy"] == "A. Auditor" and run["authMode"] == "interactive"
    assert (run_dir / "raw").is_dir() and (run_dir / "evidence" / "1.1.1.json").exists()
    assert not (run_dir.parents[2] / "evil.json").exists() and not list(run_dir.parents[3].glob("evil.json"))
    s.close()
    assert "160 van 160" in env.get(r.headers["location"]).text
    assert "audit.uploaded" in env.get("/log").text
    assert env.post(f"/audits/{audit.id}/export", data={"csrf": csrf}).status_code == 409
