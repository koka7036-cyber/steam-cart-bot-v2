# Проверка заголовка страницы модулей — 18.12.2026

Назначение: свежие снимки страницы «Модули» после PR #898 для локальной визуальной сверки.

Снимки создаёт тест `tests/test_dashboard_browser.py::test_demo_module_catalog_uses_readable_cards_on_desktop_and_mobile` из изолированного демосервера:
- `dashboard-module-catalog-cards-desktop.png` — Chromium 1920×1080.
- `dashboard-module-catalog-cards-mobile.png` — Chromium 390×844.

Все данные синтетические; подключения к FunPay, Playerok, Steam и поставщикам не используются. Снимки не являются проверкой нативного разрешения Windows.