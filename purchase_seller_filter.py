"""Offline seller filter for a prospective purchase, not a purchase approval."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


def _корректный_идентификатор(value: object) -> bool:
    return isinstance(value, str) and bool(value) and value == value.strip()


@dataclass(frozen=True)
class ФильтрПродавцов:
    """Explicit seller IDs and minimum rating, without implicit defaults."""

    допущенные: frozenset[str]
    заблокированные: frozenset[str]
    минимальный_рейтинг: Decimal

    def __post_init__(self) -> None:
        for список in (self.допущенные, self.заблокированные):
            if not isinstance(список, frozenset) or any(
                not _корректный_идентификатор(value) for value in список
            ):
                raise ValueError("Списки продавцов должны содержать точные непустые ID.")
        if (
            not isinstance(self.минимальный_рейтинг, Decimal)
            or not self.минимальный_рейтинг.is_finite()
            or self.минимальный_рейтинг < 0
        ):
            raise ValueError("Минимальный рейтинг должен быть конечным неотрицательным Decimal.")


@dataclass(frozen=True)
class РезультатФильтраПродавца:
    соответствует: bool
    причина: str


def проверить_продавца(
    фильтр: ФильтрПродавцов,
    идентификатор_продавца: str,
    рейтинг: Decimal | None,
) -> РезультатФильтраПродавца:
    """Check supplied seller facts; neither verifies their source nor approves a purchase.

    IDs are exact, the blacklist takes precedence, and the caller must supply
    ratings and the minimum on the same scale. Unknown ratings never pass.
    """
    if not isinstance(фильтр, ФильтрПродавцов):
        raise ValueError("Требуется фильтр продавцов.")
    if not _корректный_идентификатор(идентификатор_продавца):
        raise ValueError("Требуется точный непустой ID продавца.")
    if рейтинг is not None and (
        not isinstance(рейтинг, Decimal) or not рейтинг.is_finite() or рейтинг < 0
    ):
        raise ValueError("Рейтинг должен быть конечным неотрицательным Decimal.")

    if идентификатор_продавца in фильтр.заблокированные:
        return РезультатФильтраПродавца(False, "продавец_заблокирован")
    if идентификатор_продавца not in фильтр.допущенные:
        return РезультатФильтраПродавца(False, "продавец_не_в_списке")
    if рейтинг is None:
        return РезультатФильтраПродавца(False, "рейтинг_неизвестен")
    if рейтинг < фильтр.минимальный_рейтинг:
        return РезультатФильтраПродавца(False, "рейтинг_ниже_минимума")
    return РезультатФильтраПродавца(True, "фильтр_пройден")
