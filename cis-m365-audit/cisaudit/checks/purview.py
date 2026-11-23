from ..model import failed, passed
from . import check


@check("3.1.1")
def unified_audit_log(raw):
    val = raw.get("exo.adminAuditLogConfig").get("UnifiedAuditLogIngestionEnabled")
    ev = {"UnifiedAuditLogIngestionEnabled": val}
    expected = "UnifiedAuditLogIngestionEnabled = True"
    if val is True:
        return passed("Unified audit log staat aan", expected=expected, actual=val, evidence=ev)
    return failed("Unified audit log staat uit", expected=expected, actual=val, evidence=ev)
