from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread
import time

import pytest

from services.plugin_subscriptions import PluginSubscriptions


class Staging:
    def __init__(self, path):
        self.trading_db = path
        self.entered = Event()
        self.release = Event()
        self.calls = 0
        self.result = {"обработано": 0, "состояние": "актуально"}

    def _verified_package(self, name, version, *, subscription):
        if (name, version, subscription) != ("example", "1.0.0", True):
            raise ValueError()

    def replay_events(self, name, version, *, limit):
        assert limit == 1
        self.calls += 1
        self.entered.set()
        assert self.release.wait(5)
        return self.result


@pytest.fixture
def staging(tmp_path):
    path = tmp_path / 'history.sqlite3'
    path.touch()
    return Staging(path)


def wait_state(service, state):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if service.status() and service.status()[0]['state'] == state:
            return
        time.sleep(.01)
    pytest.fail(f"Состояние не достигнуто: {service.status()}")


def test_explicit_start_stop_and_close_while_running(staging):
    service = PluginSubscriptions(lambda: staging, interval=1)
    assert service.status() == [] and staging.calls == 0
    service.start('example', '1.0.0')
    assert staging.entered.wait(3)
    service.stop('example', '1.0.0')
    assert service.status()[0]['state'] == 'останавливается'
    with pytest.raises(ValueError):
        service.start('example', '1.0.0')
    closer = Thread(target=service.close)
    closer.start()
    staging.release.set()
    closer.join(3)
    assert not closer.is_alive() and staging.calls == 1
    assert service.status()[0]['state'] == 'остановлена'
    with pytest.raises(ValueError):
        service.start('example', '1.0.0')
    service.close()


def test_concurrent_start_has_one_worker(staging):
    service = PluginSubscriptions(lambda: staging)
    def start():
        try:
            service.start('example', '1.0.0')
            return True
        except ValueError:
            return False
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            assert sum(pool.map(lambda _: start(), range(8))) == 1
        assert staging.entered.wait(3) and staging.calls == 1
    finally:
        staging.release.set()
        service.close()


def test_review_and_failure_stop_without_retry(staging, monkeypatch):
    service = PluginSubscriptions(lambda: staging, interval=1)
    staging.result = {'обработано': 0, 'состояние': 'требуется проверка'}
    staging.release.set()
    service.start('example', '1.0.0')
    wait_state(service, 'требуется проверка')
    assert staging.calls == 1
    def fail(*args, **kwargs):
        raise RuntimeError('private details')
    monkeypatch.setattr(staging, 'replay_events', fail)
    service.start('example', '1.0.0')
    wait_state(service, 'ошибка')
    assert 'private' not in str(service.status())
    service.close()


def test_review_can_be_skipped_only_for_matching_stopped_subscription(staging, monkeypatch):
    key = 'a' * 64
    staging.result = {'обработано': 0, 'состояние': 'требуется проверка', 'событие': key}
    staging.release.set()
    skipped = []
    monkeypatch.setattr(staging, 'skip_event', lambda *args: skipped.append(args), raising=False)
    service = PluginSubscriptions(lambda: staging)
    try:
        service.start('example', '1.0.0')
        wait_state(service, 'требуется проверка')
        assert service.status()[0]['review_key'] == key
        with pytest.raises(ValueError):
            service.skip_review('example', '1.0.0', 'b' * 64)
        with pytest.raises(ValueError):
            service.skip_review('other', '1.0.0', key)
        service.skip_review('example', '1.0.0', key)
        assert skipped == [('example', '1.0.0', key)]
        assert service.status() == [{'name': 'example', 'version': '1.0.0',
                                      'state': 'событие пропущено', 'processed': 0}]
        with pytest.raises(ValueError):
            service.skip_review('example', '1.0.0', key)
    finally:
        service.close()


def test_http_requires_auth_and_closes_service(staging, monkeypatch):
    import json
    import urllib.error
    import urllib.request
    from system_status import собрать_снимок
    from web_dashboard import создать_сервер

    service = PluginSubscriptions(lambda: staging)
    token = 'x' * 32
    server = создать_сервер(lambda: собрать_снимок([]), token, порт=0, подписки_модулей=service)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f'http://127.0.0.1:{server.server_port}/api/system/plugin-subscriptions'
    def request(data=None, authorized=True):
        headers = {'Content-Type': 'application/json'}
        if authorized:
            headers['Authorization'] = 'Bearer ' + token
        return urllib.request.urlopen(urllib.request.Request(url, headers=headers,
            data=json.dumps(data).encode() if data is not None else None), timeout=5)
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            request(authorized=False)
        assert error.value.code == 401
        with request() as response:
            assert json.load(response) == []
        with pytest.raises(urllib.error.HTTPError) as error:
            request({'name': '../bad', 'version': '1.0.0', 'action': 'start'})
        assert error.value.code == 409
        with request({'name': 'example', 'version': '1.0.0', 'action': 'start'}) as response:
            assert json.load(response)[0]['state'] == 'запущена'
        assert staging.entered.wait(3)
        with request({'name': 'example', 'version': '1.0.0', 'action': 'stop'}) as response:
            assert json.load(response)[0]['state'] == 'останавливается'
        staging.release.set()
        wait_state(service, 'остановлена')
        key = 'a' * 64
        staging.result = {'обработано': 0, 'состояние': 'требуется проверка', 'событие': key}
        skipped = []
        monkeypatch.setattr(staging, 'skip_event', lambda *args: skipped.append(args), raising=False)
        with request({'name': 'example', 'version': '1.0.0', 'action': 'start'}):
            pass
        wait_state(service, 'требуется проверка')
        with request() as response:
            assert json.load(response)[0]['review_key'] == key
        payload = {'name': 'example', 'version': '1.0.0', 'action': 'skip', 'key': key}
        with pytest.raises(urllib.error.HTTPError) as error:
            request(payload, authorized=False)
        assert error.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as error:
            request({**payload, 'key': 'b' * 64})
        assert error.value.code == 409
        with request(payload) as response:
            assert json.load(response)[0]['state'] == 'событие пропущено'
        assert skipped == [('example', '1.0.0', key)]
    finally:
        staging.release.set()
        server.shutdown()
        server.server_close()
        worker.join(3)
    with pytest.raises(ValueError):
        service.start('example', '1.0.0')

def test_active_subscription_prevents_dashboard_drain(staging, monkeypatch):
    from services.dashboard_activity import DashboardActivityGate
    import services.plugin_subscriptions as module
    gate = DashboardActivityGate()
    monkeypatch.setattr(module, "активность_панели", gate)
    service = PluginSubscriptions(lambda: staging, interval=1)
    try:
        service.start("example", "1.0.0")
        assert staging.entered.wait(3)
        assert not gate.try_drain()
    finally:
        staging.release.set()
        service.close()
    assert gate.try_drain()

def test_idle_subscription_does_not_block_drain_or_start_another_operation(staging, monkeypatch):
    from services.dashboard_activity import DashboardActivityGate
    import services.plugin_subscriptions as module
    gate = DashboardActivityGate()
    monkeypatch.setattr(module, "активность_панели", gate)
    service = PluginSubscriptions(lambda: staging, interval=1)
    try:
        service.start("example", "1.0.0")
        assert staging.entered.wait(3)
        assert not gate.try_drain()
        staging.release.set()
        deadline = time.monotonic() + 3
        while not gate.try_drain():
            assert time.monotonic() < deadline
            time.sleep(.01)
    finally:
        staging.release.set()
        service.close()
    assert staging.calls == 1
