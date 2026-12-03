import json
import shutil
from pathlib import Path

import pytest
from docx import Document
from openpyxl import load_workbook

from cisaudit.catalog import load_catalog
from cisaudit.checks import REGISTRY
from cisaudit.engine import evaluate_run
from cisaudit.evidence import verify_manifest
from cisaudit.report import ReportNotFinal, build_report
from cisaudit.review import COL, export_review, import_review

FIXTURE = Path(__file__).parent / "fixtures" / "sample-run"


@pytest.fixture
def run(tmp_path):
    d = tmp_path / "run"
    shutil.copytree(FIXTURE, d)
    evaluate_run(d)
    return d


def statuses(run):
    doc = json.loads((run / "results" / "findings.json").read_text())
    return {f["id"]: f["status"] for f in doc["findings"]}


def test_catalog_and_registry_consistent():
    cat = load_catalog()
    ids = {c.id for c in cat.controls}
    assert set(REGISTRY) <= ids, f"checks zonder control: {set(REGISTRY) - ids}"
    for c in cat.controls:
        if c.automated:
            assert c.id in REGISTRY, f"{c.id} staat op automated maar heeft geen check"


def test_expected_statuses(run):
    s = statuses(run)
    assert s["1.1.1"] == "FAIL"      # gesynchroniseerde Exchange-admin
    assert s["1.1.3"] == "PASS"      # 2 global admins
    assert s["1.2.2"] == "FAIL"      # info@ kan aanmelden
    assert s["2.1.9"] == "FAIL"      # DKIM uit op marketingdomein
    assert s["2.1.10"] == "FAIL"     # p=none
    assert s["5.2.2.2"] == "FAIL"    # alleen report-only beleid
    assert s["5.2.2.3"] == "PASS"
    assert s["5.2.3.4"] == "FAIL"    # piet zonder MFA, gast telt niet mee
    assert s["8.2.1"] == "ERROR"     # dataset niet opgehaald
    assert s["3.2.1"] == "PASS" and s["3.2.3"] == "FAIL"   # DLP Copilot alleen in testmodus
    assert s["6.3.2"] == "PASS"
    # v7-uitbreiding
    assert s["1.1.4"] == "FAIL"      # Exchange-admin met E5
    assert s["1.2.1"] == "FAIL"      # openbare groep
    assert s["1.3.2"] == "PASS"
    assert s["1.3.3"] == "FAIL"      # anoniem agenda delen
    assert s["2.1.1"] == "FAIL"      # geen Safe Links-beleid
    assert s["2.1.12"] == "FAIL" and s["2.1.13"] == "PASS"
    assert s["2.1.15"] == "FAIL"
    assert s["5.1.6.2"] == "PASS" and s["5.1.6.3"] == "FAIL"
    assert s["5.2.2.4"] == "PASS" and s["5.2.2.5"] == "PASS"
    assert s["5.2.2.7"] == "PASS" and s["5.2.2.8"] == "FAIL"
    assert s["5.2.2.12"] == "PASS" and s["5.2.2.17"] == "PASS"
    assert s["5.2.3.5"] == "FAIL"    # sms aan
    assert s["6.2.2"] == "FAIL" and s["6.2.3"] == "FAIL" and s["6.3.1"] == "FAIL"
    assert s["6.5.2"] == "PASS" and s["6.5.4"] == "PASS" and s["6.5.5"] == "FAIL"
    assert s["8.1.1"] == "MANUAL"    # Google Drive aan: auditor beoordeelt of die dienst goedgekeurd is
    assert s["8.5.2"] == "PASS" and s["8.5.5"] == "FAIL"
    assert s["8.2.2"] == "ERROR"     # federatieconfiguratie niet opgehaald
    # automatisering handmatige controls
    assert s["4.1"] == "FAIL" and s["4.2"] == "FAIL"
    assert s["5.3.1"] == "PASS" and s["5.3.4"] == "PASS" and s["5.3.5"] == "FAIL"
    assert s["5.1.8.1"] == "NOT_APPLICABLE"   # geen hybride identiteit
    assert s["7.2.4"] == "FAIL" and s["7.2.9"] == "PASS"
    assert "7.3.3" not in s and "7.3.4" not in s     # niet in CIS v7.0.0
    assert s["9.1.4"] == "MANUAL"    # Fabric niet ingeschakeld voor deze klant: handmatig


