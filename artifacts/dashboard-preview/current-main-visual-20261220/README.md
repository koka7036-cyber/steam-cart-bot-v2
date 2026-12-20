# Актуальная браузерная проверка Dashboard

Снимки созданы из `dashboard_demo` в Chromium на `HEAD` `8b3f0c44e58476d194368aafe9d234a332528d34`.

- `dashboard-home-1920x1080.png` — главная при 1920×1080.
- `dashboard-home-2560x1440.png` — главная при 2560×1440.
- `dashboard-playerok-1920x1080.png` — сводка Playerok при 1920×1080.

В обоих размерах главной ширина документа совпала с шириной окна; все три подписи верхнего статуса целиком видны (`scrollWidth == clientWidth`). Раздел Playerok отображает синтетический локальный снимок и агрегированные счётчики. Внешних запросов не было. Это Chromium-проверка, а не физический запуск окна при 1920×1080 или 2560×1440.

Данные созданы локальным изолированным демосервером. Сборщик Playerok, FunPay, Steam/ASF, поставщики, бот, реальные заказы, цены и выдача не запускались.

Повторная команда из корня проекта:

```powershell
@'
import threading
from pathlib import Path
from dashboard_demo import создать_демо_сервер
from playwright.sync_api import sync_playwright

output = Path("artifacts/dashboard-preview/current-main-visual-20261220")
output.mkdir(parents=True, exist_ok=True)
server = создать_демо_сервер(порт=0)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        page.goto(f"http://127.0.0.1:{server.server_port}/")
        page.locator("#сводка").wait_for(state="visible")
        for width, height in ((1920, 1080), (2560, 1440)):
            page.set_viewport_size({"width": width, "height": height})
            page.screenshot(path=str(output / f"dashboard-home-{width}x{height}.png"), full_page=True)
        page.get_by_role("link", name="Playerok", exact=True).click()
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.screenshot(path=str(output / "dashboard-playerok-1920x1080.png"), full_page=True)
        browser.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)
'@ | py -
```
