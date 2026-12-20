# Русская локаль финансовой панели

Скриншоты созданы браузерными проверками Chromium на синтетических данных деморежима. Торговые операции и внешние подключения не выполнялись.

- `overview-language-simplification/dashboard-home-1920.png` — главная, 1920×1080.
- `overview-language-simplification/dashboard-home-2560.png` — главная, 2560×1440.
- `overview-language-simplification/dashboard-home-mobile.png` — главная, 390×844.
- `dashboard-demo-finance-1920.png` и `dashboard-demo-finance-2560.png` — финансовый раздел на широких экранах.
- `dashboard-demo-finance-390.png` — финансовый раздел, мобильная ширина.
- `inventory-turnover.png` — аналитика оборачиваемости из того же целевого теста.

Для повторной генерации:

```powershell
$env:DASHBOARD_SCREENSHOT_DIR='artifacts/dashboard-preview/russian-finance-labels-20261220'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_demo_home_overview_uses_confirmed_data_and_shows_weekly_trend tests/test_dashboard_browser.py::test_demo_finance_report_is_readable_on_wide_and_mobile_viewports
```
