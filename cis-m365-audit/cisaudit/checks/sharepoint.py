from ..model import failed, passed
from ..rawdata import MissingDataset
from . import check, labelled, setting_check

RESTRICTED = {"disabled", "existingexternalusersharingonly", "externalusersharingonly"}


def _spo_value(raw, graph_key, spo_key, spo_map=lambda v: v):
    """Waarde uit Graph (admin/sharepoint/settings); ontbreekt die (interactief: scope niet gevraagd), dan uit
    Get-SPOTenant / Get-PnPTenant. Retourneert (waarde, bron)."""
    try:
        return raw.get("graph.sharepointSettings").get(graph_key), f"graph: {graph_key}"
    except MissingDataset as graph_err:
        try:
            t = raw.get("spo.tenant")
        except MissingDataset:
            raise graph_err
        if isinstance(t, list):
            t = t[0] if t else {}
        if spo_key not in t:
            raise graph_err
        return spo_map(t.get(spo_key)), f"spo.tenant: {spo_key}"


@check("7.2.1")
def spo_modern_auth(raw):
    val, src = _spo_value(raw, "isLegacyAuthProtocolsEnabled", "LegacyAuthProtocolsEnabled")
    ev = {"isLegacyAuthProtocolsEnabled": val, "bron": src}
    if val is False:
        return passed("Legacy authenticatie voor SharePoint staat uit", expected="isLegacyAuthProtocolsEnabled = false", actual=val, evidence=ev)
    return failed("Legacy authenticatie voor SharePoint staat aan", expected="isLegacyAuthProtocolsEnabled = false", actual=val, evidence=ev)


@check("7.2.3")
def spo_external_sharing(raw):
    val, src = _spo_value(raw, "sharingCapability", "SharingCapability")
    ev = {"sharingCapability": val, "bron": src}
    expected = "sharingCapability = externalUserSharingOnly, existingExternalUserSharingOnly of disabled"
    if (val or "").lower() in RESTRICTED:
        return passed(f"Extern delen is beperkt ({val})", expected=expected, actual=val, evidence=ev)
    return failed(f"Extern delen staat te ruim ingesteld ({val})", expected=expected, actual=val, evidence=ev)


@check("7.2.6")
def spo_domain_allowlist(raw):
    mode, src = _spo_value(raw, "sharingDomainRestrictionMode", "SharingDomainRestrictionMode")
    allowed, _ = _spo_value(raw, "sharingAllowedDomainList", "SharingAllowedDomainList")
    blocked, _ = _spo_value(raw, "sharingBlockedDomainList", "SharingBlockedDomainList")
    ev = {"sharingDomainRestrictionMode": mode, "sharingAllowedDomainList": allowed,
          "sharingBlockedDomainList": blocked, "bron": src}
    expected = "sharingDomainRestrictionMode = allowList"
    if (mode or "").lower() == "allowlist":
        return passed("Extern delen beperkt tot een lijst met toegestane domeinen", expected=expected, actual=mode, evidence=ev)
    return failed(f"Geen domein-allowlist voor extern delen ({mode})", expected=expected, actual=mode, evidence=ev)


@check("7.2.5")
def guests_cannot_reshare(raw):
    # Get-SPOTenant kent de omgekeerde vlag: PreventExternalUsersFromResharing = True betekent niet verder delen
    val, src = _spo_value(raw, "isResharingByExternalUsersEnabled", "PreventExternalUsersFromResharing",
                          lambda v: None if v is None else not v)
    ev = {"isResharingByExternalUsersEnabled": val, "bron": src}
    expected = "isResharingByExternalUsersEnabled = false"
    if val is False:
        return passed("Gasten kunnen geen items van anderen delen", expected=expected, actual=val, evidence=ev)
    return failed("Gasten kunnen items van anderen verder delen", expected=expected, actual=val, evidence=ev)


# ------------------------------------------------------------- SharePoint Online (PnP, spo.tenant / spo.sites)
from ..params import param as _param


def _spo(raw, settings, ok, bad):
    return setting_check(raw, "spo.tenant", settings, ok, bad)


