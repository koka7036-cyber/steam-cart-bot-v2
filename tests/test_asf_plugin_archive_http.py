"""Проверка загрузки ZIP ASF через локальный API."""
import hashlib
import io
import json
import threading
import urllib.error
import urllib.request
import zipfile

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from services.asf_plugin_archive_review import MAX_PLUGIN_ARCHIVE_BYTES
from services.asf_plugin_update_plan import _CANDIDATES


def test_archive_review_http_is_authenticated_bounded_and_read_only(monkeypatch, tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("plugins/ASFEnhance.dll", b"synthetic assembly")
    data = buffer.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    monkeypatch.setitem(_CANDIDATES[("asfenhance", "3.0.0.6")], "sha256", digest)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}/api/steam/asf-plugin-archive-review"

    def request(body=data, token=_ДЕМО_ТОКЕН, content_type="application/zip", name="ASFEnhance",
                version="3.0.0.6", length=None, query=""):
        headers = {"Authorization": f"Bearer {token}", "Content-Type": content_type,
                   "X-ASF-Plugin-Name": name, "X-ASF-Plugin-Version": version}
        if length is not None:
            headers["Content-Length"] = str(length)
        req = urllib.request.Request(base + query, data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, None

    try:
        assert request(token="invalid")[0] == 401
        code, result = request()
        assert code == 200 and result["sha256"] == digest
        assert result["название"] == "ASFEnhance" and result["файлов"] == 1
        assert result["разрешено_исполнение"] is False
        assert request(body=data + b"x")[0] == 400
        assert request(content_type="application/octet-stream")[0] == 400
        assert request(name="../ASFEnhance")[0] == 400
        assert request(version="3.0.0.6/extra")[0] == 400
        assert request(length=MAX_PLUGIN_ARCHIVE_BYTES + 1)[0] == 400
        assert request(query="?install=1")[0] == 400
        assert not list(tmp_path.iterdir())
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
