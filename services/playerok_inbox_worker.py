"""Совместимый интерфейс обработчика очереди Playerok."""

from services.marketplace_inbox_worker import MarketplaceInboxWorker


class PlayerokInboxWorker(MarketplaceInboxWorker):
    """Обработчик очереди Playerok."""

__all__ = ["PlayerokInboxWorker"]
