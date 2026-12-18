# Проверка страницы сообщений покупателей

Снимки сделаны в Chromium на изолированном синтетическом демосервере: `dashboard-buyer-message-drafts-1920.png` и `dashboard-buyer-message-drafts-2560.png` показывают страницу при 1920×1080 и 2560×1440; `dashboard-buyer-message-drafts.png` и `dashboard-buyer-message-drafts-mobile.png` сохранены целевым браузерным тестом для 1440×900 и 390×844.

Видимый диалог и товары синтетические. Обновление inbox выполняло только GET-запросы; сообщения не отправлялись, рабочие аккаунты не подключались. Целевой тест: `tests/test_dashboard_browser.py::test_buyer_message_page_refreshes_synthetic_playerok_inbox_and_keeps_faq_local` — **1 passed**. Нативное окно Windows в рамках этой проверки не запускалось.
