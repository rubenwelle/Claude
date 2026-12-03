from ..model import failed, passed
from . import check, setting_check


def _as_list(v):
    # PowerShell schrijft een array met één element als losse string
    if v is None:
        return []
    return [v] if isinstance(v, str) else list(v)


@check("6.1.1")
def audit_not_disabled(raw):
    val = raw.get("exo.organizationConfig").get("AuditDisabled")
    ev = {"AuditDisabled": val}
    if val is False:
        return passed("Mailbox-auditing staat organisatiebreed aan", expected="AuditDisabled = False", actual=val, evidence=ev)
    return failed("Mailbox-auditing is organisatiebreed uitgeschakeld", expected="AuditDisabled = False", actual=val, evidence=ev)


@check("6.2.1")
def mail_forwarding_blocked(raw):
    # Stap 1: transportregels met RedirectMessageTo naar een extern domein. Stap 2: AutoForwardingMode = Off in elk
    # uitgaand antispambeleid.
    own = {(d.get("id") or "").lower() for d in raw.list("graph.domains") if d.get("isVerified")}
    pols = [{"Identity": p.get("Identity"), "AutoForwardingMode": p.get("AutoForwardingMode")}
            for p in raw.list("exo.hostedOutboundSpamFilterPolicies")]
    bad_pols = [p for p in pols if p["AutoForwardingMode"] != "Off"]
    rules = []
    for r in raw.list("exo.transportRules"):
        targets = [str(x) for x in _as_list(r.get("RedirectMessageTo")) if x]
        external = [t for t in targets if "@" in t and t.rsplit("@", 1)[1].lower() not in own]
        if external:
            rules.append({"Name": r.get("Name"), "State": r.get("State"), "externalRedirect": external})
    ev = {"outboundSpamPolicies": pols, "redirectTransportRules": rules}
    expected = "Geen transportregels die naar externe adressen omleiden en AutoForwardingMode = Off in alle uitgaande antispambeleidsregels"
    problems = []
    if bad_pols:
        problems.append(f"automatisch doorsturen niet uit in {len(bad_pols)} beleid(sregel)s")
    if rules:
        problems.append(f"{len(rules)} transportregel(s) leiden om naar een extern adres")
    if problems:
        return failed("; ".join(problems).capitalize(), expected=expected, actual={"policies": bad_pols, "rules": rules},
                      evidence=ev)
    return passed("Doorsturen naar extern is geblokkeerd", expected=expected, actual=pols, evidence=ev)


@check("6.5.1")
def exo_modern_auth(raw):
    val = raw.get("exo.organizationConfig").get("OAuth2ClientProfileEnabled")
    ev = {"OAuth2ClientProfileEnabled": val}
    if val is True:
        return passed("Moderne authenticatie staat aan", expected="OAuth2ClientProfileEnabled = True", actual=val, evidence=ev)
    return failed("Moderne authenticatie staat uit", expected="OAuth2ClientProfileEnabled = True", actual=val, evidence=ev)


def _owa_default(raw):
    pols = raw.list("exo.owaMailboxPolicies")
    return [p for p in pols if p.get("IsDefault") or p.get("Identity") == "OwaMailboxPolicy-Default"] or pols


@check("6.5.3")
def owa_storage_providers(raw):
    # CIS toetst het standaard OWA-beleid (OwaMailboxPolicy-Default)
    pols = [{"Identity": p.get("Identity"), "AdditionalStorageProvidersAvailable": p.get("AdditionalStorageProvidersAvailable")}
            for p in _owa_default(raw)]
    bad = [p for p in pols if p["AdditionalStorageProvidersAvailable"] is not False]
    expected = "AdditionalStorageProvidersAvailable = False in OwaMailboxPolicy-Default"
    if bad:
        return failed(f"Externe opslag toegestaan in het standaard OWA-beleid", expected=expected, actual=bad,
                      evidence={"policies": pols})
    return passed("Externe opslagproviders zijn uitgeschakeld", expected=expected, actual=pols, evidence={"policies": pols})


@check("6.3.2")
def owa_personal_accounts(raw):
    fields = ("PersonalAccountsEnabled", "PersonalAccountCalendarsEnabled")
    pols = [{"Identity": p.get("Identity"), **{f: p.get(f) for f in fields}} for p in _owa_default(raw)]
    bad = [p for p in pols if any(p[f] is not False for f in fields)]
    expected = "PersonalAccountsEnabled = False en PersonalAccountCalendarsEnabled = False in OwaMailboxPolicy-Default"
    if bad:
        return failed(f"Persoonlijke accounts/agenda's toegestaan in het standaard OWA-beleid", expected=expected,
                      actual=bad, evidence={"policies": pols})
    return passed("Persoonlijke accounts en agenda's zijn uitgeschakeld", expected=expected, actual=pols,
                  evidence={"policies": pols})


@check("6.1.3")
def audit_bypass(raw):
    rows = [{"Name": r.get("Name") or r.get("Identity"), "AuditBypassEnabled": r.get("AuditBypassEnabled")}
            for r in raw.list("exo.mailboxAuditBypass")]
    bad = [r["Name"] for r in rows if r["AuditBypassEnabled"]]
    expected = "Geen accounts of mailboxen met AuditBypassEnabled = True"
    if bad:
        return failed(f"{len(bad)} account(s) uitgezonderd van mailbox-auditing", expected=expected, actual=bad, evidence={"bypass": bad})
    return passed("Geen uitzonderingen op mailbox-auditing", expected=expected, actual=[], evidence={"bypass": []})


