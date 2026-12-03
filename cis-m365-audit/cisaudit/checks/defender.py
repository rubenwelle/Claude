import re

from ..model import MANUAL, CheckResult, failed, not_applicable, passed
from ..rawdata import MissingDataset
from . import check, mail_domains, setting_check


@check("2.1.2")
def common_attachment_filter(raw):
    # CIS: alleen het Default-beleid; EnableFileFilter = True en FileTypes bevat minimaal de 53 standaardtypen
    from ..params import param
    pols = _policies(raw, "exo.malwareFilterPolicies", True)
    p = next((x for x in pols if x.get("Identity") == "Default"), pols[0] if pols else None)
    expected = "Default-beleid: EnableFileFilter = True en FileTypes bevat de 53 standaardtypen (CIS Default Value)"
    if p is None:
        return failed("Default anti-malwarebeleid niet gevonden", expected=expected, actual=None)
    required = {t.lower() for t in param("common_attachment_types")}
    have = {str(t).lower() for t in _as_list(p.get("FileTypes"))}
    missing = sorted(required - have)
    ev = {"Identity": p.get("Identity"), "EnableFileFilter": p.get("EnableFileFilter"), "fileTypeCount": len(have),
          "missing": missing}
    if p.get("EnableFileFilter") is not True:
        return failed("Bijlagefilter staat uit in het Default-beleid", expected=expected, actual=ev, evidence=ev)
    if missing:
        return failed(f"{len(missing)} standaardtype(n) ontbreken in het Default-beleid: {', '.join(missing)}",
                      expected=expected, actual=ev, evidence=ev)
    return passed("Bijlagefilter staat aan in het Default-beleid met alle 53 standaardtypen", expected=expected,
                  actual=ev, evidence=ev)


@check("2.1.9")
def dkim_enabled(raw):
    # CIS: per geaccepteerd domein (zonder *.onmicrosoft.com) Enabled = True en Status = Valid
    domains = mail_domains(raw)
    if not domains:
        return not_applicable("Geen eigen maildomeinen")
    cfg = {(c.get("Domain") or c.get("Name") or "").lower(): c for c in raw.list("exo.dkimSigningConfig")}
    rows = []
    for d in domains:
        c = cfg.get(d) or {}
        status = c.get("Status", "niet opgehaald") if c else "Not Configured"
        ok = c.get("Enabled") is True and status in ("Valid", "niet opgehaald")
        rows.append({"domain": d, "enabled": bool(c.get("Enabled")), "status": status, "ok": ok})
    bad = [r["domain"] for r in rows if not r["ok"]]
    expected = "DKIM: Enabled = True en Status = Valid voor ieder maildomein"
    if bad:
        return failed(f"DKIM niet (geldig) ingeschakeld voor: {', '.join(bad)}", expected=expected, actual=rows,
                      evidence={"domains": rows})
    note = " (Status niet opgehaald in deze run)" if any(r["status"] == "niet opgehaald" for r in rows) else ""
    return passed(f"DKIM ingeschakeld en geldig voor alle {len(domains)} maildomeinen{note}", expected=expected,
                  actual=rows, evidence={"domains": rows})


def _dns(raw):
    return {k.lower(): v for k, v in (raw.get("dns.records") or {}).items()}


def _as_list(v):
    # PowerShell schrijft een array met één element als losse string
    if v is None:
        return []
    return [v] if isinstance(v, str) else list(v)


def _spf_record(txts):
    recs = [t for t in _as_list(txts) if t.lower().startswith("v=spf1")]
    return recs


def _spf_ending_ok(record):
    terms = record.split()
    return bool(terms) and terms[-1].lower() in ("-all", "~all")


