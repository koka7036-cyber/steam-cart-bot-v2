# Readiness checklist — Steam Cart Bot v2

Дата актуализации: 2026-11-28

Документ разделяет проверки репозитория и работающего Windows runtime. Зелёные локальные тесты сами по себе не подтверждают, что тот же код уже загружен в работающий процесс.

## Репозиторий

- [x] `main` и `origin/main` указывают на `9fc7c99`.
- [x] Regression-набор: `585 passed`.
- [x] Secret scan и Telegram-handler verification — успешно.
- [x] CI проверяет, что runtime state и credentials не tracked.
- [x] Updater integrity и credential tests — успешно.
- [x] Windows CI запускает оба updater smoke/regression теста.
- [x] CI matrix и dependency audit настроены для Python 3.11/3.12.
- [x] `git diff --check` — без ошибок.
- [x] Core/test зависимости закреплены в `requirements-lock.txt`; Playerok остаётся optional.
- [ ] Изменения текущей рабочей копии закоммичены и опубликованы.

## Windows runtime

- [x] `CardBot - AutoStart` и `CardBot - Watchdog` находятся в состоянии `Ready`.
- [x] Последний watchdog завершился с кодом `0`.
- [x] Heartbeat свежий и PID соответствует активному процессу.
- [x] Runtime работает на `9fc7c99`; после обновления подтверждён новый PID `17472`.
- [x] `update_bot.ps1 -CheckOnly` вернул `CURRENT:9fc7c99` после применения обновления.
- [x] После перезапуска подтверждены новый PID, heartbeat, revision, backup и watchdog; Telegram-handler smoke-check успешен.

## Торговые операции

- [x] Read-only и dry-run проверки выполнены без изменения внешнего состояния.
- [x] Активных критических резервов перед планированием обновления не обнаружено.
- [ ] Контролируемый acceptance-заказ reserve → delivery → completion не проведён; реальные операции не запускались.
- [ ] Реальные покупки, оплаты, трейды и выдача остаются запрещёнными без отдельного разрешения.

Runbook безопасного сценария: `docs/ACCEPTANCE_RUNBOOK.md`.

## Следующий безопасный шаг

Runtime-обновление завершено штатным updater; при следующем релизе повторить те же проверки до включения торговых операций.
