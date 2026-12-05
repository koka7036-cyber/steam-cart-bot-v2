import json
import threading
import urllib.error
import urllib.request
import pytest

from dashboard_local import создать_локальный_сервер
from dashboard_logs import read_local_logs


def test_log_reader_masks_secrets_and_limits_output(tmp_path):
    (tmp_path / "bot_errors.log").write_text(
        "Authorization: Bearer syntheticBearerSecret012345\n"
        "SUPPLIER_TOKEN=syntheticSupplierSecret012345\n"
        "sessionid: syntheticSessionSecret012345\n"
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=syntheticTradeSecret012345\n"
        + "".join(f"строка-{index:03d}\n" for index in range(250)),
        encoding="utf-8",
    )
    (tmp_path / "unlisted.log").write_text("не показывать\n", encoding="utf-8")
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "launcher_start.log").write_text("не читать\n", encoding="utf-8")

    result = read_local_logs(tmp_path)

    assert [entry["имя"] for entry in result["журналы"]] == ["bot_errors.log"]
    entry = result["журналы"][0]
    rendered = "\n".join(entry["строки"])
    for secret in (
        "syntheticBearerSecret012345",
        "syntheticSupplierSecret012345",
        "syntheticSessionSecret012345",
        "syntheticTradeSecret012345",
    ):
        assert secret not in rendered
    assert len(entry["строки"]) == 200
    assert entry["строки"][0] == "строка-050"
    assert entry["строки"][-1] == "строка-249"
    assert len(rendered) < 200 * 4096


def test_log_reader_ignores_missing_or_non_allowlisted_files(tmp_path):
    (tmp_path / "private.log").write_text("не показывать\n", encoding="utf-8")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "bot_errors.log").write_text("не читать вложенное\n", encoding="utf-8")

    assert read_local_logs(tmp_path)["журналы"] == []


def test_log_reader_ignores_symlinks_outside_the_data_directory(tmp_path):
    outside = tmp_path.parent / f"{tmp_path.name}-outside.log"
    outside.write_text("secret outside root\n", encoding="utf-8")
    link = tmp_path / "bot_errors.log"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Создание символических ссылок недоступно в этой Windows-среде")

    assert read_local_logs(tmp_path)["журналы"] == []


def test_local_dashboard_logs_require_bearer_and_render_only_redacted_text(tmp_path):
    (tmp_path / "autostart_task.log").write_text(
        "Запуск; TG_TOKEN=syntheticTelegramSecret012345; <img src=x onerror=alert(1)>\n",
        encoding="utf-8",
    )
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="local-dashboard-logs-test-token-00001"
    )
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/logs"
    try:
        unauthenticated = urllib.request.Request(url)
        try:
            urllib.request.urlopen(unauthenticated, timeout=2)
            assert False, "Журналы не должны выдаваться без токена"
        except urllib.error.HTTPError as error:
            assert error.code == 401

        request = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {token}"}
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)

    line = payload["журналы"][0]["строки"][0]
    assert "syntheticTelegramSecret012345" not in line
    assert "[СКРЫТО]" in line
    assert "<img src=x onerror=alert(1)>" in line
    assert "полный_путь" not in payload["журналы"][0]


def test_log_api_rejects_file_path_query_parameters(tmp_path):
    (tmp_path / "autostart_task.log").write_text("безопасная строка\n", encoding="utf-8")
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="local-dashboard-logs-query-test-00001"
    )
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/logs?path=../../products.json",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        assert error.value.code == 503
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_log_reader_masks_control_sequences_and_truncates_long_lines(tmp_path):
    (tmp_path / "launcher_start.log").write_text(
        "до\x1b[31mкрасное\x1b[0m\x00" + "x" * 5000 + "\n", encoding="utf-8"
    )

    entry = read_local_logs(tmp_path)["журналы"][0]
    line = entry["строки"][0]

    assert "\x1b" not in line
    assert "\x00" not in line
    assert len(line) <= 4096
