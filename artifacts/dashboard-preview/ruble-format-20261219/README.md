# Проверка локализации валюты — 19.12.2026

Снимки сделаны в изолированном синтетическом деморежиме Chromium. Строки `RUB` в сводке и финансовой аналитике показаны как `₽`; торговые данные, API, цены, бот и ASF не использовались.

- `overview-language-simplification/dashboard-home-1920.png` — главная, viewport 1920×1080, полноразмерный снимок страницы, тёмная тема.
- `overview-language-simplification/dashboard-home-2560.png` — главная, viewport 2560×1440, полноразмерный снимок страницы, тёмная тема.

Проверки: `test_demo_dashboard_renders_and_adapts_to_mobile`, `test_demo_home_overview_uses_confirmed_data_and_shows_weekly_trend`, `test_finance_average_check_is_displayed_with_two_decimal_places`, `test_finance_profit_chart_handles_extremes_limits_and_empty_data`, `test_demo_finance_report_is_readable_on_wide_and_mobile_viewports`, `test_finance_sales_trend_uses_selected_period_and_clears_stale_data`, `test_dashboard_home_draws_confirmed_daily_revenue_and_profit_chart` — **7 passed**.

Эти изображения подтверждают браузерное представление, но не нативный WebView Windows.
