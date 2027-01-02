"""При открытии панели браузер и запрос Playwright подключаются одновременно."""
from contextlib import ExitStack
import http.client
import json
from socket import create_connection
import threading

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер


def test_dashboard_accepts_browser_burst_before_worker_starts():
    # Шесть соединений браузера и отдельный запрос за финансовой сводкой.
    with создать_демо_сервер(порт=0) as server, ExitStack() as stack:
        connections = [stack.enter_context(create_connection(
            ("127.0.0.1", server.server_port), timeout=2)) for _ in range(7)]
        for connection in connections:
            connection.sendall((
                f"GET /api/finance?period=30d HTTP/1.0\r\nHost: 127.0.0.1:{server.server_port}\r\n"
                f"Authorization: Bearer {_ДЕМО_ТОКЕН}\r\n\r\n"
            ).encode("ascii"))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for connection in connections:
                with http.client.HTTPResponse(connection) as response:
                    response.begin()
                    assert response.status == 200
                    assert "выручка" in json.load(response)
        finally:
            server.shutdown()
            worker.join(timeout=3)
