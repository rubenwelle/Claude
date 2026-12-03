"""Conceptrapport als platte tekst: één blok per hoofdstuk met alleen de afwijkingen.

Opbouw per hoofdstuk (zoals de handmatige opzet die het team gebruikt):

    <nr> <HOOFDSTUK>

    Beschrijving:
    <inleiding van maximaal twee zinnen>

    CIS x.x.x <titel>          (één regel per afwijking)

    Risico:
    <feitelijke waarnemingen uit de opgehaalde gegevens> <gevolg>

    Aanbeveling:
    <wat er aangepast moet worden>

Alleen controls die niet voldoen komen erin: het oordeel van de auditor ('Voldoet niet' of 'Deels') gaat voor,
zonder oordeel telt de automatische uitkomst 'Voldoet niet'. Handmatige controls, niet-opgehaalde gegevens en
fouten zijn geen bevinding, tenzij de auditor ze als 'Voldoet niet' of 'Deels' heeft beoordeeld; dan wordt de
vaste feitelijke zin van die control gebruikt. De toelichting van de auditor is een werknotitie en komt nooit
in het rapport.

De waarnemingen worden per control opgebouwd uit de opgehaalde waarden (aantallen, namen, instellingen). Kan een
waarde niet worden gelezen, dan wordt een vaste feitelijke zin gebruikt die bij de afwijking hoort.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from .review import merged_findings

MONTHS = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober",
          "november", "december"]
NUMBERS = {1: "één", 2: "twee", 3: "drie", 4: "vier", 5: "vijf", 6: "zes", 7: "zeven", 8: "acht", 9: "negen",
           10: "tien", 11: "elf", 12: "twaalf"}


# ----------------------------------------------------------------------------------------------- hulpfuncties
def _key(cid: str):
    return tuple(int(p) for p in cid.split("."))


def _num(n) -> str:
    return NUMBERS.get(n, str(n)) if isinstance(n, int) else str(n)


def _Num(n) -> str:
    """Getal aan het begin van een zin."""
    s = _num(n)
    return "Eén" if s == "één" else s[0].upper() + s[1:]


def _join(items) -> str:
    items = [str(i) for i in items if i not in (None, "")]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " en " + items[-1]


def _names(items, limit=5) -> str:
    items = [str(i) for i in items if i]
    if len(items) > limit:
        return ", ".join(items[:limit]) + f" en {len(items) - limit} andere"
    return _join(items)


def _of(f):
    """'x van y' uit de samenvatting van de check."""
    m = re.search(r"(\d+) van (\d+)", f.get("summary") or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def _list(f):
    a = f.get("actual")
    return a if isinstance(a, list) else None


def _dict(f):
    a = f.get("actual")
    return a if isinstance(a, dict) else {}


def _after_colon(f):
    s = f.get("summary") or ""
    return s.split(":", 1)[1].strip() if ":" in s else None


def _quote(v) -> str:
    return f"'{v}'"


# ----------------------------------------------------------------------------------------------- per control
# fact:   vaste feitelijke zin (gebruikt als detail() niets oplevert)
# detail: functie(finding) -> zin met de opgehaalde waarden, of None
# advice: korte aanbeveling

def _d_1_1_1(f):
    rows = _list(f)
    if rows:
        users = sorted({r.get("user") for r in rows if r.get("user")})
        n, u = len(rows), len(users)
        return (f"Er {'is' if n == 1 else 'zijn'} {_num(n)} beheerroltoewijzing{'' if n == 1 else 'en'} aan "
                f"{_num(u)} account{'' if u == 1 else 's'} die vanuit de on-premises Active Directory "
                f"{'wordt' if u == 1 else 'worden'} gesynchroniseerd.")


def _d_1_1_3(f):
    n = f.get("actual")
    if isinstance(n, int):
        return f"Er {'is' if n == 1 else 'zijn'} {_num(n)} Global Administrator{'' if n == 1 else 's'}."


def _d_1_1_4(f):
    rows = _list(f)
    if rows:
        return f"{_Num(len(rows))} beheeraccount{'' if len(rows) == 1 else 's'} {'heeft' if len(rows) == 1 else 'hebben'} een productiviteitslicentie."


def _d_1_2_1(f):
    rows = _list(f)
    if rows:
        return f"Er {'is' if len(rows) == 1 else 'zijn'} {_num(len(rows))} openbare groep{'' if len(rows) == 1 else 'en'}."


def _d_1_2_2(f):
    xy = _of(f)
    if xy:
        return f"{_Num(xy[0])} van de {_num(xy[1])} gedeelde mailboxen {'kan' if xy[0] == 1 else 'kunnen'} zich aanmelden."


def _d_1_3_1(f):
    rows = _list(f)
    if rows:
        parts = [f"{r.get('domain')} ({r.get('passwordValidityPeriodInDays')} dagen)" for r in rows]
        return f"Wachtwoorden verlopen op {_join(parts)}."


def _d_1_3_2(f):
    s = f.get("summary") or ""
    m = re.search(r"langer dan 3 uur \(([^)]+)\)", s)
    if m:
        return f"De time-out voor inactieve sessies is ingesteld op {m.group(1)}."
    if "maar geen" in s:
        return ("Er is een time-out voor inactieve sessies ingesteld, maar geen Conditional Access-beleid dat deze "
                "afdwingt voor browsers.")


def _d_2_1_2(f):
    m = re.match(r"(\d+) standaardtype", f.get("summary") or "")
    if m:
        return f"In het standaard anti-malwarebeleid ontbreken {m.group(1)} gangbare gevaarlijke bijlagetypen."


ANTIPHISH_NL = {
    "Enabled": "het beleid uitstaat",
    "PhishThresholdLevel": "de phishingdrempel op {v} staat",
    "EnableTargetedUserProtection": "bescherming tegen imitatie van gebruikers uitstaat",
    "TargetedUsersToProtect": "er geen te beschermen gebruikers zijn opgegeven",
    "EnableOrganizationDomainsProtection": "bescherming tegen imitatie van de eigen domeinen uitstaat",
    "EnableMailboxIntelligenceProtection": "bescherming op basis van mailboxintelligentie uitstaat",
    "EnableMailboxIntelligence": "mailboxintelligentie uitstaat",
    "EnableSpoofIntelligence": "spoofintelligentie uitstaat",
    "HonorDmarcPolicy": "het DMARC-beleid van de afzender niet wordt gevolgd",
}


def _d_2_1_7(f):
    rows = _list(f)
    if not rows:
        return "Er is geen anti-phishingbeleid ingericht."
    r = rows[0] if len(rows) == 1 else next((x for x in rows if "Default" in str(x.get("policy"))), rows[0])
    wrong = r.get("afwijkingen") or {}
    parts = [ANTIPHISH_NL[k].format(v=wrong[k]) for k in ANTIPHISH_NL if k in wrong]
    if any(k.endswith("SafetyTips") for k in wrong):
        parts.append("niet alle veiligheidstips aanstaan")
    if any(k.endswith("Action") for k in wrong):
        parts.append("verdachte mail niet in quarantaine wordt geplaatst")
    if parts:
        return f"In het anti-phishingbeleid '{r.get('policy')}' geldt dat {_join(parts[:6])}."


def _d_2_1_9(f):
    rows = _list(f)
    if rows:
        bad = [r.get("domain") for r in rows if not r.get("ok")]
        if bad:
            return f"Voor {_join(bad)} is DKIM niet ingeschakeld."


def _d_2_1_10(f):
    rows = _list(f)
    if rows:
        missing = [r.get("domain") for r in rows if not r.get("ok") and not r.get("policy")]
        weak = [f"{r.get('domain')} (p={r.get('policy')})" for r in rows
                if not r.get("ok") and r.get("policy") in ("none",)]
        other = [r.get("domain") for r in rows if not r.get("ok") and r.get("policy") and r.get("policy") != "none"]
        parts = []
        if missing:
            parts.append(f"voor {_join(missing)} is geen DMARC-record gepubliceerd")
        if weak:
            parts.append(f"het DMARC-beleid van {_join(weak)} onderneemt geen actie")
        if other:
            parts.append(f"het DMARC-record van {_join(other)} mist rapportageadressen")
        if parts:
            s = "; ".join(parts)
            return s[0].upper() + s[1:] + "."


def _d_2_1_8(f):
    rows = _list(f)
    if rows:
        bad = [r.get("domain") for r in rows if not r.get("ok", True)]
        if bad:
            return f"Voor {_join(bad)} ontbreekt een geldig SPF-record."


def _d_2_1_12(f):
    rows = _list(f)
    if rows:
        return f"De IP-allowlist van het verbindingsfilter bevat {len(rows)} {'vermelding' if len(rows) == 1 else 'vermeldingen'}; mail daarvan slaat de spamfiltering over."


def _d_2_1_14(f):
    rows = _list(f)
    if rows:
        doms = sorted({d for r in rows for d in (r.get("AllowedSenderDomains") or [])})
        return f"In het antispambeleid zijn {len(doms)} afzenderdomeinen toegestaan, waarvan mail de spamfiltering overslaat."


def _d_4_2(f):
    rest = _after_colon(f)
    if rest and "inschrijven" in (f.get("summary") or ""):
        plats = [p.strip() for p in rest.split(",")]
        nl = {"android": "Android", "androidforwork": "Android Enterprise", "ios": "iOS", "mac": "macOS",
              "macos": "macOS", "windows": "Windows"}
        return f"Privéapparaten met {_join(nl.get(p.lower(), p) for p in plats)} kunnen zich inschrijven in Intune."


def _d_5_1_2_1(f):
    rows = _list(f)
    if rows:
        return f"Per-gebruiker-MFA staat aan voor {len(rows)} {'gebruiker' if len(rows) == 1 else 'gebruikers'}."


def _d_5_1_4_2(f):
    if isinstance(f.get("actual"), int):
        return f"Gebruikers kunnen maximaal {f['actual']} apparaten registreren."


def _d_5_2_3_4(f):
    xy = _of(f)
    if xy:
        return f"{_Num(xy[0])} van de {_num(xy[1])} gebruikers {'heeft' if xy[0] == 1 else 'hebben'} geen MFA-methode geregistreerd."


def _d_5_2_3_5(f):
    rest = _after_colon(f)
    if rest:
        nl = {"sms": "sms", "voice": "spraakoproep"}
        return f"De zwakke MFA-methode{'n' if ',' in rest else ''} {_join(nl.get(x.strip(), x.strip()) for x in rest.split(','))} {'zijn' if ',' in rest else 'is'} ingeschakeld."


def _d_5_2_3_8(f):
    if f.get("actual") is not None:
        return f"Een account wordt pas na {f['actual']} mislukte aanmeldpogingen vergrendeld."


def _d_5_2_3_9(f):
    if f.get("actual") is not None:
        return f"Een vergrendeld account wordt na {f['actual']} seconden weer vrijgegeven."


def _d_5_2_4_1(f):
    xy = _of(f)
    if xy:
        n = xy[1] - xy[0]
        return f"{_Num(n)} van de {_num(xy[1])} gebruikers {'heeft' if n == 1 else 'hebben'} self-service wachtwoordherstel."


def _d_5_3_3(f):
    rest = _after_colon(f)
    if rest:
        return f"Er zijn geen periodieke toegangsbeoordelingen voor de rollen {_join(r.strip() for r in rest.split(','))}."


def _d_6_1_2(f):
    xy = _of(f)
    if xy:
        return f"Op {_num(xy[0])} van de {_num(xy[1])} gebruikersmailboxen ontbreken vereiste auditacties."


def _d_6_1_3(f):
    rows = _list(f)
    if rows:
        return f"{len(rows)} {'account is' if len(rows) == 1 else 'accounts zijn'} uitgezonderd van mailbox-auditing."


def _d_6_2_1(f):
    a = _dict(f)
    parts = []
    if a.get("policies"):
        parts.append("automatisch doorsturen naar externe adressen is toegestaan")
    rules = a.get("rules") or []
    if rules:
        names = [_quote(r.get("Name")) for r in rules]
        parts.append(f"de transportregel{'s' if len(rules) > 1 else ''} {_join(names)} {'leiden' if len(rules) > 1 else 'leidt'} mail om naar een extern adres")
    if parts:
        s = " en ".join(parts)
        return s[0].upper() + s[1:] + "."


def _d_6_2_2(f):
    rows = _list(f)
    if rows:
        parts = []
        for r in rows:
            doms = r.get("SenderDomainIs") or []
            parts.append(f"{_quote(r.get('Name'))}" + (f" ({_names(doms, 3)})" if doms else ""))
        return (f"De transportregel{'s' if len(rows) > 1 else ''} {_join(parts)} {'laten' if len(rows) > 1 else 'laat'} "
                "mail van specifieke domeinen de spamfiltering overslaan.")


def _d_6_3_1(f):
    a = _dict(f)
    if a.get("addinRoles"):
        return "Gebruikers kunnen zelf Outlook-invoegtoepassingen installeren."


SHARING_NL = {
    "externaluserandguestsharing": "'Iedereen' (ook anonieme links)",
    "externalusersharingonly": "'Nieuwe en bestaande gasten'",
    "existingexternalusersharingonly": "'Alleen bestaande gasten'",
}


def _d_7_2_3(f):
    v = f.get("actual")
    if isinstance(v, str) and v.lower() in SHARING_NL:
        return f"Extern delen in SharePoint staat op {SHARING_NL[v.lower()]}."


def _d_7_2_4(f):
    m = re.search(r"OneDriveSharingCapability = (\w+)", f.get("summary") or "")
    if m and m.group(1).lower() in SHARING_NL:
        return f"Extern delen vanuit OneDrive staat op {SHARING_NL[m.group(1).lower()]}."


def _d_7_2_10(f):
    m = re.search(r"EmailAttestationReAuthDays = (\d+)", f.get("summary") or "")
    if m and "EmailAttestationRequired = False" not in (f.get("summary") or ""):
        return f"Gasten met een verificatiecode hoeven zich pas na {m.group(1)} dagen opnieuw te verifiëren."


def _d_7_2_9(f):
    m = re.search(r"ExternalUserExpireInDays = (\d+)", f.get("summary") or "")
    if m and "ExternalUserExpirationRequired = False" not in (f.get("summary") or ""):
        return f"Gasttoegang verloopt pas na {m.group(1)} dagen."


def _d_8_5_3(f):
    v = f.get("actual")
    nl = {"Everyone": "iedereen, ook anonieme deelnemers,", "EveryoneCompanyIncludingGuests": "ook gasten",
          "EveryoneInCompany": "ook gasten", "OrganizerOnly": None}
    if isinstance(v, str) and nl.get(v):
        return f"In het globale vergaderbeleid kunnen {nl[v]} de lobby overslaan."


C = {
    # 1 Microsoft 365 admin center
    "1.1.1": ("Er zijn beheerrollen toegewezen aan accounts die vanuit de on-premises Active Directory worden gesynchroniseerd.",
              _d_1_1_1, "Gebruik aparte cloud-only accounts voor beheertaken."),
    "1.1.2": ("Er zijn geen twee accounts voor noodtoegang ingericht.", None,
              "Richt twee accounts voor noodtoegang in."),
    "1.1.3": ("Het aantal Global Administrators ligt niet tussen twee en vier.", _d_1_1_3,
              "Zorg voor twee tot vier Global Administrators."),
    "1.1.4": ("Beheeraccounts hebben een productiviteitslicentie.", _d_1_1_4,
              "Geef beheeraccounts geen licentie met productiviteitsapps."),
    "1.2.1": ("Er zijn openbare groepen.", _d_1_2_1, "Beoordeel de openbare groepen en maak niet-goedgekeurde groepen privé."),
    "1.2.2": ("Gedeelde mailboxen kunnen zich aanmelden.", _d_1_2_2, "Blokkeer de aanmelding voor gedeelde mailboxen."),
    "1.3.1": ("Wachtwoorden verlopen periodiek.", _d_1_3_1, "Stel wachtwoorden in op 'nooit verlopen', in combinatie met MFA."),
    "1.3.2": ("Er is geen time-out voor inactieve sessies ingesteld.", _d_1_3_2,
              "Stel een time-out voor inactieve sessies in van maximaal 3 uur."),
    "1.3.3": ("Gebruikers kunnen agenda's extern delen.", None, "Schakel het extern delen van agenda's uit."),
    "1.3.4": ("Gebruikers kunnen zelf apps uit de Office Store installeren en proefversies starten.", None,
              "Beperk het zelf installeren van apps en starten van proefversies."),
    "1.3.5": ("De phishingbescherming voor Microsoft Forms staat uit.", None,
              "Schakel de phishingbescherming voor Microsoft Forms in."),
    "1.3.6": ("Customer Lockbox staat uit.", None, "Schakel Customer Lockbox in."),
    "1.3.7": ("Gebruikers kunnen in Microsoft 365 op het web bestanden openen bij opslagdiensten van derden.", None,
              "Schakel opslag bij derden in Microsoft 365 op het web uit."),
    "1.3.8": ("Sways kunnen buiten de organisatie worden gedeeld.", None, "Schakel extern delen van Sways uit."),
    "1.3.9": ("Alle gebruikers kunnen gedeelde Bookings-pagina's maken.", None,
              "Beperk gedeelde Bookings-pagina's tot geselecteerde gebruikers."),
    # 2 Microsoft 365 Defender
    "2.1.1": ("Er is geen Safe Links-beleid dat links in mail, Teams en Office-apps controleert en doorklikken naar de oorspronkelijke URL blokkeert.",
              None, "Richt een Safe Links-beleid in voor mail, Teams en Office-apps en blokkeer het doorklikken naar de oorspronkelijke URL."),
    "2.1.2": ("Het filter voor gevaarlijke bijlagetypen is niet volledig ingesteld.", _d_2_1_2,
              "Schakel het bijlagefilter in met alle gangbare gevaarlijke bestandstypen."),
    "2.1.3": ("Beheerders krijgen geen melding als interne afzenders malware versturen.", None,
              "Stel meldingen in voor malware van interne afzenders."),
    "2.1.4": ("Er is geen actief Safe Attachments-beleid dat schadelijke bijlagen blokkeert.", None,
              "Richt een Safe Attachments-beleid in dat schadelijke bijlagen blokkeert."),
    "2.1.5": ("Safe Attachments voor SharePoint, OneDrive en Teams staat uit.", None,
              "Schakel Safe Attachments in voor SharePoint, OneDrive en Teams."),
    "2.1.6": ("Beheerders worden niet volledig gewaarschuwd bij verdachte uitgaande mail.", None,
              "Laat beheerders een melding en kopie ontvangen van verdachte uitgaande mail."),
    "2.1.7": ("Het anti-phishingbeleid beschermt niet tegen imitatie van gebruikers en domeinen.", _d_2_1_7,
              "Verhoog de phishingdrempel en schakel bescherming tegen imitatie van gebruikers en domeinen in."),
    "2.1.8": ("Niet alle maildomeinen hebben een geldig SPF-record.", _d_2_1_8, "Publiceer een SPF-record voor alle maildomeinen."),
    "2.1.9": ("DKIM is niet voor alle maildomeinen ingeschakeld.", _d_2_1_9, "Schakel DKIM in voor alle maildomeinen."),
    "2.1.10": ("Niet alle maildomeinen hebben een DMARC-record met een actief beleid.", _d_2_1_10,
               "Publiceer DMARC voor alle maildomeinen, doorgroeiend naar p=quarantine of p=reject."),
    "2.1.11": ("Het anti-malwarebeleid blokkeert een beperkte set bestandstypen.", None,
               "Breid de lijst met geblokkeerde bijlagetypen uit."),
    "2.1.12": ("De IP-allowlist van het verbindingsfilter wordt gebruikt.", _d_2_1_12, "Maak de IP-allowlist leeg."),
    "2.1.13": ("De safe list van het verbindingsfilter staat aan; mail van bronnen op deze lijst slaat de spamfiltering over.",
               None, "Zet de safe list uit."),
    "2.1.14": ("In het antispambeleid zijn afzenderdomeinen toegestaan.", _d_2_1_14,
               "Verwijder de toegestane domeinen uit het antispambeleid."),
    "2.1.15": ("Er zijn geen eigen limieten voor uitgaande mail ingesteld.", None, "Stel limieten in voor uitgaande mail."),
    "2.2.1": ("Het gebruik van de accounts voor noodtoegang wordt niet bewaakt.", None,
              "Stel een melding in bij aanmeldingen met de accounts voor noodtoegang."),
    "2.4.1": ("Er zijn geen prioriteitsaccounts aangewezen of de waarschuwingen daarvoor ontbreken.", None,
              "Wijs prioriteitsaccounts aan en schakel de bijbehorende waarschuwingen in."),
    "2.4.2": ("Het strikte preset-beveiligingsbeleid is niet toegepast op prioriteitsaccounts.", None,
              "Pas het strikte preset-beleid toe op de prioriteitsaccounts."),
    "2.4.3": ("Defender for Cloud Apps is niet ingeschakeld of gekoppeld.", None,
              "Schakel Defender for Cloud Apps in en koppel Microsoft 365."),
    "2.4.4": ("Zero-hour auto purge voor Teams staat uit.", None, "Schakel zero-hour auto purge voor Teams in."),
    "2.4.5": ("Automatisch onderzoek en herstel is niet ingeschakeld.", None, "Schakel automatisch onderzoek en herstel in."),
    # 3 Microsoft Purview
    "3.1.1": ("De auditlog van Microsoft 365 staat uit.", None, "Schakel de auditlog van Microsoft 365 in."),
    "3.2.1": ("Er is geen afgedwongen DLP-beleid.", None, "Richt een actief DLP-beleid in voor mail, SharePoint, OneDrive en Teams."),
    "3.2.2": ("Er is geen afgedwongen DLP-beleid voor Teams.", None, "Neem Teams-chats en -kanalen op in een actief DLP-beleid."),
    "3.2.3": ("Er is geen afgedwongen DLP-beleid voor Copilot.", None, "Richt een actief DLP-beleid in voor Copilot."),
    "3.3.1": ("Er is geen labelbeleid voor gevoeligheidslabels gepubliceerd.", None,
              "Stel gevoeligheidslabels op en publiceer deze via een labelbeleid voor alle gebruikers."),
    # 4 Microsoft Intune
    "4.1": ("Apparaten zonder compliancebeleid worden als compliant beschouwd.", None,
            "Markeer apparaten zonder compliancebeleid als 'Not compliant'."),
    "4.2": ("Privéapparaten kunnen zich inschrijven in Intune.", _d_4_2,
            "Blokkeer de inschrijving van persoonlijke apparaten voor alle platformen, met uitzonderingen alleen via aparte groepen."),
    # 5 Microsoft Entra ID
    "5.1.2.1": ("Per-gebruiker-MFA wordt gebruikt.", _d_5_1_2_1, "Zet per-gebruiker-MFA uit en dwing MFA af via Conditional Access."),
    "5.1.2.2": ("Gebruikers kunnen applicaties registreren.", None, "Sta het registreren van applicaties alleen toe voor beheerders."),
    "5.1.2.3": ("Gebruikers kunnen zelf tenants aanmaken.", None, "Blokkeer het aanmaken van tenants door gebruikers."),
    "5.1.2.4": ("Gebruikers hebben toegang tot het Entra admin center.", None, "Beperk de toegang tot het Entra admin center tot beheerders."),
    "5.1.2.5": ("De optie 'Aangemeld blijven' wordt getoond.", None, "Verberg de optie 'Aangemeld blijven'."),
    "5.1.2.6": ("Gebruikers kunnen hun LinkedIn-account koppelen.", None, "Schakel het koppelen van LinkedIn-accounts uit."),
    "5.1.3.1": ("Gebruikers kunnen beveiligingsgroepen maken.", None, "Sta het maken van beveiligingsgroepen alleen toe voor beheerders."),
    "5.1.3.2": ("Gebruikers hebben toegang tot groepsfuncties in Mijn groepen.", None, "Beperk de toegang tot groepsfuncties in Mijn groepen."),
    "5.1.3.3": ("Groepseigenaren kunnen lidmaatschapsaanvragen beheren in Mijn groepen.", None,
                "Schakel het beheren van lidmaatschapsaanvragen in Mijn groepen uit."),
    "5.1.3.4": ("Gebruikers kunnen Microsoft 365-groepen maken.", None, "Sta het maken van Microsoft 365-groepen alleen toe voor een aangewezen groep."),
    "5.1.4.1": ("Alle gebruikers kunnen apparaten aan Entra ID koppelen.", None, "Beperk het koppelen van apparaten tot een aangewezen groep."),
    "5.1.4.2": ("Het aantal apparaten per gebruiker is niet beperkt tot tien.", _d_5_1_4_2, "Beperk het aantal apparaten per gebruiker tot maximaal tien."),
    "5.1.4.3": ("Global Administrators worden lokale beheerder op gekoppelde apparaten.", None,
                "Voeg Global Administrators niet toe als lokale beheerder bij Entra join."),
    "5.1.4.4": ("Gebruikers die een apparaat koppelen worden daarop lokale beheerder.", None,
                "Beperk lokale beheerrechten bij Entra join tot aangewezen beheerders."),
    "5.1.4.5": ("Windows LAPS is niet ingeschakeld.", None, "Schakel Windows LAPS in."),
    "5.1.4.6": ("Gebruikers kunnen de BitLocker-sleutels van hun apparaten zelf ophalen.", None,
                "Blokkeer het zelf ophalen van BitLocker-sleutels."),
    "5.1.5.1": ("Gebruikers kunnen zelf toestemming geven aan apps.", None, "Sta gebruikerstoestemming voor apps niet toe."),
    "5.1.5.2": ("De admin consent workflow staat uit.", None, "Schakel de admin consent workflow in."),
    "5.1.5.3": ("Het toevoegen van wachtwoorden aan applicaties is niet geblokkeerd.", None, "Blokkeer het toevoegen van wachtwoorden aan applicaties."),
    "5.1.5.4": ("De geldigheid van app-wachtwoorden is niet beperkt tot 180 dagen.", None, "Beperk de geldigheid van app-wachtwoorden tot maximaal 180 dagen."),
    "5.1.5.5": ("Applicaties kunnen zelfgekozen wachtwoorden krijgen.", None, "Sta alleen door het systeem gegenereerde app-wachtwoorden toe."),
    "5.1.5.6": ("De geldigheid van app-certificaten is niet beperkt tot 180 dagen.", None, "Beperk de geldigheid van app-certificaten tot maximaal 180 dagen."),
    "5.1.6.1": ("Gasten kunnen vanuit elk domein worden uitgenodigd.", None, "Sta uitnodigingen alleen toe naar goedgekeurde domeinen."),
    "5.1.6.2": ("Gasten hebben dezelfde of ruimere toegang tot directorygegevens dan nodig.", None,
                "Beperk de toegang van gasten tot hun eigen directorygegevens."),
    "5.1.6.3": ("Iedereen in de organisatie, inclusief gasten, kan gasten uitnodigen.", None,
                "Beperk het uitnodigen van gasten tot de rol Guest Inviter."),
    "5.1.8.1": ("Password hash sync staat uit.", None, "Schakel password hash sync in."),
    "5.2.2.1": ("Er is geen Conditional Access-beleid dat MFA afdwingt voor alle beheerrollen op alle cloud-apps.", None,
                "Dwing MFA af voor alle beheerrollen op alle cloud-apps."),
    "5.2.2.2": ("Er is geen ingeschakeld Conditional Access-beleid dat MFA afdwingt voor alle gebruikers.", None,
                "Dwing MFA af voor alle gebruikers en alle cloud-apps."),
    "5.2.2.3": ("Er is geen ingeschakeld Conditional Access-beleid dat legacy authenticatie blokkeert voor alle cloud-apps.", None,
                "Blokkeer legacy authenticatie voor alle cloud-apps."),
    "5.2.2.4": ("Er is geen beperkte sessieduur en geen niet-persistente browsersessie voor beheerders ingesteld.", None,
                "Stel voor beheerders een aanmeldfrequentie van maximaal 4 uur en een niet-persistente browsersessie in."),
    "5.2.2.5": ("Phishingbestendige MFA is niet verplicht voor beheerders.", None, "Vereis phishingbestendige MFA voor beheerders."),
    "5.2.2.6": ("Er is geen Conditional Access-beleid op gebruikersrisico.", None, "Voeg een Conditional Access-beleid toe op gebruikersrisico."),
    "5.2.2.7": ("Er is geen Conditional Access-beleid op aanmeldrisico.", None, "Voeg een Conditional Access-beleid toe op aanmeldrisico."),
    "5.2.2.8": ("Aanmeldingen met een gemiddeld of hoog risico worden niet geblokkeerd.", None,
                "Blokkeer aanmeldingen met een gemiddeld of hoog risico."),
    "5.2.2.9": ("Er is geen beheerd apparaat vereist voor toegang.", None, "Vereis een beheerd apparaat voor toegang."),
    "5.2.2.10": ("Er is geen beheerd apparaat vereist om beveiligingsgegevens te registreren.", None,
                 "Vereis een beheerd apparaat voor het registreren van beveiligingsgegevens."),
    "5.2.2.11": ("Bij het inschrijven in Intune is geen nieuwe aanmelding vereist.", None,
                 "Vereis bij elke inschrijving in Intune een nieuwe aanmelding."),
    "5.2.2.12": ("De device code flow wordt niet geblokkeerd.", None, "Blokkeer de device code flow."),
    "5.2.2.13": ("Er is geen periodieke herauthenticatie voor alle gebruikers ingesteld.", None,
                 "Stel voor alle gebruikers een aanmeldfrequentie van maximaal 7 dagen in."),
    "5.2.2.14": ("Er zijn geen vertrouwde benoemde locaties gedefinieerd.", None, "Definieer vertrouwde benoemde locaties."),
    "5.2.2.15": ("Toegang vanuit landen waar de organisatie niet actief is wordt niet geblokkeerd.", None,
                 "Blokkeer toegang vanuit landen waar de organisatie niet actief is."),
    "5.2.2.16": ("Token Protection wordt niet afgedwongen.", None, "Dwing Token Protection af voor sessietokens."),
    "5.2.2.17": ("Authentication transfer wordt niet geblokkeerd.", None, "Blokkeer authentication transfer."),
    "5.2.3.1": ("Microsoft Authenticator toont bij een aanmeldverzoek niet de app-naam en locatie.", None,
                "Laat Microsoft Authenticator de app-naam en locatie tonen bij aanmeldverzoeken."),
    "5.2.3.2": ("Er is geen eigen lijst met verboden wachtwoorden.", None, "Stel een eigen lijst met verboden wachtwoorden in."),
    "5.2.3.3": ("Wachtwoordbeveiliging voor de on-premises Active Directory wordt niet afgedwongen.", None,
                "Dwing wachtwoordbeveiliging ook af voor de on-premises Active Directory."),
    "5.2.3.4": ("Niet alle gebruikers hebben een MFA-methode geregistreerd.", _d_5_2_3_4,
                "Laat alle gebruikers een sterke MFA-methode registreren."),
    "5.2.3.5": ("Zwakke MFA-methoden zijn ingeschakeld.", _d_5_2_3_5, "Schakel sms en spraakoproep als MFA-methode uit."),
    "5.2.3.6": ("De systeemvoorkeur voor MFA staat niet aan voor alle gebruikers.", None,
                "Schakel de systeemvoorkeur voor MFA in voor alle gebruikers."),
    "5.2.3.7": ("Eenmalige codes via e-mail zijn ingeschakeld als authenticatiemethode.", None, "Schakel e-mail-OTP uit."),
    "5.2.3.8": ("De vergrendelingsdrempel is hoger dan tien pogingen.", _d_5_2_3_8, "Stel de vergrendelingsdrempel in op maximaal tien pogingen."),
    "5.2.3.9": ("De vergrendelingsduur is korter dan 60 seconden.", _d_5_2_3_9, "Stel de vergrendelingsduur in op minimaal 60 seconden."),
    "5.2.3.10": ("Microsoft Authenticator op companion-apps staat niet uit.", None, "Schakel Authenticator op companion-apps uit."),
    "5.2.4.1": ("Self-service wachtwoordherstel staat niet aan voor alle gebruikers.", _d_5_2_4_1,
                "Zet self-service wachtwoordherstel aan voor alle gebruikers."),
    "5.2.4.2": ("Voor wachtwoordherstel is één verificatiemethode voldoende.", None, "Vereis twee methoden voor wachtwoordherstel."),
    "5.2.4.3": ("Registratie voor wachtwoordherstel is niet verplicht of wordt niet periodiek bevestigd.", None,
                "Maak registratie voor wachtwoordherstel verplicht en laat deze periodiek bevestigen."),
    "5.2.4.4": ("Gebruikers krijgen geen melding als hun wachtwoord wordt hersteld.", None,
                "Stuur gebruikers een melding bij wachtwoordherstel."),
    "5.2.4.5": ("Beheerders krijgen geen melding als een andere beheerder het wachtwoord herstelt.", None,
                "Stuur beheerders een melding als een andere beheerder het wachtwoord herstelt."),
    "5.3.1": ("Bevoorrechte rollen zijn permanent toegewezen in plaats van via activering.", None,
              "Wijs bevoorrechte rollen toe via Privileged Identity Management met activering."),
    "5.3.2": ("Er is geen periodieke toegangsbeoordeling voor gasten.", None, "Richt periodieke toegangsbeoordelingen voor gasten in."),
    "5.3.3": ("Er zijn geen periodieke toegangsbeoordelingen voor bevoorrechte rollen.", _d_5_3_3,
              "Richt periodieke toegangsbeoordelingen voor bevoorrechte rollen in."),
    "5.3.4": ("Het activeren van de rol Global Administrator vereist geen goedkeuring.", None,
              "Vereis goedkeuring voor het activeren van de rol Global Administrator."),
    "5.3.5": ("Het activeren van de rol Privileged Role Administrator vereist geen goedkeuring.", None,
              "Vereis goedkeuring voor het activeren van de rol Privileged Role Administrator."),
    # 6 Exchange Online
    "6.1.1": ("Mailbox-auditing staat organisatiebreed uit.", None, "Schakel mailbox-auditing organisatiebreed in."),
    "6.1.2": ("Op gebruikersmailboxen ontbreken vereiste auditacties.", _d_6_1_2, "Stel voor alle mailboxen de ontbrekende auditacties in."),
    "6.1.3": ("Er zijn accounts uitgezonderd van mailbox-auditing.", _d_6_1_3, "Hef de uitzondering op mailbox-auditing op."),
    "6.2.1": ("Mail kan automatisch naar externe adressen worden doorgestuurd.", _d_6_2_1,
              "Zet automatisch doorsturen naar externe adressen uit en beoordeel transportregels die mail omleiden."),
    "6.2.2": ("Er zijn transportregels die mail van specifieke domeinen de spamfiltering laten overslaan.", _d_6_2_2,
              "Verwijder transportregels die domeinen de spamfiltering laten overslaan."),
    "6.2.3": ("Externe afzenders worden in Outlook niet gemarkeerd.", None, "Markeer externe afzenders in Outlook."),
    "6.3.1": ("Gebruikers kunnen zelf Outlook-invoegtoepassingen installeren.", _d_6_3_1,
              "Schakel het zelf installeren van Outlook-invoegtoepassingen uit."),
    "6.3.2": ("Gebruikers kunnen in Outlook op het web persoonlijke mailaccounts en agenda's toevoegen.", None,
              "Schakel het toevoegen van persoonlijke mailaccounts en agenda's uit."),
    "6.5.1": ("Moderne authenticatie voor Exchange Online staat uit.", None, "Schakel moderne authenticatie voor Exchange Online in."),
    "6.5.2": ("MailTips staan niet volledig aan.", None, "Zet alle MailTips aan."),
    "6.5.3": ("Gebruikers kunnen in Outlook op het web externe opslag koppelen.", None,
              "Schakel externe opslagproviders in Outlook op het web uit."),
    "6.5.4": ("SMTP AUTH staat organisatiebreed aan.", None, "Schakel SMTP AUTH organisatiebreed uit."),
    "6.5.5": ("Direct Send wordt niet geweigerd.", None, "Weiger Direct Send na controle op afhankelijkheden."),
    # 7 SharePoint en OneDrive
    "7.2.1": ("Legacy authenticatie voor SharePoint staat aan; deze protocollen ondersteunen geen MFA.", None,
              "Schakel legacy authenticatie voor SharePoint uit."),
    "7.2.2": ("De integratie met Entra B2B staat uit.", None, "Schakel de integratie met Entra B2B in."),
    "7.2.3": ("Extern delen in SharePoint staat op het ruimste niveau.", _d_7_2_3,
              "Beperk extern delen in SharePoint tot nieuwe en bestaande gasten of minder."),
    "7.2.4": ("Extern delen vanuit OneDrive is mogelijk.", _d_7_2_4, "Schakel extern delen vanuit OneDrive uit."),
    "7.2.5": ("Gasten kunnen items van anderen verder delen.", None, "Voorkom dat gasten items van anderen verder delen."),
    "7.2.6": ("Extern delen is niet beperkt tot goedgekeurde domeinen.", None, "Beperk extern delen tot goedgekeurde domeinen."),
    "7.2.7": ("De standaard deellink geeft toegang aan iedereen met de link of de hele organisatie.", None,
              "Stel de standaard deellink in op 'Specifieke personen'."),
    "7.2.8": ("Extern delen is niet beperkt tot een beveiligingsgroep.", None, "Beperk extern delen tot een beveiligingsgroep."),
    "7.2.9": ("Gasttoegang verloopt niet automatisch.", _d_7_2_9, "Laat gasttoegang na maximaal 30 dagen verlopen."),
    "7.2.10": ("Gasten met een verificatiecode hoeven zich niet tijdig opnieuw te verifiëren.", _d_7_2_10,
               "Vereis herverificatie van gasten na maximaal 15 dagen."),
    "7.2.11": ("Deellinks geven standaard bewerkrechten.", None, "Stel het standaardrecht van deellinks in op 'Weergeven'."),
    "7.3.1": ("Geïnfecteerde bestanden kunnen worden gedownload.", None, "Blokkeer het downloaden van geïnfecteerde bestanden."),
    # 8 Microsoft Teams
    "8.1.1": ("Bestanden kunnen in Teams worden gedeeld via niet-goedgekeurde cloudopslagdiensten.", None,
              "Sta in Teams alleen goedgekeurde cloudopslagdiensten toe."),
    "8.1.2": ("Gebruikers kunnen mail naar Teams-kanalen sturen.", None, "Schakel mail naar Teams-kanalen uit."),
    "8.2.1": ("Externe toegang in Teams staat open voor alle domeinen.", None, "Sta externe toegang alleen toe voor goedgekeurde domeinen."),
    "8.2.2": ("Communicatie met onbeheerde (persoonlijke) Teams-accounts staat aan.", None,
              "Schakel communicatie met onbeheerde Teams-gebruikers uit."),
    "8.2.3": ("Onbeheerde Teams-accounts kunnen zelf een gesprek starten.", None,
              "Voorkom dat onbeheerde Teams-gebruikers een gesprek starten."),
    "8.2.4": ("Communicatie met accounts in Teams-proeftenants is niet geblokkeerd.", None,
              "Blokkeer communicatie met Teams-proeftenants."),
    "8.4.1": ("Alle apps van derden en aangepaste apps zijn toegestaan in Teams.", None, "Sta alleen goedgekeurde apps toe in Teams."),
    "8.5.1": ("In het globale vergaderbeleid kunnen anonieme gebruikers deelnemen.", None, "Sta geen anonieme deelname aan vergaderingen toe."),
    "8.5.2": ("Anonieme gebruikers en inbellers kunnen een vergadering starten.", None,
              "Voorkom dat anonieme gebruikers en inbellers een vergadering starten."),
    "8.5.3": ("In het globale vergaderbeleid kunnen ook externe deelnemers de lobby overslaan.", _d_8_5_3,
              "Laat alleen eigen medewerkers de lobby overslaan."),
    "8.5.4": ("Inbellers kunnen de lobby overslaan.", None, "Laat inbellers niet langs de lobby."),
    "8.5.5": ("In het globale vergaderbeleid kunnen anonieme gebruikers chatten.", None, "Schakel chat voor anonieme gebruikers in vergaderingen uit."),
    "8.5.6": ("In het globale vergaderbeleid kunnen alle deelnemers presenteren.", None,
              "Laat alleen organisatoren en co-organisatoren presenteren."),
    "8.5.7": ("Externe deelnemers kunnen besturing geven of vragen.", None,
              "Voorkom dat externe deelnemers besturing geven of vragen."),
    "8.5.8": ("Chat in vergaderingen van niet-vertrouwde externe organisaties staat aan.", None,
              "Zet chat in vergaderingen van niet-vertrouwde externe organisaties uit."),
    "8.5.9": ("Opnemen van vergaderingen staat standaard aan.", None, "Zet opnemen van vergaderingen standaard uit."),
    "8.6.1": ("Gebruikers kunnen verdachte Teams-berichten niet melden bij de eigen meldingsmailbox.", None,
              "Laat gebruikers verdachte Teams-berichten melden bij de eigen meldingsmailbox."),
    # 9 Microsoft Fabric
    "9.1.1": ("Gasten hebben toegang tot Fabric.", None, "Beperk de toegang van gasten tot Fabric."),
    "9.1.2": ("Gebruikers kunnen externe gebruikers uitnodigen in Fabric.", None, "Beperk het uitnodigen van externe gebruikers."),
    "9.1.3": ("Gasten kunnen bladeren door Fabric-inhoud.", None, "Voorkom dat gasten door Fabric-inhoud bladeren."),
    "9.1.4": ("'Publiceren op internet' is niet beperkt.", None, "Beperk 'Publiceren op internet'."),
    "9.1.5": ("R- en Python-visuals zijn ingeschakeld.", None, "Schakel R- en Python-visuals uit."),
    "9.1.6": ("Gevoeligheidslabels zijn niet beschikbaar in Fabric.", None, "Maak gevoeligheidslabels beschikbaar in Fabric."),
    "9.1.7": ("Deelbare links in Fabric zijn niet beperkt.", None, "Beperk deelbare links."),
    "9.1.8": ("Externe gegevensdeling is niet beperkt.", None, "Beperk externe gegevensdeling."),
    "9.1.9": ("ResourceKey-authenticatie wordt niet geblokkeerd.", None, "Blokkeer ResourceKey-authenticatie."),
    "9.1.10": ("API-toegang door service principals is niet beperkt.", None, "Beperk API-toegang door service principals."),
    "9.1.11": ("Service principals kunnen profielen maken.", None, "Voorkom dat service principals profielen maken."),
    "9.1.12": ("Service principals kunnen zelf werkruimten, verbindingen en pipelines maken.", None,
               "Beperk het maken van werkruimten, verbindingen en pipelines door service principals."),
}


# ----------------------------------------------------------------------------------------------- per hoofdstuk
# intro: maximaal twee zinnen; gevolgen: (control-id's, zin) - een zin komt erin als minstens één van die controls
# niet voldoet.
CHAPTERS = {
    "1": ("MICROSOFT 365 ADMIN CENTER",
          "Dit hoofdstuk gaat over de algemene inrichting van de tenant via het Microsoft 365 admin center, zoals "
          "beheeraccounts, groepen, gedeelde mailboxen en organisatiebrede instellingen. Deze instellingen bepalen wie "
          "beheerrechten heeft en wat gebruikers zelf mogen doen.",
          [({"1.1.1", "1.1.2", "1.1.3", "1.1.4", "1.2.2", "1.3.1", "1.3.2", "1.3.6"},
            "Een gecompromitteerd account of een gecompromitteerde lokale omgeving kan hierdoor eerder leiden tot misbruik van beheerrechten of gegevens in Microsoft 365."),
           ({"1.2.1", "1.3.3", "1.3.4", "1.3.5", "1.3.7", "1.3.8", "1.3.9"},
            "Informatie kan breder beschikbaar komen dan bedoeld.")]),
    "2": ("MICROSOFT 365 DEFENDER",
          "Dit hoofdstuk gaat over de beveiliging van e-mail en samenwerking met Microsoft Defender for Office 365, zoals "
          "anti-phishing, Safe Links, bijlagefiltering en e-mailauthenticatie (SPF, DKIM en DMARC). Deze maatregelen "
          "beschermen gebruikers tegen phishing, spoofing en malware via mail.",
          [({"2.1.1", "2.1.2", "2.1.3", "2.1.4", "2.1.5", "2.1.6", "2.1.7", "2.1.11", "2.1.12", "2.1.13", "2.1.14",
             "2.1.15", "2.2.1", "2.4.1", "2.4.2", "2.4.3", "2.4.4", "2.4.5"},
            "Kwaadaardige mail kan gebruikers hierdoor eerder bereiken."),
           ({"2.1.8", "2.1.9", "2.1.10"}, "Mail namens de eigen domeinen kan eenvoudiger worden vervalst.")]),
    "3": ("MICROSOFT PURVIEW",
          "Dit hoofdstuk gaat over informatiebescherming met Microsoft Purview, zoals de auditlog, Data Loss Prevention "
          "(DLP) en gevoeligheidslabels. Deze maatregelen voorkomen dat gevoelige informatie onbedoeld wordt gedeeld of "
          "buiten de organisatie terechtkomt.",
          [({"3.1.1"}, "Activiteiten in de omgeving kunnen bij een incident niet worden nagegaan."),
           ({"3.2.1", "3.2.2", "3.2.3"}, "Gevoelige informatie wordt niet tegengehouden bij delen."),
           ({"3.3.1"}, "Documenten en mail kunnen niet worden geclassificeerd en beveiligd op basis van gevoeligheid.")]),
    "4": ("MICROSOFT INTUNE",
          "Dit hoofdstuk gaat over apparaatbeheer met Microsoft Intune, zoals compliancebeleid en het inschrijven van "
          "apparaten. Deze instellingen bepalen welke apparaten als vertrouwd worden beschouwd en toegang krijgen tot "
          "bedrijfsgegevens.",
          [({"4.1", "4.2"}, "Apparaten die niet door de organisatie worden beheerd, kunnen daardoor als compliant "
                            "worden aangemerkt en toegang krijgen tot bedrijfsgegevens.")]),
    # Entra ID is opgesplitst in drie bevindingen (CIS 5.1, 5.2 en 5.3)
    "5.1": ("MICROSOFT ENTRA ID - IDENTITEIT EN TENANTINSTELLINGEN",
            "Dit hoofdstuk gaat over de basisinstellingen van Microsoft Entra ID, zoals wat gebruikers zelf mogen "
            "aanmaken, het koppelen van apparaten, toestemming voor applicaties en gasttoegang. Deze instellingen "
            "bepalen welke rechten gebruikers, apparaten, applicaties en gasten standaard krijgen.",
            [({"5.1.2.2", "5.1.2.3", "5.1.2.4", "5.1.2.5", "5.1.2.6", "5.1.3.1", "5.1.3.2", "5.1.3.3", "5.1.3.4",
               "5.1.4.1", "5.1.4.2", "5.1.4.3", "5.1.4.4", "5.1.4.5", "5.1.4.6", "5.1.5.1", "5.1.5.2", "5.1.5.3",
               "5.1.5.4", "5.1.5.5", "5.1.5.6", "5.1.6.1", "5.1.6.2", "5.1.6.3"},
              "Gebruikers en externen kunnen hierdoor meer toegang en rechten krijgen dan nodig."),
             ({"5.1.2.1", "5.1.8.1"},
              "Een gestolen wachtwoord kan hierdoor eerder voldoende zijn voor toegang tot de omgeving.")]),
    "5.2": ("MICROSOFT ENTRA ID - AUTHENTICATIE EN CONDITIONAL ACCESS",
            "Dit hoofdstuk gaat over het aanmelden bij Microsoft Entra ID, zoals MFA, Conditional Access, "
            "authenticatiemethoden, wachtwoordbeleid en self-service wachtwoordherstel. Deze instellingen bepalen "
            "onder welke voorwaarden iemand toegang krijgt tot de omgeving.",
            [({f"5.2.{a}.{b}" for a in range(1, 5) for b in range(1, 20)},
              "Een gestolen wachtwoord of sessietoken kan hierdoor voldoende zijn voor toegang tot de omgeving, ook "
              "bij beheeraccounts.")]),
    "5.3": ("MICROSOFT ENTRA ID - IDENTITY GOVERNANCE",
            "Dit hoofdstuk gaat over het beheer van bevoorrechte toegang met Privileged Identity Management en "
            "toegangsbeoordelingen. Deze instellingen bepalen hoe lang beheerrechten actief zijn en of toegang "
            "periodiek wordt gecontroleerd.",
            [({"5.3.1", "5.3.2", "5.3.3", "5.3.4", "5.3.5"},
              "Bevoorrechte toegang wordt hierdoor niet beperkt in tijd en niet periodiek beoordeeld.")]),
    "6": ("EXCHANGE ONLINE",
          "Dit hoofdstuk gaat over de configuratie van Exchange Online, zoals mailbox-auditing, mailstroom, doorsturen "
          "en protocollen als SMTP AUTH. Deze instellingen bepalen hoe mail wordt verwerkt en of misbruik van "
          "mailboxen kan worden voorkomen en nagegaan.",
          [({"6.2.1", "6.2.2", "6.2.3", "6.3.1", "6.3.2", "6.5.1", "6.5.2", "6.5.3", "6.5.4", "6.5.5"},
            "Mail en gegevens kunnen hierdoor ongemerkt buiten de organisatie terechtkomen."),
           ({"6.1.1", "6.1.2", "6.1.3"},
            "Bij een incident is niet volledig na te gaan wat er met een mailbox is gebeurd.")]),
    "7": ("SHAREPOINT EN ONEDRIVE",
          "Dit hoofdstuk gaat over SharePoint en OneDrive, met name extern delen, gasttoegang en "
          "beveiligingsinstellingen voor bestanden en sites. Deze instellingen bepalen met wie bedrijfsdocumenten "
          "kunnen worden gedeeld en hoe lang.",
          [({"7.2.2", "7.2.3", "7.2.4", "7.2.5", "7.2.6", "7.2.7", "7.2.8", "7.2.9", "7.2.10", "7.2.11"},
            "Bedrijfsinformatie kan hierdoor breder en langer buiten de organisatie worden gedeeld dan bedoeld."),
           ({"7.2.1"}, "Aanmelden op SharePoint is mogelijk zonder MFA."),
           ({"7.3.1"}, "Schadelijke bestanden kunnen worden verspreid.")]),
    "8": ("MICROSOFT TEAMS",
          "Dit hoofdstuk gaat over Microsoft Teams, zoals externe toegang, apps en vergaderinstellingen. Deze "
          "instellingen bepalen met wie medewerkers kunnen communiceren en wie kan deelnemen aan en bijdragen in "
          "vergaderingen.",
          [({"8.2.1", "8.2.2", "8.2.3", "8.2.4", "8.6.1"},
            "Externe partijen kunnen hierdoor ongevraagd contact leggen met medewerkers."),
           ({"8.1.1", "8.1.2", "8.4.1", "8.5.1", "8.5.2", "8.5.3", "8.5.4", "8.5.5", "8.5.6", "8.5.7", "8.5.8", "8.5.9"},
            "Gesprekken en bestanden kunnen bij onbedoelde deelnemers terechtkomen.")]),
    "9": ("MICROSOFT FABRIC (POWER BI)",
          "Dit hoofdstuk gaat over de tenantinstellingen van Microsoft Fabric en Power BI, zoals gasttoegang, delen "
          "en toegang door service principals. Deze instellingen bepalen wie rapporten en gegevens kan inzien en delen.",
          [({f"9.1.{i}" for i in range(1, 13)},
            "Rapporten en gegevens kunnen hierdoor breder beschikbaar komen dan bedoeld.")]),
}


# Volgorde van de bevindingen in het rapport; het rapportnummer is de positie in deze lijst (1 t/m 11), zodat
# Entra 5.1/5.2/5.3 de hoofdstukken 5, 6 en 7 worden en Exchange, SharePoint, Teams en Fabric 8 t/m 11.
BLOCK_ORDER = ["1", "2", "3", "4", "5.1", "5.2", "5.3", "6", "7", "8", "9"]
BLOCK_NUMBER = {k: str(i) for i, k in enumerate(BLOCK_ORDER, start=1)}


def block_of(cid: str) -> str:
    parts = cid.split(".")
    return ".".join(parts[:2]) if parts[0] == "5" and len(parts) > 2 else parts[0]


def block_title(number: str) -> str | None:
    """Titel voor het Word-rapport ('Microsoft Entra ID - Identiteit en tenantinstellingen') bij een rapportnummer."""
    key = BLOCK_ORDER[int(number) - 1] if number.isdigit() and 0 < int(number) <= len(BLOCK_ORDER) else None
    if key is None:
        return None
    return WORD_TITLES.get(key)


WORD_TITLES = {
    "1": "Microsoft 365 Admin Center", "2": "Microsoft 365 Defender", "3": "Microsoft Purview",
    "4": "Microsoft Intune", "5.1": "Microsoft Entra ID - Identiteit en tenantinstellingen",
    "5.2": "Microsoft Entra ID - Authenticatie en Conditional Access", "5.3": "Microsoft Entra ID - Identity Governance",
    "6": "Exchange Online", "7": "SharePoint en OneDrive", "8": "Microsoft Teams", "9": "Microsoft Fabric (Power BI)",
}


# ----------------------------------------------------------------------------------------------- selectie
def is_deviation(item: dict) -> bool:
    """Auditoroordeel gaat voor; zonder oordeel alleen automatische 'Voldoet niet'."""
    if item.get("verdict"):
        return item["verdict"] in ("Voldoet niet", "Deels")
    return item.get("status") == "FAIL"


def observation(item: dict) -> str:
    cid = item["id"]
    fact, detail, _ = C.get(cid, (None, None, None))
    automatic = item.get("status") == "FAIL"
    if not automatic:
        # handmatig/fout/afwijkend oordeel: de vaste feitelijke zin. De toelichting van de auditor is een
        # werknotitie en komt nooit in het rapport.
        return fact or f"[Waarneming aanvullen voor {cid}.]"
    if detail:
        try:
            s = detail(item)
        except Exception:  # een onverwachte vorm van de gegevens mag het rapport niet breken
            s = None
        if s:
            return s
    if fact:
        return fact
    s = (item.get("summary") or "").strip()
    return (s[0].upper() + s[1:] + ".") if s else f"[Waarneming aanvullen voor {cid}.]"


def advice(cid: str) -> str:
    return C.get(cid, (None, None, f"[Aanbeveling aanvullen voor {cid}.]"))[2]


def _date_nl(iso: str | None) -> str:
    try:
        d = datetime.fromisoformat((iso or "").replace("Z", "+00:00"))
        return f"{d.day} {MONTHS[d.month - 1]} {d.year}"
    except Exception:
        return iso or "onbekend"


def chapters(items: list[dict]) -> list[dict]:
    """Per bevinding (hoofdstuk; Entra opgesplitst) met afwijkingen: rapportnummer, naam, inleiding, CIS-regels,
    risico, aanbeveling en control-id's."""
    devs = [i for i in items if is_deviation(i)]
    out = []
    for key in [k for k in BLOCK_ORDER if any(block_of(i["id"]) == k for i in devs)]:
        sub = sorted([i for i in devs if block_of(i["id"]) == key], key=lambda i: _key(i["id"]))
        name, intro, consequences = CHAPTERS[key]
        ids = {i["id"] for i in sub}
        risk = " ".join(observation(i) for i in sub)
        conseq = [s for group, s in consequences if group & ids]
        if conseq:
            risk += " " + " ".join(conseq)
        out.append({"section": BLOCK_NUMBER[key], "block": key, "name": name, "title": WORD_TITLES[key],
                    "sectionName": sub[0].get("sectionName") or name, "intro": intro,
                    "cis": [f"CIS {i['id']} {i['title']}" for i in sub], "risk": risk,
                    "advice": " ".join(dict.fromkeys(advice(i["id"]) for i in sub)),
                    "ids": [i["id"] for i in sub], "impacts": [i.get("impact") for i in sub]})
    return out