@check("2.1.8")
def spf_published(raw):
    # CIS: geldig v=spf1-record dat eindigt op -all of ~all; bij redirect= telt het doelrecord.
    # Welke include-domeinen erin staan, toetst CIS niet.
    domains = mail_domains(raw)
    if not domains:
        return not_applicable("Geen eigen maildomeinen")
    dns = _dns(raw)
    rows = []
    for d in domains:
        e = dns.get(d) or {}
        recs = _spf_record(e.get("txt"))
        ok, reason = False, ""
        if len(recs) != 1:
            reason = "geen SPF-record" if not recs else f"{len(recs)} SPF-records"
        elif _spf_ending_ok(recs[0]):
            ok = True
        elif "redirect=" in recs[0].lower():
            target = (e.get("spfRedirect") or {})
            trecs = _spf_record(target.get("txt"))
            if not target:
                reason = "redirect-doel niet opgehaald"
            elif len(trecs) == 1 and _spf_ending_ok(trecs[0]):
                ok = True
            else:
                reason = f"redirect-doel {target.get('domain')} eindigt niet op -all/~all"
        else:
            reason = "eindigt niet op -all of ~all"
        rows.append({"domain": d, "spf": recs, "ok": ok, "reason": reason})
    bad = [f"{r['domain']} ({r['reason']})" for r in rows if not r["ok"]]
    expected = "Per maildomein één SPF-record (v=spf1) dat eindigt op -all of ~all (bij redirect=: het doelrecord)"
    if bad:
        return failed(f"SPF ontbreekt of is onjuist voor: {', '.join(bad)}", expected=expected, actual=rows,
                      evidence={"domains": rows})
    return passed("SPF correct gepubliceerd voor alle maildomeinen", expected=expected, actual=rows,
                  evidence={"domains": rows})



