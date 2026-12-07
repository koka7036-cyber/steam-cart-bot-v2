# План: выровнять обзорные карточки Dashboard

Связанные документы: [дизайн](../specs/2026-12-08-dashboard-overview-card-alignment-design.md), [Issue #486](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/486).

## Задачи

1. **Тест геометрии.** Расширить существующий `test_dashboard_home_priority_layout_is_compact_desktop_and_stacks_on_mobile` в `tests/test_dashboard_browser.py`. Chromium проверит, что разница высот карточек заказов и динамики не превышает 64 px при viewport 1920×1080 и 2560×1440, а `viewBox` графика равен `0 0 760 170`. При 390×844 график должен оставаться не ниже 105 px, размер SVG-подписей — не меньше 18 px, карточки идут одной колонкой и `document.documentElement.scrollWidth <= window.innerWidth`.
2. **Компактный график.** В `web_dashboard.py` уменьшить высоту viewBox для главной диаграммы с 260 до 170; в мобильном media query установить высоту SVG 110 px и размер подписей 20 px. Не менять естественную высоту grid items.
3. **Проверка.** Команды: `py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_dashboard_overview_cards_align_on_wide_viewports`, затем `py -3.12 -m pytest -q tests/test_dashboard_browser.py`, затем `git diff --check`. Успех: все команды завершаются кодом 0.
4. **Артефакт и документация.** Сохранить обновлённый demo-снимок в `artifacts/dashboard-preview/`, визуально проверить обе desktop-ширины и мобильный вид, внести результат и путь отката в `docs/CURRENT_STATE.md`, `docs/ROADMAP.md`, `docs/CHANGELOG.md` и `docs/TESTING.md`.

## Проверка охвата

- Широкие desktop-пары — задача 1.
- Узкая мобильная раскладка и отсутствие переполнения — задача 1.
- Сохранение API и демонстрационных данных — проверка существующего поведения и неизменённых JS/API файлов.
- Риск: уменьшение диаграммы может сделать подписи тесными; снимки 1920, 2560 и mobile должны быть визуально проверены.

## Результат

Целевой Chromium тест прошёл (**1 passed**); полный browser profile — **42 passed за 46,09 с**. Тест сначала подтвердил старый `viewBox` 260 и упал ожидаемым образом. Снимки тёмной и светлой темы при 1920/2560 px и мобильный экран осмотрены. Windows demo собрана и установлена; SHA-256 совпал (`609E52192371F57107DD37AA49A9774894758D705FDA0E59CD4C1162CAB9C420`), smoke-check — код 0. `git diff --check` и CI выполняются перед объединением.
