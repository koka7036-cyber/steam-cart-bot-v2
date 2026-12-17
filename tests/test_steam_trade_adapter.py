"""Проверки Steam adapter на фиктивных транспортных ответах."""

from services.steam_trade_response import РезультатОтветаSteam


class _Ответ:
    def __init__(self, status_code, body=None, error=None):
        self.status_code = status_code
        self._body = body
        self._error = error

    def json(self):
        if self._error is not None:
            raise self._error
        return self._body


class _Transport:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def send_offer_form(self, *, data, cookies, headers):
        self.calls.append((data, cookies, headers))
        return self.response


def _adapter_type():
    from services.steam_trade_adapter import SteamTradeAdapter

    return SteamTradeAdapter


def test_adapter_classifies_success_and_keeps_transport_single_shot():
    transport = _Transport(_Ответ(200, {"tradeofferid": "123456"}))
    adapter = _adapter_type()(transport)
    data = {"synthetic": "form"}
    cookies = {"sessionid": "synthetic-session"}
    headers = {"Referer": "https://example.invalid/trade"}

    result = adapter.create_offer(data=data, cookies=cookies, headers=headers)

    assert result == РезультатОтветаSteam("created", "", "123456")
    assert transport.calls == [(data, cookies, headers)]


def test_adapter_does_not_parse_ambiguous_server_response_or_retry():
    response = _Ответ(503, error=AssertionError("body must stay unread"))
    transport = _Transport(response)
    adapter = _adapter_type()(transport)

    result = adapter.create_offer(data={}, cookies={}, headers={})

    assert result.исход == "unknown"
    assert result.offer_id is None
    assert len(transport.calls) == 1


def test_adapter_classifies_json_parser_errors_without_leaking_provider_text():
    transport = _Transport(_Ответ(200, error=RuntimeError("synthetic-secret-response")))
    adapter = _adapter_type()(transport)

    result = adapter.create_offer(data={}, cookies={}, headers={})

    assert result.исход == "unknown"
    assert "synthetic-secret-response" not in result.сообщение
    assert len(transport.calls) == 1


def test_adapter_classifies_transport_failure_as_unknown_without_retry_or_leak():
    class _FailingTransport:
        def __init__(self):
            self.calls = 0

        def send_offer_form(self, *, data, cookies, headers):
            self.calls += 1
            raise TimeoutError("synthetic-session-secret")

    transport = _FailingTransport()
    adapter = _adapter_type()(transport)

    result = adapter.create_offer(data={}, cookies={}, headers={})

    assert result.исход == "unknown"
    assert result.offer_id is None
    assert "synthetic-session-secret" not in result.сообщение
    assert transport.calls == 1


def test_adapter_surfaces_pre_http_safety_refusal_without_unknown_result():
    class _DisabledTransport:
        def send_offer_form(self, *, data, cookies, headers):
            raise PermissionError("Отправка реальных Steam Trade Offer выключена")

    adapter = _adapter_type()(_DisabledTransport())
    try:
        adapter.create_offer(data={}, cookies={}, headers={})
    except PermissionError as error:
        assert "Steam Trade Offer выключена" in str(error)
    else:
        raise AssertionError("Запрет до HTTP не должен маскироваться как неизвестный исход")