def test_evidence_files_and_hashes(run):
    doc = json.loads((run / "results" / "findings.json").read_text())
    for f in doc["findings"]:
        if not f["evidenceFile"]:
            continue
        ev = json.loads((run / f["evidenceFile"]).read_text())
        assert ev["control"]["id"] == f["id"]
        assert ev["tenant"]["tenantDomain"] == "contoso.onmicrosoft.com"
    f = next(x for x in doc["findings"] if x["id"] == "2.1.9")
    assert {d["name"] for d in f["datasets"]} == {"graph.domains", "exo.dkimSigningConfig"}
    assert verify_manifest(run) == []


def test_tampering_detected(run):
    p = run / "raw" / "exo.organizationConfig.json"
    p.write_text(p.read_text().replace('"AuditDisabled": false', '"AuditDisabled": true'))
    problems = verify_manifest(run)
    assert any("raw/exo.organizationConfig.json" in x for x in problems)


def _fill_review(xlsx: Path, only=None, reviewer="R. Auditor"):
    wb = load_workbook(xlsx)
    ws = wb["Beoordeling"]
    for row in range(2, ws.max_row + 1):
        cid = ws.cell(row=row, column=COL["ID"]).value
        if only and cid not in only:
            continue
        suggestion = ws.cell(row=row, column=COL["Voorstel eindoordeel"]).value or "Deels"
        ws.cell(row=row, column=COL["Eindoordeel *"]).value = suggestion
        ws.cell(row=row, column=COL["Beoordeeld door *"]).value = reviewer
        if cid == "8.5.1":
            ws.cell(row=row, column=COL["Eindoordeel *"]).value = "N.v.t."
            ws.cell(row=row, column=COL["Toelichting auditor"]).value = "Klant gebruikt geen Teams-vergaderingen extern"
    wb.save(xlsx)


def test_draft_report_until_reviewed(run):
    xlsx = export_review(run)
    _fill_review(xlsx, only={"1.1.1", "1.1.3"})
    rv = import_review(run)
    assert set(rv["items"]) == {"1.1.1", "1.1.3"}
    with pytest.raises(ReportNotFinal):
        build_report(run, final=True)
    res = build_report(run, house=False)
    assert res["draft"] and "_CONCEPT" in res["word"].name
    text = "\n".join(p.text for p in Document(res["word"]).paragraphs)
    assert "CONCEPT" in text
    assert "_CONCEPT" in build_report(run)["word"].name


def test_full_flow_final_report(run):
    xlsx = export_review(run)
    _fill_review(xlsx)
    rv = import_review(run)
    assert rv["unreviewed"] == []
    res = build_report(run, final=True, house=False)
    assert not res["draft"]
    d = Document(res["word"])
    body = "\n".join(p.text for p in d.paragraphs)
    assert "Managementsamenvatting" in body
    cells = [c.text for t in d.tables for r in t.rows for c in r.cells]
    assert not any("Klant gebruikt geen Teams-vergaderingen extern" in c for c in cells)  # werknotitie, niet in rapport
    wb = load_workbook(res["excel"])
    assert wb["Controls"].max_row == 1 + len(load_catalog().controls)
    assert verify_manifest(run) == []


def test_review_validation(run):
    xlsx = export_review(run)
    wb = load_workbook(xlsx)
    ws = wb["Beoordeling"]
    ws.cell(row=2, column=COL["Eindoordeel *"]).value = "Voldoet"  # zonder 'Beoordeeld door'
    wb.save(xlsx)
    with pytest.raises(ValueError, match="Beoordeeld door"):
        import_review(run)


def test_levels_filter(tmp_path):
    d = tmp_path / "run"
    shutil.copytree(FIXTURE, d)
    doc = evaluate_run(d, levels=["L1"])
    assert all(f["level"] == "L1" for f in doc["findings"])


