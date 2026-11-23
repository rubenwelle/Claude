from ..model import failed, passed
from . import check, labelled, setting_check

RESTRICTED = {"disabled", "existingexternalusersharingonly", "externalusersharingonly"}


@check("7.2.1")
def spo_modern_auth(raw):
    val = raw.get("graph.sharepointSettings").get("isLegacyAuthProtocolsEnabled")
    ev = {"isLegacyAuthProtocolsEnabled": val}
    if val is False:
        return passed("Legacy authenticatie voor SharePoint staat uit", expected="isLegacyAuthProtocolsEnabled = false", actual=val, evidence=ev)
    return failed("Legacy authenticatie voor SharePoint staat aan", expected="isLegacyAuthProtocolsEnabled = false", actual=val, evidence=ev)


@check("7.2.3")
def spo_external_sharing(raw):
    val = raw.get("graph.sharepointSettings").get("sharingCapability")
    ev = {"sharingCapability": val}
    expected = "sharingCapability = externalUserSharingOnly, existingExternalUserSharingOnly of disabled"
    if (val or "").lower() in RESTRICTED:
        return passed(f"Extern delen is beperkt ({val})", expected=expected, actual=val, evidence=ev)
    return failed(f"Extern delen staat te ruim ingesteld ({val})", expected=expected, actual=val, evidence=ev)


@check("7.2.6")
def spo_domain_allowlist(raw):
    s = raw.get("graph.sharepointSettings")
    mode = s.get("sharingDomainRestrictionMode")
    ev = {"sharingDomainRestrictionMode": mode, "sharingAllowedDomainList": s.get("sharingAllowedDomainList"),
          "sharingBlockedDomainList": s.get("sharingBlockedDomainList")}
    expected = "sharingDomainRestrictionMode = allowList"
    if (mode or "").lower() == "allowlist":
        return passed("Extern delen beperkt tot een lijst met toegestane domeinen", expected=expected, actual=mode, evidence=ev)
    return failed(f"Geen domein-allowlist voor extern delen ({mode})", expected=expected, actual=mode, evidence=ev)


@check("7.2.5")
def guests_cannot_reshare(raw):
    val = raw.get("graph.sharepointSettings").get("isResharingByExternalUsersEnabled")
    ev = {"isResharingByExternalUsersEnabled": val}
    expected = "isResharingByExternalUsersEnabled = false"
    if val is False:
        return passed("Gasten kunnen geen items van anderen delen", expected=expected, actual=val, evidence=ev)
    return failed("Gasten kunnen items van anderen verder delen", expected=expected, actual=val, evidence=ev)
