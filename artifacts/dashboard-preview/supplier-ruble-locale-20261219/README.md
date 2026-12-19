# Подпись рубля в сравнении поставщиков

Снимки актуальной на `origin/main` синтетической демоверсии после локализации суммы `70 RUB` как `70 ₽`. Тест не обращается к внешним поставщикам; закупка и импорт не выполняются.

## Снимки

- `dashboard-demo-suppliers-1920.png` — Chromium, viewport 1920×1080.
- `dashboard-demo-suppliers-2560.png` — Chromium, viewport 2560×1440.
- `dashboard-demo-suppliers-1707x960.png` — Chromium, эффективный viewport 1707×960.
- `dashboard-demo-suppliers-390.png` — Chromium, viewport 390×844.
- `supplier-preparation-state-20261218/suppliers-before-load-1920.png` — начальное состояние страницы до запроса сравнения.

Файлы созданы сценарием `tests/test_dashboard_browser.py::test_demo_supplier_page_shows_synthetic_comparison_without_writes`, который проверяет подпись `70 ₽`, единственный GET-запрос сравнения и отсутствие горизонтального переполнения. Результат — **1 passed**.

Это синтетическая браузерная проверка; она не подтверждает отображение установленного Windows WebView или реальные данные поставщиков.
