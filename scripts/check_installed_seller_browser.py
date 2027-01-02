"""Браузерная приёмка установленного EXE на временном синтетическом профиле."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

if __package__:
    from .browser_test_policy import chromium_options
else:
    from browser_test_policy import chromium_options

_stage = "подготовка"


def stage(name):
    global _stage
    _stage = name


@contextmanager
def application(command, base):
    stage("запуск установленного приложения")
    endpoint = base / "endpoint.json"
    stop = base / "stop"
    process = subprocess.Popen(
        [*command, "--seller-browser-check", str(base)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("Приложение завершилось до запуска панели.")
            if endpoint.exists():
                try:
                    info = json.loads(endpoint.read_text(encoding="utf-8"))
                    break
                except (ValueError, OSError):
                    pass
            time.sleep(0.1)
        else:
            raise RuntimeError("Панель не запустилась вовремя.")
        endpoint.unlink()
        yield info["port"], info["token"]
    finally:
        if process.poll() is None:
            stop.touch(exist_ok=True)
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=10)
        stop.unlink(missing_ok=True)
        endpoint.unlink(missing_ok=True)
        if process.returncode:
            raise RuntimeError("Приложение завершилось с ошибкой.")


def check_browser(browser, port, token, viewport, restarted, screenshots=None):
    from playwright.sync_api import expect

    stage("создание контекста браузера")
    context = browser.new_context(viewport=viewport, service_workers="block")
    origin = f"http://127.0.0.1:{port}"
    context.route("**/*", lambda route: route.continue_()
                  if urlsplit(route.request.url).netloc == f"127.0.0.1:{port}"
                  and urlsplit(route.request.url).scheme == "http" else route.abort())
    page = context.new_page()
    page.on("dialog", lambda dialog: dialog.accept())
    try:
        stage("открытие панели и вход")
        page.goto(origin + "/")
        page.locator("#форма-доступа").evaluate("element => element.open = true")
        page.locator("#токен").fill(token)
        page.get_by_role("button", name="Обновить состояние").click()
        expect(page.locator("#состояние-снимка")).to_have_attribute("data-state", "ok")

        def navigate(name):
            stage("переход в раздел " + name)
            primary = {"рабочий-стол": "Главная", "студия-лотов": "Товары и лоты",
                       "раздел-заказы": "Заказы", "seller-messages": "Переписка",
                       "раздел-склад": "Склад", "раздел-финансы": "Финансы",
                       "seller-plugins": "Плагины", "раздел-настройки": "Настройки"}
            if name in primary:
                link = page.get_by_role("navigation", name="Основная навигация").locator(
                    '[data-nav-group="основное"]').get_by_role("link", name=primary[name], exact=True)
                link.click()
                expect(link).to_have_attribute("aria-current", "page")
            else:
                page.evaluate("(name) => { location.hash = '#' + name; }", name)
            expect(page.locator(f'[data-page="{name}"]')).to_be_visible()

        for name in ("рабочий-стол", "раздел-каталог", "раздел-заказы", "раздел-склад",
                     "раздел-поставщики", "раздел-финансы", "подключение-магазина"):
            navigate(name)
        navigate("seller-messages")
        expect(page.locator("#seller-chat-load")).to_be_visible()
        # Ответы подменяются только в изолированном браузерном сценарии.
        def chat_response(route):
            data = (route.request.post_data_json or {}) if route.request.method == "POST" else {}
            if data.get("operation") == "playerok_chats":
                route.fulfill(json={"чаты": [{"чат_id": "test-chat", "заголовок": "Тестовый чат"}]})
            elif data.get("operation") == "playerok_messages":
                route.fulfill(json={"сообщения": [{"отправитель": "Тест", "текст": "Проверка"}]})
            else:
                route.fallback()
        page.route("**/api/workspace", chat_response)
        page.locator("#seller-chat-load").click()
        page.locator("#seller-chat-select").select_option("test-chat")
        page.locator("#seller-chat-read").click()
        expect(page.locator("#seller-chat-messages")).to_contain_text("Проверка")
        page.unroute("**/api/workspace", chat_response)
        def chat_error(route):
            data = (route.request.post_data_json or {}) if route.request.method == "POST" else {}
            if data.get("operation") == "playerok_chats":
                route.fulfill(status=503, json={"error": "Чтение недоступно"})
            else:
                route.fallback()
        page.route("**/api/workspace", chat_error)
        page.locator("#seller-chat-load").click()
        expect(page.locator("#seller-chat-status")).to_contain_text("Чтение недоступно")
        page.unroute("**/api/workspace", chat_error)
        navigate("seller-plugins")
        plugin = page.locator("#builtin-plugin-list .builtin-plugin").filter(has_text="LittleFox")
        expect(plugin).to_contain_text("LittleFox")
        if screenshots and not restarted:
            page.screenshot(path=str(screenshots / "plugins.png"))
        if restarted:
            expect(plugin).to_contain_text("Выключен")
            plugin.get_by_role("button", name="Включить").click()
            expect(plugin).to_contain_text("Запущен")
        else:
            plugin.get_by_role("button", name="Проверить чтение").click()
            expect(page.locator("#builtin-plugin-message")).to_contain_text("Связь не подтверждена")
            plugin.get_by_role("button", name="Выключить").click()
            expect(plugin).to_contain_text("Выключен")
            plugin.get_by_role("button", name="Журнал").click()
            expect(page.locator("#builtin-plugin-log-title")).to_contain_text("LittleFox")
        navigate("подключение-магазина")
        page.locator('[data-workspace-tab="operations"]').click()
        if not restarted:
            stage("создание тестовой очереди")
            page.locator("#operations-seed").click()
            expect(page.locator("#operations-test-result")).to_contain_text("Готовы:")
            navigate("студия-лотов")
            stage("поиск и сохранение черновика")
            page.locator("#studio-search").fill("sandbox-queue-product")
            expect(page.locator("#studio-count")).to_contain_text("из 1")
            page.locator("#studio-rows button").click()
            page.locator("#studio-name").fill("Проверка студии")
            page.locator("#studio-description").fill("Синтетический черновик")
            page.locator("#studio-price").fill("3")
            page.locator("#studio-fee").fill("0")
            page.locator("#studio-form button[type=submit]").click()
            expect(page.locator("#studio-preview")).to_contain_text("Прибыль")
            if screenshots:
                page.screenshot(path=str(screenshots / "studio.png"))
            page.locator("#studio-save").click()
            expect(page.locator("#studio-queue")).to_contain_text("Проверка студии")
            stage("подготовка изменения")
            page.get_by_role("button", name="Подготовить изменение цены и остатка").click()
            expect(page.locator("#studio-actions")).to_contain_text("Подготовлено")
        else:
            navigate("студия-лотов")
            stage("проверка сохранённого черновика")
            expect(page.locator("#studio-queue")).to_contain_text("Проверка студии")
            page.get_by_role("button", name="Подтвердить имитацию изменения").click()
            expect(page.locator("#studio-actions")).to_contain_text("Имитация выполнена")
            navigate("подключение-магазина")
            stage("обработка очереди после перезапуска")
            page.locator('[data-workspace-tab="operations"]').click()
            page.locator("#operations-process").click()
            expect(page.locator("#operations-test-result")).to_contain_text("резерв: создан")
            page.locator("#operations-deliver").click()
            expect(page.locator("#operations-test-result")).to_contain_text("учёт подтверждены")
    finally:
        context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--exe", type=Path, help="Путь к установленному EXE")
    group.add_argument("--source", type=Path, help="Путь к desktop_app.py для проверки исходников")
    parser.add_argument("--screenshots", type=Path, help="Новая папка для снимков синтетической панели")
    args = parser.parse_args()
    screenshots = args.screenshots
    if screenshots:
        screenshots.mkdir(parents=True, exist_ok=False)
    command = ([str(args.exe.resolve(strict=True))] if args.exe else
               [sys.executable, str(args.source.resolve(strict=True))])
    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as driver:
            browser_env = {key: os.environ[key] for key in (
                "SystemRoot", "WINDIR", "TEMP", "TMP", "PATH", "HOME", "USERPROFILE",
                "LOCALAPPDATA", "APPDATA", "LD_LIBRARY_PATH", "DISPLAY",
            ) if key in os.environ}
            options = {"headless": True, "env": browser_env,
                       "args": ["--disable-background-networking"]}
            if os.name == "nt":
                options["channel"] = "msedge"
            stage("запуск браузера")
            browser = driver.chromium.launch(**chromium_options(options))
            try:
                for viewport in ({"width": 1280, "height": 800}, {"width": 960, "height": 640}):
                    with tempfile.TemporaryDirectory(prefix="scm-browser-check-",
                            dir=Path(tempfile.gettempdir()).resolve(strict=True)) as temporary:
                        base = Path(temporary)
                        (base / ".synthetic-check").write_text("scm-browser-acceptance-v1", encoding="utf-8")
                        for restarted in (False, True):
                            with application(command, base) as (port, token):
                                check_browser(browser, port, token, viewport, restarted,
                                              screenshots if viewport["width"] == 1280 else None)
            finally:
                browser.close()
    except Exception as error:
        # Не выводим трассировку Playwright с заполненными полями доступа.
        print(f"Браузерная приёмка не пройдена. Этап — {_stage}. Тип — {type(error).__name__}.", file=sys.stderr)
        return 1
    print("Браузерная приёмка пройдена для двух размеров и двух запусков.")
    return 0


if __name__ == "__main__":
    # Windows CI может использовать cp1252 для перенаправленного вывода.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())