def test_evidence_screenshots(run):
    from PIL import Image
    from cisaudit.evidence import sha256_file
    from cisaudit.screenshot import build_lines, command_for

    doc = json.loads((run / "results" / "findings.json").read_text())
    for f in doc["findings"]:
        json_path, png_path = run / "evidence" / f"{f['id']}.json", run / "evidence" / f"{f['id']}.png"
        if f["datasets"]:
            # opgehaalde gegevens: altijd JSON én PNG, ook bij Handmatig
            assert f["evidenceFile"] and json_path.exists() and sha256_file(json_path) == f["evidenceSha256"]
            assert f["evidenceImage"] and png_path.exists() and sha256_file(png_path) == f["evidenceImageSha256"]
        else:
            # geen respons: geen bewijsbestanden
            assert f["evidenceFile"] is None and f["evidenceImage"] is None
            assert not json_path.exists() and not png_path.exists()
    by_id = {f["id"]: f for f in doc["findings"]}
    assert by_id["8.1.1"]["status"] == "MANUAL" and by_id["8.1.1"]["evidenceImage"]  # data opgehaald
    assert by_id["1.1.2"]["evidenceFile"] is None  # puur handmatig
    f = next(x for x in doc["findings"] if x["id"] == "6.2.1")
    with Image.open(run / f["evidenceImage"]) as img:
        assert img.format == "PNG" and img.width > 800
    # de afbeelding wordt opgebouwd uit het JSON-bewijs: commando, tenant, uitvoer en uitkomst
    ev = json.loads((run / f["evidenceFile"]).read_text())
    text = "\n".join(t for _, t in build_lines(ev, f["evidenceFile"]))
    assert "Get-HostedOutboundSpamFilterPolicy" in text and "contoso.onmicrosoft.com" in text
    assert "AutoForwardingMode" in text and "Resultaat" in text
    assert command_for("GET /v1.0/domains") == "Invoke-MgGraphRequest -Method GET -Uri 'https://graph.microsoft.com/v1.0/domains'"
    # PNG's vallen onder het manifest
    assert verify_manifest(run) == []
    (run / f["evidenceImage"]).write_bytes(b"nep")
    assert f"gewijzigd: {f['evidenceImage']}" in verify_manifest(run)


def test_report_contains_screenshots(run):
    res = build_report(run, house=False)
    assert len(Document(res["word"]).inline_shapes) == sum(
        1 for f in json.loads((run / "results" / "findings.json").read_text())["findings"] if f["evidenceImage"])
    assert len(Document(build_report(run, screenshots=False, house=False)["word"]).inline_shapes) == 0
    ws = load_workbook(res["excel"])["Controls"]
    links = [c.hyperlink.target for c in ws["P"][1:] if c.hyperlink]
    assert "../evidence/6.2.1.png" in links


def test_stale_evidence_removed(tmp_path):
    """Bewijs van een eerdere evaluatie verdwijnt als er voor die control geen gegevens meer zijn."""
    d = tmp_path / "run"
    shutil.copytree(FIXTURE, d)
    evaluate_run(d)
    assert (d / "evidence" / "7.2.1.json").exists() and (d / "evidence" / "7.2.1.png").exists()
    (d / "raw" / "graph.sharepointSettings.json").unlink()
    (d / "raw" / "spo.tenant.json").unlink()
    doc = evaluate_run(d)
    f = next(x for x in doc["findings"] if x["id"] == "7.2.1")
    assert f["evidenceFile"] is None
    assert not (d / "evidence" / "7.2.1.json").exists() and not (d / "evidence" / "7.2.1.png").exists()


def test_skipped_dataset_is_manual_not_error(tmp_path):
    """Interactieve modus: een bewust niet opgehaalde dataset (scope niet gevraagd) geeft MANUAL, een fout ERROR."""
    d = tmp_path / "run"
    shutil.copytree(FIXTURE, d)
    (d / "raw" / "graph.sharepointSettings.json").unlink()
    (d / "raw" / "graph.accessReviews.json").unlink()
    log = json.loads((d / "collection-log.json").read_text(encoding="utf-8-sig"))
    log["datasets"] += [
        {"dataset": "graph.sharepointSettings", "success": False, "skipped": True, "error": "scope niet gevraagd"},
        {"dataset": "graph.accessReviews", "success": False, "error": "Forbidden"},
    ]
    (d / "collection-log.json").write_text(json.dumps(log), encoding="utf-8")
    doc = evaluate_run(d)
    by_id = {f["id"]: f for f in doc["findings"]}
    assert by_id["7.2.1"]["status"] == "MANUAL" and "scope niet gevraagd" in by_id["7.2.1"]["summary"]
    assert by_id["5.3.2"]["status"] == "ERROR"


def _all_text(d):
    from docx.oxml.ns import qn
    return "\n".join(t.text or "" for part in d.part.package.iter_parts() if hasattr(part, "_element")
                     for t in part._element.iter(qn("w:t")))