def _dmarc_tags(record):
    tags = {}
    for part in (record or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k.strip():
            tags[k.strip().lower()] = v.strip()
    return tags


def _dmarc_valid(recs):
    """Eén record met v=DMARC1 en een p=-tag, anders None."""
    recs = [t for t in _as_list(recs) if t.replace(" ", "").lower().startswith("v=dmarc1")]
    if len(recs) != 1:
        return None
    tags = _dmarc_tags(recs[0])
    return tags if "p" in tags else None


def dmarc_domains(raw):
    """CIS 2.1.10: eigen maildomeinen plus het initiële *.onmicrosoft.com-domein (niet *.mail.onmicrosoft.com)."""
    out = set(mail_domains(raw))
    for d in raw.list("graph.domains"):
        name = (d.get("id") or "").lower()
        if d.get("isInitial") and not name.endswith(".mail.onmicrosoft.com"):
            out.add(name)
    return sorted(out)


@check("2.1.10")
def dmarc_published(raw):
    domains = dmarc_domains(raw)
    if not domains:
        return not_applicable("Geen maildomeinen")
    dns = _dns(raw)
    rows, not_collected = [], []
    for d in domains:
        if d not in dns:
            not_collected.append(d)
            continue
        e = dns[d]
        tags, source, policy = _dmarc_valid(e.get("dmarc")), d, None
        if tags is not None:
            policy = tags.get("p", "").lower()
        else:
            # RFC 7489 6.6.3: subdomein zonder geldig record valt terug op het organisatiedomein (sp=, anders p=)
            org = e.get("orgDomain")
            otags = _dmarc_valid(e.get("orgDmarc")) if org else None
            if otags is not None:
                tags, source = otags, org
                policy = (otags.get("sp") or otags.get("p") or "").lower()
        parked = [t.strip().lower() for t in _as_list(e.get("txt")) if t.lower().startswith("v=spf1")] == ["v=spf1 -all"]
        problems = []
        if tags is None:
            problems.append("geen geldig DMARC-record")
        elif parked:
            if policy != "reject":
                problems.append(f"geparkeerd domein vereist p=reject (nu {policy})")
        else:
            if policy not in ("quarantine", "reject"):
                problems.append(f"p={policy or '?'}")
            if tags.get("pct") not in (None, "100"):
                problems.append(f"pct={tags.get('pct')}")
            if not tags.get("rua"):
                problems.append("geen rua")
            if not tags.get("ruf"):
                problems.append("geen ruf")
        rows.append({"domain": d, "recordFrom": source, "policy": policy, "parked": parked,
                     "problems": problems, "ok": not problems})
    bad = [f"{r['domain']} ({', '.join(r['problems'])})" for r in rows if not r["ok"]]
    expected = ("Per domein (incl. het initiële *.onmicrosoft.com-domein) v=DMARC1 met p=quarantine of p=reject, "
                "pct=100 of geen pct, rua en ruf ingevuld; geparkeerd domein (SPF 'v=spf1 -all'): p=reject")
    ev = {"domains": rows, "notCollected": not_collected}
    if bad:
        return failed(f"DMARC voldoet niet voor: {'; '.join(bad)}", expected=expected, actual=rows, evidence=ev)
    if not_collected:
        return CheckResult(MANUAL, f"DMARC in orde voor de opgehaalde domeinen; niet opgehaald: {', '.join(not_collected)} "
                           "(draai de collector 0.5.0 of nieuwer, of controleer handmatig)", expected=expected,
                           actual=rows, evidence=ev)
    return passed("DMARC correct gepubliceerd voor alle domeinen", expected=expected, actual=rows, evidence=ev)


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
    """CIS: het Safe Attachments-beleid met de hoogste prioriteit moet Enable = True, Action = Block en
    QuarantineTag = AdminOnlyAccessPolicy hebben. Volgorde: Strict preset, Standard preset, aangepaste beleidsregels
    (op Priority van Get-SafeAttachmentRule), en als laatste het ingebouwde beleid."""
    pols = raw.list("exo.safeAttachmentPolicies")
    rows = [{"Name": p.get("Name") or p.get("Identity"), "Enable": p.get("Enable"), "Action": p.get("Action"),
             "QuarantineTag": p.get("QuarantineTag", "niet opgehaald")} for p in pols]
    by_name = {r["Name"]: r for r in rows}
    try:
        presets = (raw.get("exo.presetPolicyRules") or {}).get("atp") or []
    except MissingDataset:
        presets = []  # preset-regels niet opgehaald: dan alleen aangepaste en ingebouwde beleidsregels
    try:
        rules = raw.list("exo.safeAttachmentRules")
    except MissingDataset:
        rules = None
    order = []
    for preset in ("Strict Preset Security Policy", "Standard Preset Security Policy"):
        on = any((r.get("Identity") or r.get("Name")) == preset and (r.get("State") or "Enabled") == "Enabled" for r in presets)
        pol = next((r for n, r in by_name.items() if n and n.startswith(preset)), None)
        if on and pol:
            order.append(pol)
    for r in sorted((r for r in (rules or []) if (r.get("State") or "Enabled") == "Enabled"),
                    key=lambda r: int(r.get("Priority") or 0)):
        if r.get("SafeAttachmentPolicy") in by_name:
            order.append(by_name[r.get("SafeAttachmentPolicy")])
    builtin = next((r for n, r in by_name.items() if n and "built-in" in n.lower()), None)
    if builtin:
        order.append(builtin)
    expected = "Hoogste-prioriteit Safe Attachments-beleid: Enable = True, Action = Block, QuarantineTag = AdminOnlyAccessPolicy"
    ev = {"policies": rows, "evaluationOrder": [o["Name"] for o in order],
          "customRules": rules if rules is not None else "niet opgehaald"}
    if not order:
        return failed("Geen actief Safe Attachments-beleid gevonden", expected=expected, actual=rows, evidence=ev)
    top = order[0]
    ok = top["Enable"] is True and top["Action"] == "Block" and top["QuarantineTag"] in ("AdminOnlyAccessPolicy", "niet opgehaald")
    note = " (aangepaste regels niet opgehaald; prioriteit niet volledig te bepalen)" if rules is None else ""
    if ok:
        return passed(f"Hoogste-prioriteit beleid '{top['Name']}' voldoet{note}", expected=expected, actual=top, evidence=ev)
    return failed(f"Hoogste-prioriteit beleid '{top['Name']}' voldoet niet{note}", expected=expected, actual=top, evidence=ev)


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


ANTIPHISH_WANT = {
    "Enabled": True, "EnableTargetedUserProtection": True, "EnableOrganizationDomainsProtection": True,
    "EnableMailboxIntelligence": True, "EnableMailboxIntelligenceProtection": True, "EnableSpoofIntelligence": True,
    "TargetedUserProtectionAction": "Quarantine", "TargetedDomainProtectionAction": "Quarantine",
    "MailboxIntelligenceProtectionAction": "Quarantine", "EnableFirstContactSafetyTips": True,
    "EnableSimilarUsersSafetyTips": True, "EnableSimilarDomainsSafetyTips": True,
    "EnableUnusualCharactersSafetyTips": True, "HonorDmarcPolicy": True,
}


@check("2.1.7")
def anti_phishing(raw):
    try:
        rules = raw.list("exo.antiPhishRules")
    except MissingDataset:
        rules = None
    rows = []
    for p in raw.list("exo.antiPhishPolicies"):
        name = p.get("Identity") or p.get("Name")
        targeted = [u for u in _as_list(p.get("TargetedUsersToProtect")) if u]
        wrong = {k: p.get(k, "niet opgehaald") for k, v in ANTIPHISH_WANT.items() if p.get(k) != v}
        if (p.get("PhishThresholdLevel") or 0) < 3:
            wrong["PhishThresholdLevel"] = p.get("PhishThresholdLevel")
        if not targeted:
            wrong["TargetedUsersToProtect"] = "leeg"
        elif len(targeted) > 350:
            wrong["TargetedUsersToProtect"] = f"{len(targeted)} (max 350)"
        rule = next((r for r in (rules or []) if r.get("AntiPhishPolicy") == name), None)
        if p.get("IsDefault"):
            scope = "standaardbeleid (geldt voor de hele organisatie)"
        elif rules is None:
            scope = "regel niet opgehaald"
        elif not rule:
            wrong["regel"] = "geen AntiPhishRule"
            scope = None
        else:
            if rule.get("State") != "Enabled":
                wrong["regel.State"] = rule.get("State")
            if not (_as_list(rule.get("SentToMemberOf")) or _as_list(rule.get("RecipientDomainIs"))):
                wrong["regel.bereik"] = "geen SentToMemberOf of RecipientDomainIs"
            scope = {"SentToMemberOf": _as_list(rule.get("SentToMemberOf")),
                     "RecipientDomainIs": _as_list(rule.get("RecipientDomainIs"))}
        rows.append({"policy": name, "afwijkingen": wrong, "targetedUsers": len(targeted), "bereik": scope})
    good = [r for r in rows if not r["afwijkingen"]]
    expected = ("Anti-phishingbeleid met alle CIS-waarden (drempel >= 3, impersonatie- en mailbox-intelligence-acties "
                "Quarantine, alle safety tips aan, HonorDmarcPolicy, TargetedUsersToProtect gevuld) en een "
                "ingeschakelde regel die het grootste deel van de organisatie dekt")
    if good:
        names = ", ".join(r["policy"] for r in good)
        return passed(f"Anti-phishingbeleid voldoet: {names}; controleer of het bereik het grootste deel van de organisatie dekt",
                      expected=expected, actual=good, evidence={"policies": rows})
    return failed("Geen anti-phishingbeleid dat aan alle CIS-waarden voldoet", expected=expected, actual=rows,
                  evidence={"policies": rows})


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
    keys = list(limits) + ["ActionWhenThresholdReached", "NotifyOutboundSpamRecipients"]
    rows = [{"Identity": p.get("Identity"), **{k: p.get(k) for k in keys}}
            for p in _policies(raw, "exo.hostedOutboundSpamFilterPolicies", True)]
    # CIS: 0 is de servicestandaard en telt niet als compliant
    bad = [r for r in rows if not all(0 < (r[k] or 0) <= mx for k, mx in limits.items())
           or r["ActionWhenThresholdReached"] != "BlockUser" or not _as_list(r["NotifyOutboundSpamRecipients"])]
    expected = (", ".join(f"{k} <= {v} (niet 0)" for k, v in limits.items()) +
                ", ActionWhenThresholdReached = BlockUser, NotifyOutboundSpamRecipients bevat een gemonitorde mailbox")
    if bad or not rows:
        return failed("Limieten voor uitgaande mail niet (volledig) ingesteld", expected=expected, actual=rows, evidence={"policies": rows})
    return passed("Limieten voor uitgaande mail zijn ingesteld; controleer dat de meldingsmailbox gemonitord wordt",
                  expected=expected, actual=rows, evidence={"policies": rows})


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
    """CIS-script: beleid met meer dan 120 FileTypes, minder dan [int](N * 0.1) ontbrekend uit de CIS-lijst,
    regel met State = Enabled en EnableFileFilter = True."""
    from ..params import param
    ref = [t.lower() for t in param("comprehensive_attachment_types")]
    fail_threshold = round(len(ref) * 0.1)  # PowerShell [int] rondt af (bankiersafronding, net als round())
    try:
        rules = raw.list("exo.malwareFilterRules")
    except MissingDataset:
        rules = None
    rows = []
    for p in raw.list("exo.malwareFilterPolicies"):
        have = {str(t).lower() for t in _as_list(p.get("FileTypes"))}
        if len(have) <= 120:
            continue
        name = p.get("Identity") or p.get("Name")
        rule = next((r for r in (rules or []) if r.get("MalwareFilterPolicy") == name), None)
        state = (rule or {}).get("State") if rules is not None else "niet opgehaald"
        missing = [t for t in ref if t not in have]
        ok = len(missing) < fail_threshold and state in ("Enabled", "niet opgehaald") and p.get("EnableFileFilter") is True
        rows.append({"policy": name, "ok": ok, "EnableFileFilter": p.get("EnableFileFilter"), "ruleState": state,
                     "extensionCount": len(have), "missingCount": len(missing), "missing": missing})
    expected = (f"Beleid met > 120 typen, minder dan {fail_threshold} van de {len(ref)} CIS-typen ontbrekend, "
                "ingeschakelde regel en EnableFileFilter = True")
    if not rows:
        return failed("Geen uitgebreid beleid gevonden (geen beleid met meer dan 120 bijlagetypen)", expected=expected,
                      actual=[], evidence={"policies": []})
    good = [r for r in rows if r["ok"]]
    if good:
        r = good[0]
        return passed(f"Beleid '{r['policy']}' blokkeert {len(ref) - r['missingCount']} van {len(ref)} CIS-typen; "
                      "beoordeel of de ontbrekende typen gedocumenteerde uitzonderingen zijn", expected=expected,
                      actual=good, evidence={"policies": rows})
    return failed("Geen uitgebreid beleid dat aan de CIS-voorwaarden voldoet", expected=expected, actual=rows,
                  evidence={"policies": rows})


@check("2.4.2")
def priority_accounts_strict(raw):
    # CIS: EOP- en ATP-regel 'Strict Preset Security Policy' bestaan, State = Enabled en
    # SentTo, SentToMemberOf of RecipientDomainIs is gevuld
    rules = raw.get("exo.presetPolicyRules") or {}

    def check_rule(lst):
        r = next((r for r in (lst or []) if (r.get("Identity") or r.get("Name")) == "Strict Preset Security Policy"), None)
        if r is None:
            return None, "regel bestaat niet"
        targets = {k: _as_list(r.get(k)) for k in ("SentTo", "SentToMemberOf", "RecipientDomainIs")}
        if (r.get("State") or "Enabled") != "Enabled":
            return targets, f"State = {r.get('State')}"
        if not any(targets.values()):
            return targets, "geen ontvangers (SentTo, SentToMemberOf, RecipientDomainIs leeg)"
        return targets, None
    eop_t, eop_err = check_rule(rules.get("eop"))
    atp_t, atp_err = check_rule(rules.get("atp"))
    ev = {"eop": {"targets": eop_t, "probleem": eop_err}, "atp": {"targets": atp_t, "probleem": atp_err}}
    expected = "EOP- en ATP-regel 'Strict Preset Security Policy': State = Enabled met minstens één ontvanger (prioriteitsaccounts)"
    problems = [f"{n}: {e}" for n, e in (("EOP", eop_err), ("ATP", atp_err)) if e]
    if problems:
        return failed("Strikt preset-beleid voldoet niet (" + "; ".join(problems) + ")", expected=expected, actual=ev, evidence=ev)
    return passed("Strikt preset-beleid staat aan voor de opgegeven prioriteitsaccounts/-groepen", expected=expected, actual=ev, evidence=ev)


def _alert_ok(a):
    problems = []
    if str(a.get("Severity")) != "High":
        problems.append(f"Severity = {a.get('Severity')}")
    if not re.search(r"Mail\.Direction\s*-eq\s*'Inbound'", str(a.get("Filter") or ""), re.I):
        problems.append("Filter niet Mail.Direction -eq 'Inbound'")
    if not any("priority account" in str(t).lower() for t in _as_list(a.get("RecipientTags"))):
        problems.append("RecipientTags zonder Priority account")
    if a.get("NotificationEnabled") is not True:
        problems.append("NotificationEnabled uit")
    if not [u for u in _as_list(a.get("NotifyUser")) if "@" in str(u)]:
        problems.append("geen NotifyUser")
    if a.get("Disabled") is not False:
        problems.append("Disabled")
    return problems


@check("2.4.1")
def priority_account_protection(raw):
    t = raw.get("exo.emailTenantSettings") or {}
    if isinstance(t, list):
        t = t[0] if t else {}
    enabled = t.get("EnablePriorityAccountProtection")
    expected = ("EnablePriorityAccountProtection = True en een geslaagd waarschuwingsbeleid voor prioriteitsaccounts voor "
                "ThreatType Phish en voor Malware (Severity High, inkomend, melding aan, NotifyUser, niet uitgeschakeld)")
    try:
        alerts = raw.list("ipps.protectionAlerts")
    except MissingDataset as e:
        if enabled is not True:
            return failed("Bescherming van prioriteitsaccounts staat uit", expected=expected,
                          actual={"EnablePriorityAccountProtection": enabled}, evidence={"EnablePriorityAccountProtection": enabled})
        return CheckResult(MANUAL, "Bescherming staat aan; het waarschuwingsbeleid is niet opgehaald (collector ouder dan 0.5.0 "
                           f"of geen toegang: {e.reason}). Controleer het handmatig.", expected=expected)
    rows = [{"Name": a.get("Name"), "ThreatType": a.get("ThreatType"), "problemen": _alert_ok(a)} for a in alerts]
    phish = [r["Name"] for r in rows if str(r["ThreatType"]).lower() == "phish" and not r["problemen"]]
    malware = [r["Name"] for r in rows if str(r["ThreatType"]).lower() == "malware" and not r["problemen"]]
    ev = {"EnablePriorityAccountProtection": enabled, "alertPolicies": rows}
    problems = []
    if enabled is not True:
        problems.append("bescherming van prioriteitsaccounts staat uit")
    if not phish:
        problems.append("geen geslaagd phishing-waarschuwingsbeleid")
    if not malware:
        problems.append("geen geslaagd malware-waarschuwingsbeleid")
    if problems:
        return failed("; ".join(problems).capitalize(), expected=expected, actual=ev, evidence=ev)
    return passed(f"Bescherming aan; waarschuwingen: {', '.join(phish + malware)}", expected=expected, actual=ev, evidence=ev)