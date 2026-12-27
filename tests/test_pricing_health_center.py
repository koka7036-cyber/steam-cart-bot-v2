"""Сигнал планировщика в общем центре состояния."""
import json
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from services.pricing_schedule import PricingScheduleStore
from system_status import собрать_снимок
from web_dashboard import создать_сервер


def test_local_status_reports_worker_without_starting_it(tmp_path):
    (tmp_path / 'listing_snapshots.py').touch()
    store = PricingScheduleStore(tmp_path)
    token = 'test-pricing-health-0123456789abcdef'
    server = создать_сервер(lambda: собрать_снимок([]), token, порт=0, хранилище_расписаний_цен=store)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f'http://127.0.0.1:{server.server_port}/api/status'

    def components():
        with urlopen(Request(url, headers={'Authorization': f'Bearer {token}'}), timeout=5) as response:
            data = json.load(response)
        return [c for c in data['компоненты'] if c['имя'] == 'Планировщик пробных цен']

    try:
        with pytest.raises(HTTPError) as error:
            urlopen(url, timeout=5)
        assert error.value.code == 401
        assert components()[0]['состояние'] == 'неизвестно'
        assert not (tmp_path / 'var').exists()
        now = int(time.time())
        store.worker_heartbeat('a' * 32, 5, now=now)
        assert components()[0]['состояние'] == 'ок'
        store.worker_heartbeat('a' * 32, 5, now=now - 100)
        assert components()[0]['состояние'] == 'предупреждение'
        store.worker_heartbeat('a' * 32, 5, stopped=True, now=now)
        assert 'остановка' in components()[0]['подробности']
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_unavailable_worker_does_not_break_status():
    from web_dashboard import _компонент_планировщика_цен

    class Unavailable:
        def worker_status(self):
            raise OSError('private path')

    component = _компонент_планировщика_цен(Unavailable())
    assert component['состояние'] == 'неизвестно'
    assert 'private' not in component['подробности']
