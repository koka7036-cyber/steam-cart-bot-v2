"""Подтверждённые статусы лота PyPlayerokAPI 1.1.5."""

from enum import Enum

STATUS_LABELS = {
    "PENDING_APPROVAL": "На модерации",
    "PENDING_MODERATION": "Ожидает проверки изменений",
    "APPROVED": "Активен",
    "DECLINED": "Отклонён",
    "BLOCKED": "Заблокирован",
    "EXPIRED": "Срок истёк",
    "SOLD": "Продан",
    "DRAFT": "Черновик",
}


def observed_playerok_status(value: object) -> str | None:
    """Принимает только именованный статус SDK с известным значением."""
    return value.name if isinstance(value, Enum) and value.name in STATUS_LABELS else None
