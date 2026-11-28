# Changelog

## 2026-11-29 — recipient mismatch fail-closed

- Добавлена нормализация Steam ID и классификация `same_profile`, `wrong_recipient`, `unknown_recipient`.
- Принятый offer с несовпадающим получателем переводится в `delivery_uncertain` с причиной `wrong_recipient`; резерв сохраняется, повторная отправка запрещена.
- В карточке заказа отображается причина ручной проверки.
- Заказ `AL2A2JLW` оставлен в ручной проверке; runtime не перезапускался до разрешения резерва.

## 2026-11-28 — runtime readiness baseline

- Heartbeat worker вынесен в `runtime/health_service.py`; добавлены регрессионные тесты, поведение polling не изменено.
- Runtime обновлён штатным updater до `db15831`.
- После перезапуска подтверждены heartbeat, новый PID и watchdog.
- Добавлены readiness-документы и acceptance runbook.
- CI переведён на reproducible core/test lock-файл.
- В CI добавлены updater credential contract и runtime-file tracking checks.
- Реальные покупки, оплаты, Steam Trade Offers и автоматическая выдача не выполнялись.

Исторические изменения и промежуточные commit SHA остаются в Git history и не дублируются здесь.
