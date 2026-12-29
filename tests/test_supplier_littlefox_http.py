import json
import threading
from email.utils import formatdate
from types import SimpleNamespace

import pytest

from supplier_purchase import СостояниеЗакупки, собрать_план_закупки
from supplier_purchase_journal import SQLiteЖурналЗакупок
from supplier_littlefox_http import ОшибкаПоставщика, LittleFoxКлиентЗакупки


def plan():
    return собрать_план_закупки(
        ключ_идемпотентности="shop-order_0001",
        товар_id=42,
        количество=2,
        цена_единицы_коп=19900,
        доступно=5,
        максимум_итого_коп=39800,
        client_order_id="local-0001",
    )


def order(status="delivered", *, order_id="LF-ORDER-1", delivery_data=None):
    data = {
        "id": order_id,
        "status": status,
        "product": {"id": 42},
        "quantity": 2,
        "total_kopeks": 39800,
    }
    if delivery_data is not None:
        data["delivery_data"] = delivery_data
    return {"ok": True, "data": data}


class HTTPResponse:
    def __init__(self, payload, status=201):
        self.status_code = status
        self.headers = {}
        self.body = json.dumps(payload).encode("utf-8")
        self.closed = False

    def iter_content(self, chunk_size):
        for start in range(0, len(self.body), chunk_size):
            yield self.body[start : start + chunk_size]

    def close(self):
        self.closed = True


def test_create_persists_operation_before_post_and_never_stores_delivery_data(tmp_path):
    path = tmp_path / "journal.sqlite"
    now = [100.0]
    journal = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    calls = []
    response = HTTPResponse(order(delivery_data="synthetic-secret|password"))

    def post(url, **kwargs):
        assert journal.получить(plan().ключ_идемпотентности).состояние.value == "processing"
        calls.append((url, kwargs))
        return response

    client = LittleFoxКлиентЗакупки(
        "synthetic-api-token", journal, post=post, разрешить_закупку=True,
    )
    result = client.создать(plan())

    assert result.состояние is СостояниеЗакупки.ВЫДАН
    assert result.данные_выдачи == "synthetic-secret|password"
    assert "synthetic-secret" not in repr(result)
    assert journal.получить(plan().ключ_идемпотентности).состояние.value == "delivered"
    assert b"synthetic-secret" not in path.read_bytes()
    assert len(calls) == 1
    url, request = calls[0]
    assert url == "https://littlefox-api.ru/api/v1/orders?currency=RUB"
    assert request["headers"]["Authorization"] == "Bearer synthetic-api-token"
    assert request["headers"]["Idempotency-Key"] == plan().ключ_идемпотентности
    assert request["json"] == plan().тело_для_запроса()
    assert request["allow_redirects"] is False
    assert response.closed


@pytest.mark.parametrize("http_date", [False, True])
def test_retry_after_429_is_persisted_and_blocks_recovery_after_restart(tmp_path, monkeypatch, http_date):
    import supplier_retry_after

    monkeypatch.setattr(supplier_retry_after, "time", SimpleNamespace(time=lambda: 100.0))
    now = [100.0]
    path = tmp_path / "journal.sqlite"
    journal = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    limited = HTTPResponse({"ok": False, "error": {"code": "rate_limit_exceeded"}}, status=429)
    limited.headers["Retry-After"] = formatdate(130, usegmt=True) if http_date else "30"
    with pytest.raises(ОшибкаПоставщика):
        LittleFoxКлиентЗакупки(
            "synthetic-api-token",
            journal,
            post=lambda *_args, **_kwargs: limited,
            разрешить_закупку=True,
        ).создать(plan())

    now[0] += 29
    reopened = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    assert reopened.получить(plan().ключ_идемпотентности).повторить_не_раньше == pytest.approx(130.0)
    calls = []
    client = LittleFoxКлиентЗакупки(
        "synthetic-api-token",
        reopened,
        post=lambda *_args, **_kwargs: (calls.append("POST"), HTTPResponse(order(delivery_data="fake-delivery")))[1],
        разрешить_закупку=True,
    )
    with pytest.raises(ОшибкаПоставщика, match="интервал"):
        client.восстановить(plan().ключ_идемпотентности)
    assert calls == []

    now[0] += 1
    assert client.восстановить(plan().ключ_идемпотентности).состояние is СостояниеЗакупки.ВЫДАН
    assert calls == ["POST"]


