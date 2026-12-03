from ..model import failed, not_applicable, passed
from ..rawdata import MissingDataset
from . import check, mail_domains, setting_check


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


def _policies(raw, name, default_only=False):
    pols = raw.list(name)
    if default_only:
        d = [p for p in pols if p.get("IsDefault") or p.get("Identity") == "Default"]
        return d or pols
    return pols


@check("2.1.1")
def safe_links(raw):
    want = {"EnableSafeLinksForEmail": True, "EnableSafeLinksForTeams": True, "EnableSafeLinksForOffice": True,
            "TrackClicks": True, "AllowClickThrough": False, "ScanUrls": True, "EnableForInternalSenders": True,
            "DeliverMessageAfterScan": True, "DisableUrlRewrite": False}
    pols = raw.list("exo.safeLinksPolicies")
    rows = [{"Name": p.get("Name") or p.get("Identity"), **{k: p.get(k) for k in want}} for p in pols]
    good = [r["Name"] for r in rows if all(r[k] == v for k, v in want.items())]
    expected = "Minstens één Safe Links-beleid met: " + ", ".join(f"{k}={v}" for k, v in want.items())
    if good:
        return passed(f"Safe Links correct ingesteld in: {', '.join(good)} (controleer dat dit alle ontvangers dekt)",
                      expected=expected, actual=good, evidence={"policies": rows})
    return failed("Geen Safe Links-beleid met alle vereiste instellingen", expected=expected, actual=rows,
                  evidence={"policies": rows})


@check("2.1.3")
def malware_internal_notifications(raw):
    rows = [{"Identity": p.get("Identity"), "EnableInternalSenderAdminNotifications": p.get("EnableInternalSenderAdminNotifications"),
             "InternalSenderAdminAddress": p.get("InternalSenderAdminAddress")} for p in _policies(raw, "exo.malwareFilterPolicies", True)]
    bad = [r for r in rows if not (r["EnableInternalSenderAdminNotifications"] and r["InternalSenderAdminAddress"])]
    expected = "EnableInternalSenderAdminNotifications = True met een InternalSenderAdminAddress"
    if bad or not rows:
        return failed("Geen melding bij malware van interne afzenders", expected=expected, actual=rows, evidence={"policies": rows})
    return passed("Beheerders krijgen melding bij malware van interne afzenders", expected=expected, actual=rows,
                  evidence={"policies": rows})


@check("2.1.4")
def safe_attachments(raw):
    rows = [{"Name": p.get("Name") or p.get("Identity"), "Enable": p.get("Enable"), "Action": p.get("Action"),
             "QuarantineTag": p.get("QuarantineTag", "niet opgehaald")} for p in raw.list("exo.safeAttachmentPolicies")]
    # QuarantineTag ontbreekt in runs van vóór collector 0.4.1: dan niet op afkeuren
    good = [r["Name"] for r in rows if r["Enable"] and r["Action"] == "Block"
            and r["QuarantineTag"] in ("AdminOnlyAccessPolicy", "niet opgehaald")]
    expected = "Ingeschakeld Safe Attachments-beleid met Action = Block en QuarantineTag = AdminOnlyAccessPolicy"
    if good:
        return passed(f"Safe Attachments ingeschakeld: {', '.join(good)}", expected=expected, actual=rows, evidence={"policies": rows})
    return failed("Geen ingeschakeld Safe Attachments-beleid", expected=expected, actual=rows, evidence={"policies": rows})


@check("2.1.5")
def safe_attachments_spo(raw):
    return setting_check(raw, "exo.atpPolicyForO365",
                         {"EnableATPForSPOTeamsODB": True, "EnableSafeDocs": True, "AllowSafeDocsOpen": False},
                         "Safe Attachments voor SharePoint, OneDrive en Teams staat aan",
                         "Safe Attachments voor SharePoint, OneDrive en Teams niet volledig ingesteld")


@check("2.1.6")
def outbound_spam_notify(raw):
    rows = [{"Identity": p.get("Identity"), "BccSuspiciousOutboundMail": p.get("BccSuspiciousOutboundMail"),
             "NotifyOutboundSpam": p.get("NotifyOutboundSpam"), "NotifyOutboundSpamRecipients": p.get("NotifyOutboundSpamRecipients"),
             "BccSuspiciousOutboundAdditionalRecipients": p.get("BccSuspiciousOutboundAdditionalRecipients")}
            for p in _policies(raw, "exo.hostedOutboundSpamFilterPolicies", True)]
    bad = [r for r in rows if not (r["BccSuspiciousOutboundMail"] and r["BccSuspiciousOutboundAdditionalRecipients"]
                                   and r["NotifyOutboundSpam"] and r["NotifyOutboundSpamRecipients"])]
    expected = "Default-beleid: BccSuspiciousOutboundMail = True en NotifyOutboundSpam = True, beide met ontvangers"
    if bad or not rows:
        return failed("Beheerders worden niet (volledig) gewaarschuwd bij uitgaande spam", expected=expected, actual=rows,
                      evidence={"policies": rows})
    return passed("Beheerders krijgen melding van uitgaande spam", expected=expected, actual=rows, evidence={"policies": rows})


