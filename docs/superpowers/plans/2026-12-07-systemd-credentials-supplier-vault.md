# Systemd credentials для Supplier Vault — план реализации

> Исполнение: последовательные маленькие шаги с тестом до production-кода; runtime поставок и `bot.py` не подключать.

**Цель:** добавить изолированный read-only источник keyring для Linux VPS через systemd `CREDENTIALS_DIRECTORY`.

**Архитектура:** отдельный loader использует фиксированное имя credential и строгую проверку файлового дескриптора, затем делегирует проверку JSON существующему parser-у. Runtime factory выбирает backend только при явном selector и уже существующем opt-in.

**Технологии:** Python stdlib, pytest, текущие SQLite/Supplier Vault контракты.

**Спецификация:** `docs/adr/0004-systemd-credentials-supplier-vault.md`.

## Ограничения

- Не читать/менять реальные секреты, `.env`, базу или рабочие данные.
- Не подключать factory к `bot.py`, импорту поставок или закупкам.
- Не менять Windows Credential Manager/Azure поведение и значения по умолчанию.
- Ошибка systemd backend не включает fallback.

## Шаги

1. Добавить тесты loader-а: валидный synthetic keyring, отсутствующая/относительная директория, отсутствующий credential, symlink, non-regular file, превышение лимита и не-Linux platform; сначала убедиться, что целевой тест падает из-за отсутствующей реализации.
2. Реализовать loader чтения через `openat`/`O_NOFOLLOW`, проверить обычный файл и размер, передать UTF-8 JSON существующему строгому keyring parser-у; ошибки санитизировать.
3. Добавить явный selector factory и тест, что default/disabled путь не читает systemd credentials, а валидный opt-in читает, ошибка источника закрывается без fallback.
4. Документировать VPS systemd `LoadCredential` настройку и ограничения; запустить профильные тесты, затем полный pytest в Linux CI и выполнить `git diff --check`.
5. Commit, push, Draft PR к `main`, проверить все Actions; не merge без отдельного разрешения issue-ограничений.
