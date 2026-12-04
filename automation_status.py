"""Read-only presentation of the automation fail-closed decision."""
from __future__ import annotations

import html

from automation_pause import КонтекстПаузы, оценить_паузу


def build_automation_status(context: КонтекстПаузы) -> str:
    decision = оценить_паузу(context)
    lines = [
        "🛑 <b>Предохранитель автоматизации</b>",
        f"Статус: <code>{html.escape(decision.статус)}</code>",
        f"Причина: <code>{html.escape(decision.причина)}</code>",
        "Проверки: " + (", ".join(decision.проверки) if decision.проверки else "нет"),
        "ℹ️ Read-only: решение не запускает закупки, продажи, выдачу или изменение цен.",
    ]
    return "\n".join(lines)