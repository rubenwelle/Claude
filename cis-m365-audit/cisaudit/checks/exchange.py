from ..model import failed, passed
from . import check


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


@check("6.5.3")
def owa_storage_providers(raw):
    pols = [{"Identity": p.get("Identity"), "AdditionalStorageProvidersAvailable": p.get("AdditionalStorageProvidersAvailable")}
            for p in raw.list("exo.owaMailboxPolicies")]
    bad = [p for p in pols if p["AdditionalStorageProvidersAvailable"] is not False]
    expected = "AdditionalStorageProvidersAvailable = False in alle OWA-beleidsregels"
    if bad:
        return failed(f"Externe opslag toegestaan in {len(bad)} OWA-beleid(sregel)s", expected=expected, actual=bad,
                      evidence={"policies": pols})
    return passed("Externe opslagproviders zijn uitgeschakeld", expected=expected, actual=pols, evidence={"policies": pols})


@check("6.3.2")
def owa_personal_accounts(raw):
    fields = ("PersonalAccountsEnabled", "PersonalAccountCalendarsEnabled")
    pols = [{"Identity": p.get("Identity"), **{f: p.get(f) for f in fields}} for p in raw.list("exo.owaMailboxPolicies")]
    bad = [p for p in pols if any(p[f] is not False for f in fields)]
    expected = "PersonalAccountsEnabled = False en PersonalAccountCalendarsEnabled = False in alle OWA-beleidsregels"
    if bad:
        return failed(f"Persoonlijke accounts/agenda's toegestaan in {len(bad)} OWA-beleid(sregel)s", expected=expected,
                      actual=bad, evidence={"policies": pols})
    return passed("Persoonlijke accounts en agenda's zijn uitgeschakeld", expected=expected, actual=pols,
                  evidence={"policies": pols})