@check("7.2.2")
def spo_b2b_integration(raw):
    return _spo(raw, {"EnableAzureADB2BIntegration": True}, "Integratie met Entra B2B staat aan", "Integratie met Entra B2B staat uit")


@check("7.2.4")
def onedrive_sharing(raw):
    return _spo(raw, {"OneDriveSharingCapability": "Disabled"}, "Extern delen vanuit OneDrive staat uit",
                "Extern delen vanuit OneDrive is mogelijk")


@check("7.2.7")
def default_link_type(raw):
    return _spo(raw, {"DefaultSharingLinkType": "Direct"}, "Standaard deellink is 'specifieke personen'",
                "Standaard deellink is ruimer dan 'specifieke personen'")


@check("7.2.8")
def sharing_security_group(raw):
    t = raw.get("spo.tenant")
    groups = [g for g in (t.get("GuestSharingGroupAllowListInTenantByPrincipalIdentity") or []) if g]
    legacy = t.get("WhoCanShareAllowListInTenant")
    ev = {"GuestSharingGroupAllowListInTenantByPrincipalIdentity": groups, "WhoCanShareAllowListInTenant": legacy}
    expected = "Extern delen beperkt tot specifieke beveiligingsgroepen"
    if groups or (legacy and str(legacy).strip() not in ("", "None")):
        return passed("Extern delen is beperkt tot beveiligingsgroepen", expected=expected, actual=ev, evidence=ev)
    return failed("Extern delen is niet beperkt tot beveiligingsgroepen", expected=expected, actual=ev, evidence=ev)


@check("7.2.9")
def guest_expiration(raw):
    mx = _param("guest_expiration_max_days")
    return _spo(raw, {"ExternalUserExpirationRequired": True,
                      "ExternalUserExpireInDays": labelled(f"<= {mx}", lambda v: v is not None and 0 < int(v) <= mx)},
                "Gasttoegang verloopt automatisch", "Gasttoegang verloopt niet (tijdig)")


@check("7.2.10")
def email_attestation(raw):
    mx = _param("email_attestation_max_days")
    return _spo(raw, {"EmailAttestationRequired": True,
                      "EmailAttestationReAuthDays": labelled(f"<= {mx}", lambda v: v is not None and 0 < int(v) <= mx)},
                "Herverificatie van gasten met code is ingesteld", "Herverificatie van gasten is niet (streng genoeg) ingesteld")


@check("7.2.11")
def default_link_permission(raw):
    return _spo(raw, {"DefaultLinkPermission": "View"}, "Standaardrecht van deellinks is 'Weergeven'",
                "Standaardrecht van deellinks is 'Bewerken'")


@check("7.3.1")
def infected_file_download(raw):
    return _spo(raw, {"DisallowInfectedFileDownload": True}, "Downloaden van geïnfecteerde bestanden is geblokkeerd",
                "Geïnfecteerde bestanden kunnen gedownload worden")


def _sites(raw, personal):
    rows = []
    for s in raw.list("spo.sites"):
        is_personal = "-my.sharepoint.com/personal/" in (s.get("Url") or "").lower() or (s.get("Template") or "").upper().startswith("SPSPERS")
        if is_personal == personal:
            rows.append(s)
    return rows


def _script_check(raw, personal, label):
    sites = _sites(raw, personal)
    allowed = [s.get("Url") for s in sites if str(s.get("DenyAddAndCustomizePages")).lower() == "disabled"]
    ev = {"sites": len(sites), "customScriptAllowed": allowed[:200], "count": len(allowed)}
    expected = f"DenyAddAndCustomizePages = Enabled op alle {label}"
    if allowed:
        return failed(f"Aangepaste scripts toegestaan op {len(allowed)} van {len(sites)} {label}", expected=expected,
                      actual=allowed[:20], evidence=ev)
    return passed(f"Aangepaste scripts geblokkeerd op alle {len(sites)} {label}", expected=expected, actual=[], evidence=ev)


@check("7.3.3")
def custom_script_personal(raw):
    return _script_check(raw, True, "persoonlijke sites")


@check("7.3.4")
def custom_script_sites(raw):
    return _script_check(raw, False, "sitecollecties")
