"""Совместимый фасад для выделенного Steam account service."""
from services.steam_account_service import загрузить_аккаунты, выбрать_аккаунт

__all__ = ["загрузить_аккаунты", "выбрать_аккаунт"]
