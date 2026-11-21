"""Local descriptive metadata for a plug-in; no loading or authorization."""

from dataclasses import dataclass
from enum import StrEnum


class TrustLevel(StrEnum):
    TRUSTED = "Доверенный"
    VERIFIED = "Проверенный"
    NEEDS_REVIEW = "Требует проверки"
    BLOCKED = "Заблокирован"


@dataclass(frozen=True)
class ModuleMetadata:
    """Supplied claims only: checksum, compatibility and permissions are not verified."""

    name: str
    version: str
    author_or_source: str
    checksum: str
    permissions: tuple[str, ...]
    dependencies: tuple[str, ...]
    risk_level: str
    compatible_project_version: str
    changelog: tuple[str, ...]
    trust_level: TrustLevel

    def __post_init__(self) -> None:
        if not isinstance(self.trust_level, TrustLevel):
            raise ValueError("trust_level must be a TrustLevel")
        for field in (
            "name", "version", "author_or_source", "checksum",
            "risk_level", "compatible_project_version",
        ):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        for field in ("permissions", "dependencies", "changelog"):
            values = getattr(self, field)
            if not isinstance(values, tuple) or any(
                not isinstance(value, str) or not value.strip() for value in values
            ):
                raise ValueError(f"{field} must be a tuple of non-empty strings")
