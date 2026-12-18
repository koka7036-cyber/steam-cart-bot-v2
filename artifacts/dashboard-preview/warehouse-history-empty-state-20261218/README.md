# История операций склада

Снимки сделаны в Chromium на синтетическом демосервере. `dashboard-warehouse-history-not-loaded.png` показывает страницу после загрузки остатков, пока журнал операций ещё не запрошен: таблица истории скрыта, видны статус и кнопка загрузки. `dashboard-warehouse-history-loaded-1920.png` и `dashboard-warehouse-history-loaded-2560.png` показывают страницу после успешной загрузки истории. `dashboard-warehouse-mobile.png` показывает мобильную страницу после загрузки синтетической истории.

Тест: `tests/test_dashboard_browser.py::test_warehouse_tables_become_labeled_cards_on_mobile` — **1 passed**. Снимки не содержат данных реального магазина. Нативный WebView отдельно не запускался.
