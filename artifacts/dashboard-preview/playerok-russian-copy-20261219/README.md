# Русская подпись сводки Playerok

В этой папке хранятся снимки синтетической демостраницы Playerok после замены английского технического термина в пояснении очереди.

- `dashboard-playerok-russian-summary-1440x900.png` — Chromium, viewport 1440×900.
- `dashboard-playerok-queue-mobile.png` — Chromium, viewport 350×844.

Это браузерные снимки тестового демо, не установленного Windows WebView и не live-данные площадки. Их создаёт тест `tests/test_dashboard_browser.py::test_playerok_queue_metrics_are_readable_without_live_polling` при заданной переменной `DASHBOARD_SCREENSHOT_DIR`.
