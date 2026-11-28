"""Совместимый фасад для read-only health-сервиса."""

from runtime.health_service import build_watchdog_status

__all__ = ["build_watchdog_status"]
