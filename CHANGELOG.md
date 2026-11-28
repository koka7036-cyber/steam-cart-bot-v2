# Changelog

## 2026-11-28 — runtime readiness baseline

- Heartbeat worker вынесен в `runtime/health_service.py`; добавлены регрессионные тесты, поведение polling не изменено.
- Runtime обновлён штатным updater до `db15831`.
- После перезапуска подтверждены heartbeat, новый PID и watchdog.
- Добавлены readiness-документы и acceptance runbook.
- CI переведён на reproducible core/test lock-файл.
- В CI добавлены updater credential contract и runtime-file tracking checks.
- Реальные покупки, оплаты, Steam Trade Offers и автоматическая выдача не выполнялись.

Исторические изменения и промежуточные commit SHA остаются в Git history и не дублируются здесь.
