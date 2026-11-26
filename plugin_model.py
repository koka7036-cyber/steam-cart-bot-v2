"""Pure, declarative plugin metadata validation. No imports or code execution."""
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum
import hashlib
import re

class TrustLevel(StrEnum):
    TRUSTED = "trusted"
    VERIFIED = "verified"
    REVIEW_REQUIRED = "review_required"
    BLOCKED = "blocked"

class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

class PluginPermission(StrEnum):
    READ_PUBLIC_DATA = "read_public_data"
    READ_OWN_ORDER_STATE = "read_own_order_state"
    READ_ANALYTICS = "read_analytics"
    PRICE_PREVIEW = "price_preview"
    DELIVERY = "delivery"
    FINANCIAL_OPERATIONS = "financial_operations"
    SECRETS = "secrets"
    EXTERNAL_CODE = "external_code"

SAFE_PERMISSIONS = frozenset({
    PluginPermission.READ_PUBLIC_DATA,
    PluginPermission.READ_OWN_ORDER_STATE,
    PluginPermission.READ_ANALYTICS,
    PluginPermission.PRICE_PREVIEW,
})
RESTRICTED_PERMISSIONS = frozenset(PluginPermission) - SAFE_PERMISSIONS
_PROJECT_VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")

@dataclass(frozen=True)
class PluginDescriptor:
    name: str
    version: str
    author: str
    source: str
    sha256: str
    project_version: str
    changelog: tuple[str, ...]
    permissions: frozenset[PluginPermission]
    dependencies: tuple[str, ...]
    risk: RiskLevel
    trust: TrustLevel

    def __post_init__(self):
        for field in ("name", "version", "author", "source", "project_version"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty string")
        if not _PROJECT_VERSION.fullmatch(self.version) or not _PROJECT_VERSION.fullmatch(self.project_version):
            raise ValueError("version must be semantic x.y.z")
        if not isinstance(self.sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        if not isinstance(self.changelog, tuple) or not all(isinstance(v, str) and v.strip() for v in self.changelog) or not self.changelog:
            raise ValueError("changelog must be a non-empty tuple of strings")
        if not isinstance(self.permissions, frozenset) or not self.permissions.issubset(set(PluginPermission)):
            raise ValueError("permissions contains unknown value")
        if not isinstance(self.dependencies, tuple) or not all(isinstance(v, str) and v.strip() for v in self.dependencies):
            raise ValueError("dependencies must be a tuple of names")
        if not isinstance(self.risk, RiskLevel) or not isinstance(self.trust, TrustLevel):
            raise ValueError("risk and trust must be enum values")

@dataclass(frozen=True)
class PluginAcceptance:
    accepted: bool
    reason: str

def evaluate_plugin(descriptor: PluginDescriptor, project_version: str, payload: bytes) -> PluginAcceptance:
    """Accept only compatible, trusted, hash-matching descriptors without dangerous rights."""
    if not isinstance(payload, bytes):
        raise ValueError("payload must be bytes")
    if descriptor.trust is TrustLevel.BLOCKED:
        return PluginAcceptance(False, "blocked")
    if descriptor.project_version != project_version:
        return PluginAcceptance(False, "incompatible_project_version")
    if hashlib.sha256(payload).hexdigest() != descriptor.sha256:
        return PluginAcceptance(False, "checksum_mismatch")
    if descriptor.trust is TrustLevel.REVIEW_REQUIRED:
        return PluginAcceptance(False, "review_required")
    dangerous = descriptor.permissions & RESTRICTED_PERMISSIONS
    if dangerous:
        return PluginAcceptance(False, "restricted_permission:" + ",".join(sorted(p.value for p in dangerous)))
    if descriptor.risk is not RiskLevel.LOW:
        return PluginAcceptance(False, "risk_too_high")
    if descriptor.trust is TrustLevel.VERIFIED:
        return PluginAcceptance(False, "verification_required")
    return PluginAcceptance(True, "declared_safe")
