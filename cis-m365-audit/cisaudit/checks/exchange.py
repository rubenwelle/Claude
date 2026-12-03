from ..model import failed, passed
from . import check, labelled, setting_check


@check("6.1.1")
def audit_not_disabled(raw):
    val = raw.get("exo.organizationConfig").get("AuditDisabled")
    ev = {"AuditDisabled": val}
    if val is False:
        return passed("Mailbox-auditing staat organisatiebreed aan", expected="AuditDisabled = False", actual=val, evidence=ev)
    return failed("Mailbox-auditing is organisatiebreed uitgeschakeld", expected="AuditDisabled = False", actual=val, evidence=ev)


@check("6.2.1")
def mail_forwarding_blocked(raw):
    pols = [{"Identity": p.get("Identity"), "AutoForwardingMode": p.get("AutoForwardingMode")}
            for p in raw.list("exo.hostedOutboundSpamFilterPolicies")]
    bad_pols = [p for p in pols if p["AutoForwardingMode"] != "Off"]
    rules = [{"Name": r.get("Name"), "State": r.get("State"), "RedirectMessageTo": r.get("RedirectMessageTo")}
             for r in raw.list("exo.transportRules")
             if r.get("RedirectMessageTo") and (r.get("State") or "Enabled") == "Enabled"]
    ev = {"outboundSpamPolicies": pols, "redirectTransportRules": rules}
    expected = "AutoForwardingMode = Off in alle uitgaande spambeleidsregels en geen redirect-transportregels"
    problems = []
    if bad_pols:
        problems.append(f"automatisch doorsturen toegestaan in {len(bad_pols)} beleid(sregel)s")
    if rules:
        problems.append(f"{len(rules)} transportregel(s) met redirect")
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
    rules = [{"Name": r.get("Name"), "SetSCL": r.get("SetSCL"), "SenderDomainIs": r.get("SenderDomainIs")}
             for r in raw.list("exo.transportRules")
             if str(r.get("SetSCL")) == "-1" and r.get("SenderDomainIs") and (r.get("State") or "Enabled") == "Enabled"]
    expected = "Geen ingeschakelde transportregels met SetSCL -1 op basis van afzenderdomein"
    if rules:
        return failed(f"{len(rules)} transportregel(s) zetten domeinen op een allowlist", expected=expected, actual=rules,
                      evidence={"rules": rules})
    return passed("Geen transportregels die domeinen op een allowlist zetten", expected=expected, actual=[], evidence={"rules": []})


@check("6.2.3")
def external_sender_tag(raw):
    return setting_check(raw, "exo.externalInOutlook", {"Enabled": True},
                         "Externe afzenders worden gemarkeerd", "Externe afzenders worden niet gemarkeerd")


ADDIN_ROLES = {"My Custom Apps", "My Marketplace Apps", "My ReadWriteMailbox Apps"}


@check("6.3.1")
def outlook_addins(raw):
    rows = []
    for p in raw.list("exo.roleAssignmentPolicies"):
        roles = {str(r) for r in (p.get("AssignedRoles") or [])}
        rows.append({"Identity": p.get("Identity"), "IsDefault": p.get("IsDefault"), "addinRoles": sorted(roles & ADDIN_ROLES)})
    bad = [r for r in rows if r["addinRoles"]]
    expected = "Geen roltoewijzingsbeleid met My Custom Apps, My Marketplace Apps of My ReadWriteMailbox Apps"
    if bad:
        return failed(f"Gebruikers kunnen invoegtoepassingen installeren via {len(bad)} beleid(sregel)s", expected=expected,
                      actual=bad, evidence={"policies": rows})
    return passed("Gebruikers kunnen geen Outlook-invoegtoepassingen installeren", expected=expected, actual=rows,
                  evidence={"policies": rows})


@check("6.5.2")
def mailtips(raw):
    return setting_check(raw, "exo.organizationConfig",
                         {"MailTipsAllTipsEnabled": True, "MailTipsExternalRecipientsTipsEnabled": True,
                          "MailTipsGroupMetricsEnabled": True,
                          "MailTipsLargeAudienceThreshold": labelled("<= 25", lambda v: v is not None and 0 < int(v) <= 25)},
                         "MailTips staan aan", "MailTips niet volledig ingeschakeld")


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
