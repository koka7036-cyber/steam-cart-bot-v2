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

STATUS_GUIDANCE = {
    "PENDING_APPROVAL": "Проверьте результат модерации на Playerok.",
    "PENDING_MODERATION": "Дождитесь проверки изменений и повторите сверку.",
    "DECLINED": "Проверьте причину отклонения на Playerok.",
    "BLOCKED": "Проверьте причину блокировки на Playerok.",
    "EXPIRED": "Проверьте срок действия лота на Playerok.",
    "SOLD": "Проверьте историю продажи перед дальнейшими действиями.",
    "DRAFT": "Проверьте черновик на Playerok перед публикацией.",
}


def observed_playerok_status(value: object) -> str | None:
    """Принимает только именованный статус SDK с известным значением."""
    return value.name if isinstance(value, Enum) and value.name in STATUS_LABELS else None
