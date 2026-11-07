"""Fail-closed policy for operations that can affect external accounts."""
from __future__ import annotations

import logging
import os


_VALID_MODES = {"test", "production"}


class OperationBlockedError(RuntimeError):
    """Raised when an external operation is not explicitly enabled."""


def get_operation_mode() -> str:
    """Return a configured mode or the fail-closed safe profile."""
    value = os.environ.get("CARD_BOT_MODE", "")
    return value if value in _VALID_MODES else "safe"


def require_production_operation(operation: str) -> None:
    """Block an external operation unless production mode is explicitly selected."""
    raw_mode = os.environ.get("CARD_BOT_MODE")
    mode = get_operation_mode()
    if mode == "production":
        return

    if raw_mode is None or raw_mode == "":
        reason = "CARD_BOT_MODE is not configured"
    elif raw_mode not in _VALID_MODES:
        reason = "CARD_BOT_MODE has an invalid value"
    else:
        reason = "test mode is active"

    logging.warning("Blocked external operation %s: %s.", operation, reason)
    raise OperationBlockedError(
        f"Операция «{operation}» заблокирована безопасным режимом: {reason}."
    )