def build_text(doc: dict, items: list[dict]) -> str:
    run = doc.get("run") or {}
    customer = run.get("customer") or "onbekend"
    domain = run.get("tenantDomain")
    lines = [
        "OPZET RAPPORTAGE MICROSOFT 365 AUDIT",
        f"Klant: {customer}" + (f" ({domain})" if domain else ""),
        f"Datum dataverzameling: {_date_nl(run.get('finishedAt') or run.get('startedAt'))}",
        "Scope: alleen instellingen die niet voldoen",
    ]
    chs = chapters(items)
    if not chs:
        lines += ["", "", "Er zijn geen instellingen gevonden die niet voldoen."]
    for c in chs:
        lines += ["", "", f"{c['section']} {c['name']}", "", "Beschrijving:"]
        if c["intro"]:
            lines.append(c["intro"])
        lines.append("")
        lines += c["cis"]
        lines += ["", "Risico:", c["risk"], "", "Aanbeveling:", c["advice"]]
    return "\n".join(lines) + "\n"


def build_text_report(run_dir: Path) -> Path:
    run_dir = Path(run_dir)
    doc, items, _ = merged_findings(run_dir)
    run = doc.get("run") or {}
    stamp = datetime.now().strftime("%Y%m%d")
    out = run_dir / "report" / f"Opzet-rapportage_{(run.get('customer') or 'klant').replace(' ', '-')}_{stamp}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_text(doc, items), encoding="utf-8")
    return out
