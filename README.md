# Steam Cart Bot v2

Русскоязычный Telegram-бот для ограниченного production-запуска цифрового магазина:
FunPay → заказ → резерв → Steam-обмен → журнал операций → аналитика.

## Текущий статус

**Рабочая версия для ограниченного production-запуска.**

- GitHub Actions: все проверки проходят;
- локальные тесты: `592 passed`;
- runtime и `main` синхронизированы;
- Steam Guard/ASF авторизация подтверждена;
- один контролируемый FunPay/Steam acceptance-тест завершён;
- защита от повторной выдачи включена;
- неопределённые Steam-результаты переводятся в ручную проверку.

Актуальные live-доказательства находятся в [docs/EVIDENCE](docs/EVIDENCE/), текущее состояние — в [docs/CURRENT_STATE.md](docs/CURRENT_STATE.md).

## Что умеет бот

- принимает и сопоставляет заказы FunPay;
- принимает Steam Trade URL покупателя;
- резервирует конкретные asset ID до завершения операции;
- создаёт Steam Trade Offer через подтверждённую web-сессию и ASF;
- блокирует повторную выдачу после replay или перезапуска;
- поддерживает Playerok в безопасном режиме;
- показывает склад, продажи, каталог, поставщиков и аналитику в Telegram;
- поддерживает heartbeat, watchdog и безопасный updater с backup.

## Telegram-панель

Все пользовательские и административные подписи панели — на русском языке.

Основные разделы:

- `📦 Склад` — кэш инвентаря и остатки;
- `🟢 FunPay` — заказы, сводка и диагностика;
- `🔵 Playerok` — мониторинг и сделки;
- `📈 Продажи и аналитика` — продажи, рынок и финансы;
- `📚 Каталог` — локальные карточки товаров;
- `⚙️ Настройки` — Steam, ASF, автозапуск, watchdog и обновления.

Реальные операции требуют отдельного явного разрешения. Read-only и dry-run команды не выполняют покупки, оплаты, пополнение или изменение внешних лотов.

## Windows-запуск

Основной запуск выполняется через `start.bat` и `run_bot.ps1`. Updater получает код только из `main`, перед установкой создаёт резервную копию и проверяет parser, integrity и ожидаемый SHA.

Runtime-файлы, cookies, maFile, Steam-сессии, журналы и credentials не должны попадать в GitHub.

## Проверки разработчика

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe scripts\verify_no_tracked_secrets.py
.venv\Scripts\python.exe scripts\verify_no_tracked_runtime_files.py
.venv\Scripts\python.exe scripts\verify_line_endings.py
git diff --check
```

## Документация

- [Текущее состояние](docs/CURRENT_STATE.md)
- [Архитектура](docs/ARCHITECTURE.md)
- [Runbook acceptance-теста](docs/ACCEPTANCE_RUNBOOK.md)
- [Чек-лист готовности](docs/LAUNCH_READINESS_CHECKLIST.md)
- [Дорожная карта](docs/ROADMAP.md)
- [История изменений](CHANGELOG.md)
