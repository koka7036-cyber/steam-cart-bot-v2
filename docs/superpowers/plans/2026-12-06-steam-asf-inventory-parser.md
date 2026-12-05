# План: ASF Inventory parser без live IPC

- [x] Добавить синтетическую JSON fixture ASF 7.0.1.0 и unit-тесты по контракту.
- [x] Убедиться, что новые тесты падают до реализации.
- [x] Реализовать чистый parser в `services/` без HTTP и runtime hookup.
- [x] Запустить targeted tests, затем полный pytest, `compileall`, целевой pyflakes и `git diff --check`.
- [x] Обновить русские ASF/current-state/roadmap/testing/changelog документы с фактическими результатами.
- [ ] Проверить diff, создать commit и Draft PR, дождаться всех checks; не сливать до зелёного CI.

Торговый Steam/ASF runtime и локальная установка ASF не затрагиваются.