@check("2.1.7")
def anti_phishing(raw):
    keys = ["Enabled", "PhishThresholdLevel", "EnableMailboxIntelligence", "EnableMailboxIntelligenceProtection",
            "EnableSpoofIntelligence", "EnableTargetedUserProtection", "EnableOrganizationDomainsProtection"]
    rows = [{"Identity": p.get("Identity"), **{k: p.get(k) for k in keys}} for p in raw.list("exo.antiPhishPolicies")]

    def ok(r):
        return (r["Enabled"] is not False and (r["PhishThresholdLevel"] or 0) >= 3 and r["EnableMailboxIntelligence"]
                and r["EnableMailboxIntelligenceProtection"] and r["EnableSpoofIntelligence"]
                and r["EnableTargetedUserProtection"] and r["EnableOrganizationDomainsProtection"])
    good = [r["Identity"] for r in rows if ok(r)]
    expected = "Anti-phishingbeleid met drempel >= 3, mailbox intelligence, spoof intelligence en impersonatiebescherming"
    if good:
        return passed(f"Anti-phishingbeleid correct: {', '.join(good)}", expected=expected, actual=rows, evidence={"policies": rows})
    return failed("Geen anti-phishingbeleid met de vereiste instellingen", expected=expected, actual=rows, evidence={"policies": rows})


def _connection_filter(raw):
    pols = raw.list("exo.hostedConnectionFilterPolicy")
    return next((p for p in pols if p.get("Identity") == "Default"), pols[0] if pols else {})


@check("2.1.12")
def connection_ip_allowlist(raw):
    p = _connection_filter(raw)
    ips = p.get("IPAllowList") or []
    ev = {"Identity": p.get("Identity"), "IPAllowList": ips}
    if ips:
        return failed(f"IP-allowlist bevat {len(ips)} item(s)", expected="IPAllowList leeg", actual=ips, evidence=ev)
    return passed("IP-allowlist is leeg", expected="IPAllowList leeg", actual=[], evidence=ev)


@check("2.1.13")
def connection_safe_list(raw):
    p = _connection_filter(raw)
    val = p.get("EnableSafeList")
    ev = {"Identity": p.get("Identity"), "EnableSafeList": val}
    if val is False:
        return passed("Safe list staat uit", expected="EnableSafeList = False", actual=val, evidence=ev)
    return failed("Safe list staat aan", expected="EnableSafeList = False", actual=val, evidence=ev)


@check("2.1.14")
def inbound_allowed_domains(raw):
    rows = [{"Identity": p.get("Identity"), "AllowedSenderDomains": p.get("AllowedSenderDomains") or []}
            for p in raw.list("exo.hostedContentFilterPolicies")]
    bad = [r for r in rows if r["AllowedSenderDomains"]]
    expected = "AllowedSenderDomains leeg in alle inkomende antispambeleidsregels"
    if bad:
        return failed(f"Toegestane domeinen in {len(bad)} beleid(sregel)s", expected=expected, actual=bad, evidence={"policies": rows})
    return passed("Geen toegestane domeinen in antispambeleid", expected=expected, actual=rows, evidence={"policies": rows})


@check("2.1.15")
def outbound_limits(raw):
    from ..params import param
    limits = param("outbound_limits")
    keys = list(limits) + ["ActionWhenThresholdReached"]
    rows = [{"Identity": p.get("Identity"), **{k: p.get(k) for k in keys}}
            for p in _policies(raw, "exo.hostedOutboundSpamFilterPolicies", True)]
    # 0 = geen eigen limiet (Microsoft-servicelimiet), dus niet strenger dan de CIS-waarde
    bad = [r for r in rows if not all(0 < (r[k] or 0) <= mx for k, mx in limits.items())
           or r["ActionWhenThresholdReached"] != "BlockUser"]
    expected = ", ".join(f"{k} <= {v}" for k, v in limits.items()) + ", ActionWhenThresholdReached = BlockUser"
    if bad or not rows:
        return failed("Limieten voor uitgaande mail niet (volledig) ingesteld", expected=expected, actual=rows, evidence={"policies": rows})
    return passed("Limieten voor uitgaande mail zijn ingesteld", expected=expected, actual=rows, evidence={"policies": rows})


