from ..model import failed, not_applicable, passed
from . import check, mail_domains


@check("2.1.2")
def common_attachment_filter(raw):
    pols = [{"Identity": p.get("Identity"), "EnableFileFilter": p.get("EnableFileFilter")}
            for p in raw.list("exo.malwareFilterPolicies")]
    bad = [p for p in pols if p["EnableFileFilter"] is not True]
    expected = "EnableFileFilter = True in alle anti-malwarebeleidsregels"
    if not pols:
        return failed("Geen anti-malwarebeleid gevonden", expected=expected, actual=[])
    if bad:
        return failed(f"Bijlagefilter uit in {len(bad)} beleid(sregel)s", expected=expected, actual=bad,
                      evidence={"policies": pols})
    return passed("Bijlagefilter staat aan in alle beleidsregels", expected=expected, actual=pols,
                  evidence={"policies": pols})


@check("2.1.9")
def dkim_enabled(raw):
    domains = mail_domains(raw)
    if not domains:
        return not_applicable("Geen eigen maildomeinen")
    cfg = {c.get("Domain", "").lower(): c.get("Enabled") for c in raw.list("exo.dkimSigningConfig")}
    rows = [{"domain": d, "dkimEnabled": cfg.get(d, False)} for d in domains]
    bad = [r["domain"] for r in rows if r["dkimEnabled"] is not True]
    expected = "DKIM-ondertekening ingeschakeld voor ieder maildomein"
    if bad:
        return failed(f"DKIM niet ingeschakeld voor: {', '.join(bad)}", expected=expected, actual=bad,
                      evidence={"domains": rows})
    return passed(f"DKIM ingeschakeld voor alle {len(domains)} maildomeinen", expected=expected, actual=rows,
                  evidence={"domains": rows})


def _dns(raw):
    return {k.lower(): v for k, v in (raw.get("dns.records") or {}).items()}


@check("2.1.8")
def spf_published(raw):
    domains = mail_domains(raw)
    if not domains:
        return not_applicable("Geen eigen maildomeinen")
    dns = _dns(raw)
    rows = []
    for d in domains:
        spf = [t for t in (dns.get(d, {}).get("txt") or []) if t.lower().startswith("v=spf1")]
        ok = len(spf) == 1 and "spf.protection.outlook.com" in spf[0].lower()
        rows.append({"domain": d, "spf": spf, "ok": ok})
    bad = [r["domain"] for r in rows if not r["ok"]]
    expected = "Precies één SPF-record per maildomein met include:spf.protection.outlook.com"
    if bad:
        return failed(f"SPF ontbreekt of is onjuist voor: {', '.join(bad)}", expected=expected, actual=rows,
                      evidence={"domains": rows})
    return passed("SPF correct gepubliceerd voor alle maildomeinen", expected=expected, actual=rows,
                  evidence={"domains": rows})


def _dmarc_policy(record: str) -> str | None:
    for part in record.split(";"):
        k, _, v = part.strip().partition("=")
        if k.strip().lower() == "p":
            return v.strip().lower()
    return None


@check("2.1.10")
def dmarc_published(raw):
    domains = mail_domains(raw)
    if not domains:
        return not_applicable("Geen eigen maildomeinen")
    dns = _dns(raw)
    rows = []
    for d in domains:
        recs = [t for t in (dns.get(d, {}).get("dmarc") or []) if t.lower().startswith("v=dmarc1")]
        policy = _dmarc_policy(recs[0]) if len(recs) == 1 else None
        rows.append({"domain": d, "dmarc": recs, "policy": policy, "ok": policy in ("quarantine", "reject")})
    bad = [r["domain"] for r in rows if not r["ok"]]
    expected = "DMARC-record met p=quarantine of p=reject voor ieder maildomein"
    if bad:
        return failed(f"DMARC ontbreekt of is te zwak voor: {', '.join(bad)}", expected=expected, actual=rows,
                      evidence={"domains": rows})
    return passed("DMARC correct gepubliceerd voor alle maildomeinen", expected=expected, actual=rows,
                  evidence={"domains": rows})
