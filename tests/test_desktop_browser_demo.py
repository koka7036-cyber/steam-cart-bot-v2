import http.client
import os
from pathlib import Path
from queue import Queue
import threading

import pytest

import desktop_app
from desktop_browser_demo import BrowserDemoSession


def test_browser_demo_serves_dashboard_and_stops_without_credentials():
    ready = Queue()
    result = []

    def serve():
        session = BrowserDemoSession(desktop_app.создать_демо_сервер(порт=0))
        ready.put(session)
        result.append(session.serve(lambda _: True))

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    session = ready.get(timeout=5)
    connection = http.client.HTTPConnection("127.0.0.1", session.server.server_port, timeout=5)

    def request(method, path, headers=None):
        connection.request(method, path, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.read()

    try:
        status, page = request("GET", "/")
        assert status == 200 and b"/__browser_demo/session.js" in page
        status, script = request("GET", "/__browser_demo/session.js")
        assert status == 200 and "Завершить демо" in script.decode()
        assert request("POST", "/__browser_demo/stop")[0] == 403
        headers = {"Origin": session.address, "X-Demo-Session": session._token}
        assert request("POST", "/__browser_demo/ping", headers)[0] == 200
        assert request("POST", "/__browser_demo/stop", {**headers, "Origin": "https://example.org"})[0] == 403
        assert request("POST", "/__browser_demo/stop", headers)[0] == 200
    finally:
        connection.close()
        worker.join(timeout=5)
    assert not worker.is_alive() and result == [0]


def test_browser_demo_closes_when_browser_cannot_open():
    server = desktop_app.создать_демо_сервер(порт=0)
    session = BrowserDemoSession(server)
    assert session.serve(lambda _: False) == 1
    assert server.socket.fileno() == -1


def test_browser_demo_handles_browser_error():
    import webbrowser

    def fail(_):
        raise webbrowser.Error("Браузер недоступен")

    server = desktop_app.создать_демо_сервер(порт=0)
    assert BrowserDemoSession(server).serve(fail) == 1
    assert server.socket.fileno() == -1


def test_browser_demo_in_chromium():
    if not os.environ.get("DASHBOARD_BROWSER_TESTS"):
        pytest.skip("Проверка Chromium запускается отдельно")
    from playwright.sync_api import expect, sync_playwright

    ready = Queue()
    result = []

    def serve():
        session = BrowserDemoSession(desktop_app.создать_демо_сервер(порт=0))
        ready.put(session)
        result.append(session.serve(lambda _: True))

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    session = ready.get(timeout=10)
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=os.environ.get("DASHBOARD_BROWSER_EXECUTABLE") or None)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(session.address)
            stop = page.get_by_role("button", name="Завершить демо")
            expect(stop).to_be_visible()
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                folder.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(folder / "browser-demo.png"))
            stop.click()
            expect(page.locator("body")).to_contain_text("Деморежим завершён")
            browser.close()
    finally:
        session._stop.set()
        worker.join(timeout=5)
    assert not worker.is_alive() and result == [0]


def test_browser_demo_rejects_local_and_service_modes():
    for mode in ("--local", "--diagnose-startup", "--smoke-check"):
        with pytest.raises(SystemExit) as exc:
            desktop_app.main(["--browser-demo", mode])
        assert exc.value.code == 2