@check("2.4.4")
def teams_zap(raw):
    pol = raw.get("exo.teamsProtectionPolicy") or {}
    if isinstance(pol, list):
        pol = pol[0] if pol else {}
    zap = pol.get("ZapEnabled")
    try:
        rules = raw.list("exo.teamsProtectionPolicyRule")
    except MissingDataset:
        rules = None  # oudere run zonder deze dataset
    keys = ("ExceptIfSentTo", "ExceptIfSentToMemberOf", "ExceptIfRecipientDomainIs")
    exceptions = {k: [x for r in (rules or []) for x in (r.get(k) or []) if x] for k in keys}
    exceptions = {k: v for k, v in exceptions.items() if v}
    ev = {"ZapEnabled": zap, "exceptions": exceptions if rules is not None else "niet opgehaald"}
    expected = "ZapEnabled = True; uitzonderingen (ExceptIf*) alleen als die gerechtvaardigd zijn"
    if zap is not True:
        return failed("Zero-hour auto purge voor Teams staat uit", expected=expected, actual=ev, evidence=ev)
    if exceptions:
        n = sum(len(v) for v in exceptions.values())
        return passed(f"Zero-hour auto purge voor Teams staat aan, met {n} uitzondering(en): beoordeel of die gerechtvaardigd zijn",
                      expected=expected, actual=ev, evidence=ev)
    note = "" if rules is not None else " (uitzonderingen niet opgehaald in deze run)"
    return passed(f"Zero-hour auto purge voor Teams staat aan zonder uitzonderingen{note}", expected=expected, actual=ev, evidence=ev)

@check("2.1.11")
def comprehensive_attachment_filter(raw):
    from ..params import param
    required = {t.lower() for t in param("blocked_attachment_types")}
    rows = []
    for p in _policies(raw, "exo.malwareFilterPolicies", True):
        have = {str(t).lower() for t in (p.get("FileTypes") or [])}
        rows.append({"Identity": p.get("Identity"), "EnableFileFilter": p.get("EnableFileFilter"),
                     "missing": sorted(required - have), "count": len(have)})
    bad = [r for r in rows if not r["EnableFileFilter"] or r["missing"]]
    expected = f"Bijlagefilter aan met alle {len(required)} typen uit catalog/parameters.yaml"
    if bad or not rows:
        n = max((len(r["missing"]) for r in rows), default=len(required))
        return failed(f"{n} bijlagetype(n) uit de CIS-lijst ontbreken", expected=expected, actual=rows, evidence={"policies": rows})
    return passed("Alle bijlagetypen uit de CIS-lijst worden geblokkeerd", expected=expected, actual=[r["count"] for r in rows],
                  evidence={"policies": rows})


@check("2.4.2")
def priority_accounts_strict(raw):
    rules = raw.get("exo.presetPolicyRules") or {}
    vips = sorted({(u.get("UserPrincipalName") or "").lower() for u in raw.list("exo.priorityAccounts")} - {""})

    def strict(lst):
        return [r for r in (lst or []) if "strict" in (r.get("Identity") or r.get("Name") or "").lower()
                and (r.get("State") or "Enabled") == "Enabled"]
    eop, atp = strict(rules.get("eop")), strict(rules.get("atp"))
    ev = {"priorityAccounts": vips, "strictEop": eop, "strictAtp": atp}
    expected = "Strikt preset-beleid (EOP en Defender) ingeschakeld voor alle prioriteitsaccounts"
    if not vips:
        return failed("Geen prioriteitsaccounts aangewezen", expected=expected, actual=ev, evidence=ev)
    if not eop or not atp:
        return failed("Strikt preset-beleid staat niet (volledig) aan", expected=expected, actual=ev, evidence=ev)
    covered = {str(x).lower() for r in eop + atp for x in (r.get("SentTo") or [])}
    groups = [g for r in eop + atp for g in (r.get("SentToMemberOf") or [])]
    missing = [v for v in vips if v not in covered]
    if missing and not groups:
        return failed(f"{len(missing)} prioriteitsaccount(s) vallen niet onder het strikte beleid", expected=expected,
                      actual=missing, evidence=ev)
    note = " (deels via groepen; controleer het groepslidmaatschap)" if missing else ""
    return passed(f"Strikt beleid geldt voor de {len(vips)} prioriteitsaccounts{note}", expected=expected, actual=ev, evidence=ev)


@check("2.4.1")
def priority_account_protection(raw):
    t = raw.get("exo.emailTenantSettings") or {}
    if isinstance(t, list):
        t = t[0] if t else {}
    enabled = t.get("EnablePriorityAccountProtection")
    vips = [u.get("UserPrincipalName") for u in raw.list("exo.priorityAccounts")]
    ev = {"EnablePriorityAccountProtection": enabled, "priorityAccounts": vips}
    expected = "EnablePriorityAccountProtection = True en minimaal één account getagd als prioriteitsaccount"
    note = " Controleer de alertbeleidsregels voor prioriteitsaccounts handmatig (zie instructie)."
    if enabled is not True:
        return failed("Bescherming van prioriteitsaccounts staat uit", expected=expected, actual=ev, evidence=ev)
    if not vips:
        return failed("Bescherming staat aan, maar er zijn geen prioriteitsaccounts getagd", expected=expected,
                      actual=ev, evidence=ev)
    return passed(f"Bescherming staat aan voor {len(vips)} prioriteitsaccount(s).{note}", expected=expected,
                  actual=ev, evidence=ev)
