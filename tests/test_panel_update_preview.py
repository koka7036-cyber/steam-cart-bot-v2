import json
import urllib.error
import urllib.request
from threading import Thread

import pytest
import requests

from services.panel_update_preview import PANEL_VERSION, preview_panel_update
from system_status import собрать_снимок
from web_dashboard import создать_сервер


def release(version, edition="playerok", **changes):
    return {
        "tag_name": "scm-v" + version, "draft": False, "prerelease": False,
        "assets": [{"name": f"SteamCartManager-{version}-{edition}.zip",
                    "state": "uploaded", "digest": "sha256:" + "A" * 64}],
        **changes,
    }


def test_selects_latest_complete_matching_release():
    releases = [release("3.0.2"), release("3.0.10"), release("4.0.0", "standard"),
                release("5.0.0", draft=True), release("6.0.0", prerelease=True)]
    result = preview_panel_update("playerok", fetch_releases=lambda: releases)
    assert result == {"установлено": PANEL_VERSION, "версия": "3.0.10", "состояние": "доступно",
                      "пакет": "SteamCartManager-3.0.10-playerok.zip", "sha256": "a" * 64}


@pytest.mark.parametrize("bad", [
    release("3.0.1", assets=[]),
    release("3.0.1", assets=[{"name": "SteamCartManager-3.0.1-playerok.zip", "state": "uploaded"}]),
    release("3.0.1", tag_name="v3.0.1"),
    release("3.0.1", assets=[{"name": "SteamCartManager-3.0.1-playerok.zip", "state": "new",
                              "digest": "sha256:" + "a" * 64}]),
])
def test_unverified_assets_are_not_offered(bad):
    assert preview_panel_update("playerok", fetch_releases=lambda: [bad])["состояние"] == "нет пакета"


def test_transport_errors_are_sanitized():
    def failed():
        raise requests.Timeout("private detail")

    result = preview_panel_update("standard", fetch_releases=failed)
    assert result["состояние"] == "недоступно"
    assert "private detail" not in repr(result)


def test_preview_endpoint_requires_auth_and_rejects_parameters():
    token = "a" * 32
    server = создать_сервер(
        lambda: собрать_снимок([]), token, порт=0,
        поставщик_обновления_панели=lambda: preview_panel_update("standard", fetch_releases=lambda: []),
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/system/panel-update-preview"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=5)
        assert error.value.code == 401
        headers = {"Authorization": "Bearer " + token}
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=5) as response:
            assert json.load(response)["состояние"] == "нет пакета"
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(urllib.request.Request(url + "?url=other", headers=headers), timeout=5)
        assert error.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