def test_retry_after_429_blocks_other_orders_for_the_same_api_key(tmp_path):
    now = [100.0]
    path = tmp_path / "journal.sqlite"
    journal = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    limited = HTTPResponse({"ok": False, "error": {"code": "rate_limit_exceeded"}}, status=429)
    limited.headers["Retry-After"] = "30"
    calls = []

    def post(url, **kwargs):
        calls.append(kwargs["json"]["client_order_id"])
        return limited

    first_client = LittleFoxКлиентЗакупки(
        "synthetic-api-token", journal, post=post, разрешить_закупку=True,
    )
    with pytest.raises(ОшибкаПоставщика):
        first_client.создать(plan())

    other_plan = собрать_план_закупки(
        ключ_идемпотентности="shop-order_0002",
        товар_id=42,
        количество=2,
        цена_единицы_коп=19900,
        доступно=5,
        максимум_итого_коп=39800,
        client_order_id="local-0002",
    )
    now[0] += 10
    reopened = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    other_client = LittleFoxКлиентЗакупки(
        "synthetic-api-token", reopened, post=post, разрешить_закупку=True,
    )
    with pytest.raises(ОшибкаПоставщика, match="отложен"):
        other_client.создать(other_plan)

    assert calls == ["local-0001"]


def test_unknown_post_result_is_journaled_and_replayed_with_same_key_after_interval(tmp_path):
    now = [100.0]
    journal = SQLiteЖурналЗакупок(tmp_path / "journal.sqlite", clock=lambda: now[0])
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        if len(calls) == 1:
            raise TimeoutError("synthetic timeout")
        return HTTPResponse(order(delivery_data="fake-delivery"))

    client = LittleFoxКлиентЗакупки(
        "synthetic-api-token", journal, post=post, разрешить_закупку=True,
    )
    with pytest.raises(ОшибкаПоставщика):
        client.создать(plan())
    assert journal.получить(plan().ключ_идемпотентности).состояние.value == "recovering"
    assert len(calls) == 1

    with pytest.raises(ОшибкаПоставщика, match="интервал"):
        client.восстановить(plan().ключ_идемпотентности)
    now[0] += 5
    result = client.восстановить(plan().ключ_идемпотентности)

    assert result.состояние is СостояниеЗакупки.ВЫДАН
    assert len(calls) == 2
    assert calls[0][1]["headers"]["Idempotency-Key"] == calls[1][1]["headers"]["Idempotency-Key"]
    assert calls[0][1]["json"] == calls[1][1]["json"] == plan().тело_для_запроса()


def test_known_provider_order_is_polled_with_get_and_no_earlier_than_five_seconds(tmp_path):
    now = [100.0]
    journal = SQLiteЖурналЗакупок(tmp_path / "journal.sqlite", clock=lambda: now[0])
    request = plan()
    journal.зарегистрировать(request)
    journal.обновить(
        request.ключ_идемпотентности,
        состояние=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
        заказ_id="LF-ORDER-1",
    )
    post_token = journal.занять_попытку(request.ключ_идемпотентности, минимальный_интервал_сек=0)
    journal.освободить_попытку(request.ключ_идемпотентности, post_token)
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return HTTPResponse(order(delivery_data="fake-delivery"), status=200)

    client = LittleFoxКлиентЗакупки("synthetic-api-token", journal, get=get)
    with pytest.raises(ОшибкаПоставщика, match="интервал"):
        client.восстановить(request.ключ_идемпотентности)
    assert calls == []

    now[0] += 5
    result = client.восстановить(request.ключ_идемпотентности)
    assert result.идентификатор == "LF-ORDER-1"
    assert result.состояние is СостояниеЗакупки.ВЫДАН
    assert len(calls) == 1
    assert calls[0][0] == "https://littlefox-api.ru/api/v1/orders/LF-ORDER-1?currency=RUB"
    assert "json" not in calls[0][1]


def test_documented_error_with_order_data_records_failure_without_leaking_message(tmp_path):
    journal = SQLiteЖурналЗакупок(tmp_path / "journal.sqlite")
    payload = {
        "ok": False,
        "error": {"code": "purchase_rejected", "message": "private provider message"},
        "data": {
            "id": "LF-ORDER-1",
            "status": "failed",
            "product": {"id": 42},
            "quantity": 2,
            "total_kopeks": 39800,
        },
    }
    client = LittleFoxКлиентЗакупки(
        "synthetic-api-token", journal,
        post=lambda *_args, **_kwargs: HTTPResponse(payload, status=409),
        разрешить_закупку=True,
    )

    result = client.создать(plan())

    assert result.состояние is СостояниеЗакупки.ОШИБКА
    assert journal.получить(plan().ключ_идемпотентности).состояние.value == "failed"
    assert "private provider message" not in str(result)


def test_mismatched_response_stays_recovering_and_keeps_provider_order_id(tmp_path):
    journal = SQLiteЖурналЗакупок(tmp_path / "journal.sqlite")
    payload = order("processing", order_id="LF-ORDER-1")
    payload["data"]["quantity"] = 1
    client = LittleFoxКлиентЗакупки(
        "synthetic-api-token", journal,
        post=lambda *_args, **_kwargs: HTTPResponse(payload),
        разрешить_закупку=True,
    )

    with pytest.raises(ОшибкаПоставщика):
        client.создать(plan())

    saved = journal.получить(plan().ключ_идемпотентности)
    assert saved.состояние.value == "recovering"
    assert saved.заказ_id == "LF-ORDER-1"


