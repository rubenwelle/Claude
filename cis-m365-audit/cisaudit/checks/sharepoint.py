from ..model import MANUAL, CheckResult, failed, passed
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
    # CIS: SharingCapability = Disabled, OF SharingDomainRestrictionMode = AllowList met domeinen in SharingAllowedDomainList
    cap, _ = _spo_value(raw, "sharingCapability", "SharingCapability")
    mode, src = _spo_value(raw, "sharingDomainRestrictionMode", "SharingDomainRestrictionMode")
    allowed, _ = _spo_value(raw, "sharingAllowedDomainList", "SharingAllowedDomainList")
    allowed_list = [d for d in (allowed.split() if isinstance(allowed, str) else (allowed or [])) if d]
    ev = {"sharingCapability": cap, "sharingDomainRestrictionMode": mode, "sharingAllowedDomainList": allowed_list, "bron": src}
    expected = "SharingCapability = Disabled, of SharingDomainRestrictionMode = AllowList met toegestane domeinen"
    if (cap or "").lower() == "disabled":
        return passed("Extern delen staat uit", expected=expected, actual=ev, evidence=ev)
    if (mode or "").lower() == "allowlist" and allowed_list:
        return passed(f"Extern delen beperkt tot {len(allowed_list)} toegestane domein(en); controleer of die vertrouwd zijn",
                      expected=expected, actual=ev, evidence=ev)
    return failed(f"Extern delen niet beperkt tot toegestane domeinen (modus {mode})", expected=expected, actual=ev, evidence=ev)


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
    return _spo(raw, {"DefaultSharingLinkType": labelled("Direct of Internal", lambda v: v in ("Direct", "Internal"))},
                "Standaard deellink is 'specifieke personen' of 'alleen de organisatie'",
                "Standaard deellink is 'iedereen met de link'")


@check("7.2.8")
def sharing_security_group(raw):
    # CIS: SharingCapability = Disabled is altijd compliant; anders moet WhoCanShareAuthenticatedGuestAllowList
    # minstens één beveiligingsgroep-GUID bevatten
    t = raw.get("spo.tenant")
    if isinstance(t, list):
        t = t[0] if t else {}
    cap = t.get("SharingCapability")
    expected = "SharingCapability = Disabled, of WhoCanShareAuthenticatedGuestAllowList bevat minstens één beveiligingsgroep"
    if str(cap).lower() == "disabled":
        return passed("Extern delen staat uit", expected=expected, actual={"SharingCapability": cap}, evidence={"SharingCapability": cap})
    if "WhoCanShareAuthenticatedGuestAllowList" not in t:
        return CheckResult(MANUAL, "WhoCanShareAuthenticatedGuestAllowList niet opgehaald (collector ouder dan 0.5.0); "
                           "controleer handmatig", expected=expected,
                           evidence={"SharingCapability": cap, "WhoCanShareAllowListInTenant": t.get("WhoCanShareAllowListInTenant")})
    groups = [g for g in (t.get("WhoCanShareAuthenticatedGuestAllowList") or []) if str(g).strip()]
    if isinstance(t.get("WhoCanShareAuthenticatedGuestAllowList"), str):
        groups = [t["WhoCanShareAuthenticatedGuestAllowList"]] if t["WhoCanShareAuthenticatedGuestAllowList"].strip() else []
    ev = {"SharingCapability": cap, "WhoCanShareAuthenticatedGuestAllowList": groups}
    if groups:
        return passed(f"Extern delen is beperkt tot {len(groups)} beveiligingsgroep(en)", expected=expected, actual=ev, evidence=ev)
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

