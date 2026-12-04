# Runtime-реестр и монитор поставщиков — план реализации

**Цель:** подключить до 32 read-only поставщиков к текущему runtime, показывать отдельное состояние каждого и выполнять редкий фоновый probe только при явном opt-in.

**Архитектура:** legacy `SUPPLIER_*` остаётся источником одиночной конфигурации. Необязательный `SUPPLIER_PROVIDERS_JSON` задаёт несколько конфигураций; панель и Telegram используют общий список, а монитор запускается отдельным останавливаемым потоком только для записей с интервалом. Probe проверяет одну bounded HTTPS страницу каталога и не сохраняет каталог.

**Стек:** Python 3.12+, `requests`, `threading`, pytest, существующие `supplier_health.py` и `system_status.py`.

**Spec:** `docs/SUPPLIER_SDK.md`, `docs/ROADMAP.md`, исходное ТЗ Steam Cart Bot 3.0.

## Глобальные ограничения

- Не более 32 конфигураций; уникальные отпечатки.
- Мониторинг выключен без `monitor_interval_seconds`; разрешённый интервал 900–86400 секунд.
- Проверка только HTTPS GET, первый ответ максимум 128 КиБ, фиксированный timeout и запрет redirects.
- Секреты и ответы каталога не сохраняются и не логируются.
- Никаких закупок, импорта, изменения цен, выдачи, запуска ASF или длительного запуска бота.

## Область проверки

- Повреждённый JSON, повторные ключи, неизвестные поля, некорректные типы и слишком большой реестр отклоняются.
- JSON и legacy env одновременно отклоняются, чтобы не выбрать настройки неоднозначно.
- Медленный/невалидный ответ и redirect дают безопасную ошибку, ответ всегда закрывается.
- Остановка worker во время ожидания и между поставщиками ограничена; без opt-in сетевых вызовов нет.
- Несовпадающая конфигурация не наследует чужой сохранённый health.

## Файлы

- `supplier_http.py`: валидатор JSON-реестра и bounded first-page probe.
- `services/supplier_health_monitor.py`: остановляемый планировщик read-only probes.
- `bot.py`: runtime-подключение списка, статусов, ручного выбора и lifecycle worker.
- `tests/test_supplier_registry_env.py`, `tests/test_supplier_health_monitor.py`, `tests/test_supplier_health_monitor_runtime.py`: контракты настройки, безопасности и lifecycle.
- `tests/test_supplier_http.py`, `tests/test_supplier_catalog_command.py`, `tests/test_panel_status_commands.py`: HTTP и runtime-регрессии.
- `.gitignore`, `tests/test_runtime_file_policy.py`, `update_bot.ps1`: исключение runtime-записей и доставка нового модуля.
- `docs/SUPPLIER_SDK.md`, `docs/ROADMAP.md`, `docs/CURRENT_STATE.md`, `docs/CHANGELOG.md`: фактический контракт и результаты.

## Задачи

1. [x] Тестами закрепить JSON-реестр с backward compatibility и opt-in.
2. [x] Реализовать строгий валидатор и секрето-безопасную регистрацию токенов.
3. [x] Тестами закрепить single-page GET и ограничение ответа.
4. [x] Добавить останавливаемый monitor и тесты без внешней сети.
5. [x] Подключить статусы/команды и monitor к lifecycle `run_bot()`.
6. [x] Обновить runtime policy/updater и русскую документацию.
7. [x] Целевой профиль: 245 passed; полная регрессия Python 3.12: 2605 passed, 2 skipped; `py_compile` и `git diff --check` прошли.

## Откат

Удалить JSON loader, worker и новые runtime hooks; вернуть `/supplier_catalog` к legacy env и агрегированному health-файлу. Рабочие данные и старые env-настройки остаются читаемы.
