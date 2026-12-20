# Название валюты в финансовом отчёте

Скриншоты созданы проверками Chromium в деморежиме, только на синтетических данных. Торговые операции и внешние подключения не выполнялись.

- `dashboard-demo-finance-1920.png`, `dashboard-demo-finance-2560.png`, `dashboard-demo-finance-390.png` — финансовая сводка.
- `overview-language-simplification/dashboard-home-1920.png`, `dashboard-home-2560.png`, `dashboard-home-mobile.png` — главная.
- `inventory-turnover.png` — аналитика оборачиваемости.

Повторная генерация:

```powershell
$env:DASHBOARD_SCREENSHOT_DIR='artifacts/dashboard-preview/currency-label-20261220'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_demo_finance_report_is_readable_on_wide_and_mobile_viewports tests/test_dashboard_browser.py::test_demo_home_overview_uses_confirmed_data_and_shows_weekly_trend
```
