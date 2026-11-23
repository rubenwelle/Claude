from ..model import failed, not_applicable, passed
from . import check

GLOBAL_ADMIN = "62e90394-69f5-4237-9190-012177145e10"


def _role_members(raw, template_id=None):
    for role in raw.list("graph.privilegedRoleMembers"):
        if template_id and role.get("roleTemplateId") != template_id:
            continue
        for m in role.get("members") or []:
            yield role, m


@check("1.1.1")
def admin_accounts_cloud_only(raw):
    synced = []
    for role, m in _role_members(raw):
        if m.get("@odata.type", "#microsoft.graph.user") != "#microsoft.graph.user":
            continue
        if m.get("onPremisesSyncEnabled"):
            synced.append({"user": m.get("userPrincipalName"), "role": role.get("roleDisplayName")})
    expected = "Geen enkel lid van een bevoorrechte rol is vanuit on-premises AD gesynchroniseerd"
    if synced:
        return failed(f"{len(synced)} beheertoewijzing(en) aan gesynchroniseerde accounts",
                      expected=expected, actual=synced, evidence={"syncedAdmins": synced})
    return passed("Alle beheeraccounts zijn cloud-only", expected=expected, actual=[])


@check("1.1.3")
def global_admin_count(raw):
    admins = sorted({m.get("userPrincipalName") or m.get("id") for _, m in _role_members(raw, GLOBAL_ADMIN)
                     if m.get("@odata.type", "#microsoft.graph.user") == "#microsoft.graph.user"})
    n = len(admins)
    ev = {"globalAdmins": admins, "count": n}
    expected = "2 t/m 4 Global Administrators"
    if 2 <= n <= 4:
        return passed(f"{n} Global Administrators", expected=expected, actual=n, evidence=ev)
    return failed(f"{n} Global Administrator(s)", expected=expected, actual=n, evidence=ev)


@check("1.2.2")
def shared_mailbox_signin_blocked(raw):
    shared = raw.list("exo.sharedMailboxes")
    if not shared:
        return not_applicable("Geen gedeelde mailboxen aanwezig")
    users = {u["id"]: u for u in raw.list("graph.users")}
    enabled = []
    for mb in shared:
        u = users.get(mb.get("ExternalDirectoryObjectId"))
        if u is not None and u.get("accountEnabled"):
            enabled.append(mb.get("UserPrincipalName") or mb.get("PrimarySmtpAddress"))
    ev = {"sharedMailboxCount": len(shared), "signInEnabled": enabled}
    expected = "accountEnabled = false voor alle gedeelde mailboxen"
    if enabled:
        return failed(f"{len(enabled)} van {len(shared)} gedeelde mailboxen kunnen zich aanmelden",
                      expected=expected, actual=enabled, evidence=ev)
    return passed(f"Aanmelden geblokkeerd voor alle {len(shared)} gedeelde mailboxen",
                  expected=expected, actual=[], evidence=ev)


NEVER_EXPIRE = 2147483647


@check("1.3.1")
def password_never_expires(raw):
    rows = [{"domain": d["id"], "passwordValidityPeriodInDays": d.get("passwordValidityPeriodInDays")}
            for d in raw.list("graph.domains") if d.get("isVerified")]
    bad = [r for r in rows if r["passwordValidityPeriodInDays"] != NEVER_EXPIRE]
    expected = f"passwordValidityPeriodInDays = {NEVER_EXPIRE} (nooit verlopen) voor alle domeinen"
    if bad:
        return failed(f"Wachtwoorden verlopen op {len(bad)} domein(en)", expected=expected, actual=bad,
                      evidence={"domains": rows})
    return passed("Wachtwoorden verlopen niet", expected=expected, actual=rows, evidence={"domains": rows})


@check("1.3.6")
def customer_lockbox(raw):
    org = raw.get("exo.organizationConfig")
    val = org.get("CustomerLockBoxEnabled")
    ev = {"CustomerLockBoxEnabled": val}
    if val is True:
        return passed("Customer Lockbox staat aan", expected="CustomerLockBoxEnabled = True", actual=val, evidence=ev)
    return failed("Customer Lockbox staat uit", expected="CustomerLockBoxEnabled = True", actual=val, evidence=ev)