@check("6.2.2")
def transport_rule_domain_whitelist(raw):
    # CIS: regels met SetSCL = -1 mogen geen domeinen in SenderDomainIs hebben (ongeacht de status van de regel)
    rules = [{"Name": r.get("Name"), "State": r.get("State"), "SetSCL": r.get("SetSCL"), "SenderDomainIs": r.get("SenderDomainIs")}
             for r in raw.list("exo.transportRules")
             if str(r.get("SetSCL")) == "-1" and [x for x in _as_list(r.get("SenderDomainIs")) if x]]
    expected = "Geen transportregels met SetSCL -1 en een SenderDomainIs-domein"
    if rules:
        return failed(f"{len(rules)} transportregel(s) zetten domeinen op een allowlist", expected=expected, actual=rules,
                      evidence={"rules": rules})
    return passed("Geen transportregels die domeinen op een allowlist zetten", expected=expected, actual=[], evidence={"rules": []})


@check("6.2.3")
def external_sender_tag(raw):
    rows = raw.list("exo.externalInOutlook")
    data = [{"Identity": r.get("Identity"), "Enabled": r.get("Enabled"), "AllowList": [x for x in _as_list(r.get("AllowList")) if x]}
            for r in rows]
    expected = "Get-ExternalInOutlook: Enabled = True; AllowList alleen adressen die de organisatie heeft toegestaan"
    off = [r for r in data if r["Enabled"] is not True]
    if off or not data:
        return failed("Externe afzenders worden niet gemarkeerd", expected=expected, actual=data, evidence={"settings": data})
    allow = [x for r in data for x in r["AllowList"]]
    note = f"; AllowList bevat {len(allow)} adres(sen): controleer of die toegestaan zijn" if allow else ""
    return passed(f"Externe afzenders worden gemarkeerd{note}", expected=expected, actual=data, evidence={"settings": data})


ADDIN_ROLES = {"My Custom Apps", "My Marketplace Apps", "My ReadWriteMailbox Apps"}


@check("6.3.1")
def outlook_addins(raw):
    # CIS toetst alleen het standaard roltoewijzingsbeleid (IsDefault)
    rows = []
    for p in raw.list("exo.roleAssignmentPolicies"):
        roles = {str(r) for r in _as_list(p.get("AssignedRoles"))}
        rows.append({"Identity": p.get("Identity"), "IsDefault": p.get("IsDefault"), "addinRoles": sorted(roles & ADDIN_ROLES)})
    default = next((r for r in rows if r["IsDefault"]), None)
    expected = "Standaard roltoewijzingsbeleid zonder My Custom Apps, My Marketplace Apps en My ReadWriteMailbox Apps"
    if default is None:
        return failed("Standaard roltoewijzingsbeleid niet gevonden", expected=expected, actual=rows, evidence={"policies": rows})
    if default["addinRoles"]:
        return failed(f"Standaardbeleid '{default['Identity']}' staat invoegtoepassingen toe ({', '.join(default['addinRoles'])})",
                      expected=expected, actual=default, evidence={"policies": rows})
    return passed("Gebruikers kunnen geen Outlook-invoegtoepassingen installeren (standaardbeleid)", expected=expected,
                  actual=default, evidence={"policies": rows})


@check("6.5.2")
def mailtips(raw):
    # CIS: drie MailTips-instellingen aan; MailTipsLargeAudienceThreshold op een 'acceptabele waarde' (standaard 25),
    # die waarde is aan de organisatie en wordt alleen gerapporteerd
    res = setting_check(raw, "exo.organizationConfig",
                        {"MailTipsAllTipsEnabled": True, "MailTipsExternalRecipientsTipsEnabled": True,
                         "MailTipsGroupMetricsEnabled": True},
                        "MailTips staan aan", "MailTips niet volledig ingeschakeld")
    org = raw.get("exo.organizationConfig")
    org = org[0] if isinstance(org, list) and org else org
    res.evidence["MailTipsLargeAudienceThreshold"] = (org or {}).get("MailTipsLargeAudienceThreshold")
    return res


@check("6.5.4")
def smtp_auth_disabled(raw):
    return setting_check(raw, "exo.transportConfig", {"SmtpClientAuthenticationDisabled": True},
                         "SMTP AUTH is organisatiebreed uitgeschakeld", "SMTP AUTH staat aan")


@check("6.5.5")
def direct_send_rejected(raw):
    return setting_check(raw, "exo.organizationConfig", {"RejectDirectSend": True},
                         "Direct Send wordt geweigerd", "Direct Send wordt niet geweigerd")


@check("6.1.2")
def mailbox_audit_actions(raw):
    from ..params import param
    required = {k: set(v) for k, v in param("mailbox_audit_actions").items()}
    mbx = raw.list("exo.mailboxAudit")
    bad = []
    for m in mbx:
        missing = {k: sorted(req - set(m.get(k) or [])) for k, req in required.items()}
        missing = {k: v for k, v in missing.items() if v}
        if missing or m.get("AuditEnabled") is False:
            bad.append({"mailbox": m.get("UserPrincipalName"), "AuditEnabled": m.get("AuditEnabled"), "missing": missing})
    expected = "AuditEnabled en alle vereiste auditacties (catalog/parameters.yaml) op elke gebruikersmailbox"
    ev = {"mailboxes": len(mbx), "nonCompliant": bad[:200], "nonCompliantCount": len(bad)}
    if bad:
        return failed(f"{len(bad)} van {len(mbx)} mailboxen missen auditacties", expected=expected, actual=bad[:20], evidence=ev)
    return passed(f"Auditacties volledig op alle {len(mbx)} mailboxen", expected=expected, actual=[], evidence=ev)