def test_house_template_report(run):
    from cisaudit.textreport import build_text_report
    res = build_report(run, author="A. Auditor", doc_code="CON_M365_Q4_2026")
    d = Document(res["word"])
    text = _all_text(d)
    assert "{{" not in text
    assert "Contoso" in text and "A. Auditor" in text and "CON_M365_Q4_2026" in text and res["excel"].name in text
    assert "RT-001" in text and "[INSERT POC]" in text and "Beschrijving:" not in text
    first = next(t for t in d.tables if t.rows[0].cells[0].text == "RT-001")
    rows = {r.cells[1].text: r.cells[2].text for r in first.rows}
    assert "Customer Lockbox staat uit" in rows["Risico"] and rows["Aanbeveling"] and "CIS 1.1.1" in rows["Samenvatting"]
    from docx.oxml.ns import qn
    heads = [p for p in d.paragraphs if p.style.style_id == "Kop3"]
    assert len(heads) >= 2 and heads[1]._p.pPr.find(qn("w:pageBreakBefore")) is not None
    sdt = d.element.body.find(".//" + qn("w:sdt"))
    toc = "".join(t.text or "" for t in sdt.iter(qn("w:t")))
    assert "5.1.1 Microsoft 365 Admin Center" in toc and "Microsoft 365 Defender" not in toc.split("5.1.1")[0]
    assert "CIS 1.1.1 Ensure Administrative accounts are cloud-only" in text
    # bevindingen uit een met de hand bijgewerkt conceptrapport
    txt = build_text_report(run).read_text(encoding="utf-8").replace("Customer Lockbox staat uit.", "Lockbox: handmatig aangepast.")
    text2 = _all_text(Document(build_report(run, text=txt)["word"]))
    assert "Lockbox: handmatig aangepast." in text2 and "{{" not in text2


def test_auditor_comment_never_in_report(run):
    """Toelichting van de auditor is een werknotitie: nooit letterlijk in txt, Word of Excel-bijlage."""
    from cisaudit.textreport import build_text_report
    xlsx = export_review(run)
    wb = load_workbook(xlsx)
    ws = wb["Beoordeling"]
    head = [c.value for c in ws[1]]
    for row in range(2, ws.max_row + 1):
        ws.cell(row=row, column=head.index("Eindoordeel *") + 1).value = "Voldoet niet"
        ws.cell(row=row, column=head.index("Beoordeeld door *") + 1).value = "A. Auditor"
        ws.cell(row=row, column=head.index("Toelichting auditor") + 1).value = "Alle 3 staan op On"
    wb.save(xlsx)
    import_review(run)
    assert "Alle 3 staan op On" not in build_text_report(run).read_text(encoding="utf-8")
    res = build_report(run)
    assert "Alle 3 staan op On" not in _all_text(Document(res["word"]))
    xl = load_workbook(res["excel"])["Controls"]
    assert not any("Alle 3 staan op On" in str(c.value) for row in xl.iter_rows() for c in row)


def test_export_only_deviations_with_evidence(run):
    import hashlib
    import zipfile

    from cisaudit.export import ExportNotReady, build_export
    with pytest.raises(ExportNotReady):
        build_export(run)
    xlsx = export_review(run)
    wb = load_workbook(xlsx)
    ws = wb["Beoordeling"]
    head = [c.value for c in ws[1]]
    ids = []
    for row in range(2, ws.max_row + 1):
        cid = str(ws.cell(row=row, column=1).value)
        ids.append(cid)
        verdict = "Voldoet niet" if cid in ("1.1.1", "6.2.1") else "Deels" if cid == "2.1.1" else "Voldoet"
        ws.cell(row=row, column=head.index("Eindoordeel *") + 1).value = verdict
        ws.cell(row=row, column=head.index("Beoordeeld door *") + 1).value = "A. Auditor"
    ws.cell(row=ids.index("1.1.1") + 2, column=head.index("Toelichting auditor") + 1).value = "Alle 3 staan op On"
    wb.save(xlsx)
    import_review(run)
    out = build_export(run)
    z = zipfile.ZipFile(out)
    base = z.namelist()[0].split("/")[0]
    files = {n[len(base) + 1:]: z.read(n) for n in z.namelist()}
    data = json.loads(files["afwijkingen.json"])
    assert [r["id"] for r in data["afwijkingen"]] == ["1.1.1", "2.1.1", "6.2.1"]
    assert data["afwijkingen"][0]["notitieAuditor"] == "Alle 3 staan op On"
    md = files["afwijkingen.md"].decode()
    assert "CIS 1.1.1" in md and "CIS 1.1.3" not in md and "werknotitie" in md
    assert "bewijs/1.1.1.json" in files and "bewijs/1.1.1.png" in files and "LEESMIJ.md" in files
    for r in data["afwijkingen"]:
        for d in r["ruweGegevens"]:
            assert d["bestand"] in files
    sums = dict(line.split("  ")[::-1] for line in files["SHA256SUMS"].decode().splitlines())
    assert set(sums) == set(files) - {"SHA256SUMS"}
    assert all(hashlib.sha256(files[n]).hexdigest() == h for n, h in sums.items())
    assert not verify_manifest(run)