def test_http_redirect_is_rejected_without_following_it(tmp_path):
    journal = SQLiteЖурналЗакупок(tmp_path / "journal.sqlite")
    response = HTTPResponse(order(), status=302)
    calls = []
    client = LittleFoxКлиентЗакупки(
        "synthetic-api-token", journal,
        post=lambda *_args, **_kwargs: (calls.append("POST"), response)[1],
        разрешить_закупку=True,
    )

    with pytest.raises(ОшибкаПоставщика, match="Перенаправление"):
        client.создать(plan())

    assert calls == ["POST"]
    assert response.closed
    assert journal.получить(plan().ключ_идемпотентности).состояние.value == "recovering"


def test_oversized_http_response_is_rejected_before_body_is_read(tmp_path):
    journal = SQLiteЖурналЗакупок(tmp_path / "journal.sqlite")
    response = HTTPResponse(order())
    response.headers["Content-Length"] = str(2 * 1024 * 1024 + 1)
    client = LittleFoxКлиентЗакупки(
        "synthetic-api-token", journal,
        post=lambda *_args, **_kwargs: response,
        разрешить_закупку=True,
    )

    with pytest.raises(ОшибкаПоставщика, match="размер"):
        client.создать(plan())

    assert response.closed
    assert journal.получить(plan().ключ_идемпотентности).состояние.value == "recovering"


def test_client_timeout_must_fit_the_total_request_deadline(tmp_path):
    journal = SQLiteЖурналЗакупок(tmp_path / "journal.sqlite")
    with pytest.raises(ValueError, match="общий предел"):
        LittleFoxКлиентЗакупки("synthetic-api-token", journal, timeout=(60, 60))


def test_real_purchase_request_is_disabled_by_default(tmp_path):
    journal = SQLiteЖурналЗакупок(tmp_path / "journal.sqlite")
    calls = []
    client = LittleFoxКлиентЗакупки(
        "synthetic-api-token", journal,
        post=lambda *_args, **_kwargs: calls.append("called"),
    )

    with pytest.raises(ОшибкаПоставщика, match="отключено"):
        client.создать(plan())

    assert calls == []
    assert journal.количество() == 0


def test_unknown_order_recovery_post_is_disabled_by_default(tmp_path):
    journal = SQLiteЖурналЗакупок(tmp_path / "journal.sqlite")
    request = plan()
    journal.зарегистрировать(request)
    journal.обновить(
        request.ключ_идемпотентности,
        состояние=СостояниеЗакупки.ВОССТАНАВЛИВАЕТСЯ,
    )
    calls = []
    client = LittleFoxКлиентЗакупки(
        "synthetic-api-token", journal,
        post=lambda *_args, **_kwargs: calls.append("called"),
    )

    with pytest.raises(ОшибкаПоставщика, match="POST закупки отключён"):
        client.восстановить(request.ключ_идемпотентности)

    assert calls == []
    assert journal.получить(request.ключ_идемпотентности).состояние.value == "recovering"


def test_stale_prepared_snapshot_cannot_bypass_recovery_after_unknown_post(tmp_path):
    now = [100.0]
    path = tmp_path / "journal.sqlite"
    primary_journal = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    saved_snapshot = threading.Event()
    continue_registration = threading.Event()

    class DelayedRegistrationJournal(SQLiteЖурналЗакупок):
        def зарегистрировать(self, request):
            record = super().зарегистрировать(request)
            saved_snapshot.set()
            if not continue_registration.wait(timeout=5):
                raise TimeoutError("registration barrier timed out")
            return record

    delayed_journal = DelayedRegistrationJournal(path, clock=lambda: now[0])
    requests = []

    def first_post(*_args, **_kwargs):
        requests.append("first")
        raise TimeoutError("synthetic timeout")

    def second_post(*_args, **_kwargs):
        requests.append("second")
        return HTTPResponse(order())

    primary = LittleFoxКлиентЗакупки(
        "synthetic-api-token", primary_journal,
        post=first_post,
        разрешить_закупку=True,
    )
    delayed = LittleFoxКлиентЗакупки(
        "synthetic-api-token", delayed_journal,
        post=second_post,
        разрешить_закупку=True,
    )
    delayed_errors = []

    def delayed_create():
        try:
            delayed.создать(plan())
        except Exception as exc:
            delayed_errors.append(exc)

    worker = threading.Thread(target=delayed_create)
    worker.start()
    assert saved_snapshot.wait(timeout=2)
    with pytest.raises(ОшибкаПоставщика):
        primary.создать(plan())
    continue_registration.set()
    worker.join(timeout=3)

    assert not worker.is_alive()
    assert requests == ["first"]
    assert len(delayed_errors) == 1
    assert isinstance(delayed_errors[0], ОшибкаПоставщика)
    assert primary_journal.получить(plan().ключ_идемпотентности).состояние.value == "recovering"
