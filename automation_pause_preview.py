"""Offline preview of automation pause reasons; does not control automation."""

from purchase_budget import ОценкаБюджетаЗакупки


def purchase_budget_pause_reason(
    estimate: ОценкаБюджетаЗакупки | None,
) -> str | None:
    """Translate a supplied purchase-budget estimate into a pause reason.

    The caller supplies an estimate based on available funds and all applicable
    costs. None means unknown, not zero. A passing result is not authorization,
    and no account balance or other pause condition is checked here.
    """
    if estimate is None:
        return "purchase_budget_unknown"
    if not isinstance(estimate, ОценкаБюджетаЗакупки):
        raise ValueError("estimate must be a purchase budget estimate or None")
    if not isinstance(estimate.бюджет_достаточен, bool):
        raise ValueError("budget sufficiency must be a boolean")
    if not estimate.бюджет_достаточен:
        return "purchase_budget_insufficient"
    return None


def supplier_error_pause_reason(error_occurred: bool | None) -> str | None:
    """Preview a supplied supplier-error state without controlling automation.

    The caller verifies the status and its freshness. None is unknown; a False
    result only means this supplied status reports no error, not authorization.
    """
    if error_occurred is None:
        return "supplier_error_unknown"
    if not isinstance(error_occurred, bool):
        raise ValueError("supplier error status must be a boolean or None")
    if error_occurred:
        return "supplier_error"
    return None


def critical_error_pause_reason(error_occurred: bool | None) -> str | None:
    """Preview a supplied critical-error status without controlling automation.

    The caller determines criticality, verifies the status and its freshness.
    None is unknown; False does not authorize any operation.
    """
    if error_occurred is None:
        return "critical_error_unknown"
    if not isinstance(error_occurred, bool):
        raise ValueError("critical error status must be a boolean or None")
    if error_occurred:
        return "critical_error"
    return None


def market_anomaly_pause_reason(anomaly_detected: bool | None) -> str | None:
    """Preview a supplied market-anomaly status without controlling automation.

    The caller determines the criterion, status and freshness. None is unknown;
    False does not authorize any operation.
    """
    if anomaly_detected is None:
        return "market_anomaly_unknown"
    if not isinstance(anomaly_detected, bool):
        raise ValueError("market anomaly status must be a boolean or None")
    if anomaly_detected:
        return "market_anomaly"
    return None
