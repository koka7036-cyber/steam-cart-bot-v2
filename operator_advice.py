"""Deterministic operator recommendations from verified read-only state."""
from __future__ import annotations
from dataclasses import dataclass
from status_panel import StatusPanel, ComponentState

@dataclass(frozen=True)
class OperatorAdvice:
    priority: str
    title: str
    actions: tuple[str, ...]

def advise_operator(panel: StatusPanel) -> OperatorAdvice:
    if not isinstance(panel, StatusPanel): raise ValueError("panel is required")
    errors = tuple(name for name, item in panel.components.items() if item.state is ComponentState.ERROR)
    unknown = tuple(name for name, item in panel.components.items() if item.state is ComponentState.UNKNOWN)
    if errors:
        return OperatorAdvice("critical", "Нужна ручная проверка критических компонентов.", tuple(f"Проверить: {name}" for name in errors))
    if unknown:
        return OperatorAdvice("high", "Состояние неполное; автоматизацию не включать.", tuple(f"Получить read-only статус: {name}" for name in unknown))
    warnings = tuple(name for name, item in panel.components.items() if item.state is ComponentState.WARN)
    if warnings:
        return OperatorAdvice("medium", "Есть предупреждения; продолжить только после проверки.", tuple(f"Проверить предупреждение: {name}" for name in warnings))
    return OperatorAdvice("low", "Критических проблем по проверенным данным нет.", ("Продолжать наблюдение.",))
