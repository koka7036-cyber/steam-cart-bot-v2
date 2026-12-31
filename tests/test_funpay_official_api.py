import json
from email.message import Message
from types import SimpleNamespace

import pytest
import requests
from requests.adapters import BaseAdapter

from funpay_official_api import FunPayOfficialClient, FunPayReadError


class Response:
    def __init__(self, value=None, status=200, headers=None, raw=None):
        self.status_code = status
        self.headers = headers or {}
        self.raw_body = raw if raw is not None else json.dumps(value).encode()
        self.closed = False

    def iter_content(self, chunk_size):
        yield self.raw_body

    def close(self):
        self.closed = True


class Session:
    def __init__(self, *responses):
        self.cookies = requests.cookies.RequestsCookieJar()
        self.responses = list(responses)
        self.calls = []

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def close(self):
        pass


def ok(data):
    return Response({"status": "SUCCESS", "data": data})


def account():
    return {"user_id": 7, "username": "seller", "banned": False, "is_seller": True,
            "currency": "RUB", "balances": {"RUB": {"amount": "12.30"}},
            "session": {"csrf_token": "secret-csrf", "logout_url": "secret-url"}}


def order(uid="AB12"):
    return {"order_uid": uid, "status": "paid", "role": "seller", "currency": "RUB",
            "amount": "100.10", "buyer": {"user_id": 5}, "seller": {"user_id": 7},
            "game": {"game_id": 1, "name": "Game"}, "section": {"type_id": "lot", "local_id": 3},
            "created_at": "2026-01-01T00:00:00Z", "paid_at": "2026-01-01T00:00:00Z",
            "closed_at": None, "refunded_at": None, "partially_refunded_at": None,
            "type_data": {"offer_id": 42, "amount": "2", "secrets": [{"value": "secret-delivery"}]}}


def client(session, clock=lambda: 0):
    return FunPayOfficialClient("test-cookie", session=session, clock=clock, jitter=lambda: 0)


def test_cancelled_read_does_not_send_and_closes_partial_response():
    cancelled = [True]
    response = ok(account())
    session = Session(response)
    api = FunPayOfficialClient("test-cookie", session=session, cancelled=lambda: cancelled[0])
    with pytest.raises(FunPayReadError) as error:
        api.account()
    assert error.value.code == "cancelled" and not session.calls

    cancelled[0] = False
    def chunks(chunk_size):
        yield b'{'
        cancelled[0] = True
        yield b'}'
    response.iter_content = chunks
    with pytest.raises(FunPayReadError) as error:
        api.account()
    assert error.value.code == "cancelled" and response.closed


def test_account_is_projected_and_request_is_official():
    response = ok(account())
    session = Session(response)
    api = client(session)
    result = api.account()
    assert result == {"user_id": 7, "username": "seller", "banned": False, "is_seller": True,
                      "currency": "RUB", "balances": {"RUB": {"amount": "12.30"}}}
    assert "secret" not in repr(result)
    args, kwargs = session.calls[0]
    assert args == ("GET", "https://funpay.com/api/account/get")
    assert kwargs["headers"]["FunPay-Client"] == "SteamCartManager/3.0"
    assert kwargs["headers"]["Accept-Language"] == "ru"
    assert kwargs["allow_redirects"] is False
    assert session.cookies.get("golden_key", domain="funpay.com", path="/") == "test-cookie"
    assert response.closed


def test_orders_use_post_read_contract_and_remove_delivered_secrets():
    session = Session(ok({"AB12": order()}))
    result = client(session).orders(["AB12", "CD34"], include=("details", "review"))
    assert list(result) == ["AB12"]
    assert result["AB12"]["seller"]["user_id"] == 7
    assert result["AB12"]["type_data"] == {"offer_id": 42, "amount": "2"}
    assert "secret-delivery" not in repr(result)
    args, kwargs = session.calls[0]
    assert args == ("POST", "https://funpay.com/api/orders/get")
    assert kwargs["json"] == {"order_uids": ["AB12", "CD34"], "include": ["details", "review"]}


@pytest.mark.parametrize("uids", [[], ["A", "A"], ["../bad"], ["A"] * 101, [None]])
def test_invalid_order_ids_never_request(uids):
    session = Session()
    with pytest.raises(ValueError):
        client(session).orders(uids)
    assert not session.calls


def test_wrong_order_identity_is_not_accepted():
    session = Session(ok({"AB12": order("OTHER")}))
    with pytest.raises(FunPayReadError, match="некорректный") as error:
        client(session).orders(["AB12"])
    assert error.value.code == "response"


def test_catalog_is_game_catalog_not_seller_lots():
    session = Session(ok({"locale": "ru", "games": [{"game_id": 1, "name": "Игра", "extra": 9,
                         "sections": [{"type_id": "lot", "local_id": 2, "name": "Раздел"}]}]}))
    result = client(session).catalog()
    assert result["games"][0]["sections"][0]["name"] == "Раздел"
    assert "extra" not in result["games"][0]
    assert session.calls[0][0] == ("GET", "https://funpay.com/api/catalog/get")


@pytest.mark.parametrize("status,code", [(401, "auth"), (403, "auth"), (429, "rate_limit"),
                                         (500, "http"), (302, "http")])
def test_http_errors_backoff_and_no_sensitive_body(status, code):
    now = [0]
    response = Response(status=status, headers={"Retry-After": "60"}, raw=b"secret-error")
    session = Session(response, ok(account()))
    api = client(session, clock=lambda: now[0])
    with pytest.raises(FunPayReadError) as error:
        api.account()
    assert error.value.code == code and error.value.status == status
    assert error.value.retry_after == 60 and "secret" not in str(error.value)
    with pytest.raises(FunPayReadError) as paused:
        api.account()
    assert paused.value.code == "backoff" and len(session.calls) == 1
    now[0] = 60
    assert api.account()["user_id"] == 7
    assert response.closed


def test_network_and_invalid_payload_backoff_doubles():
    now = [0]
    session = Session(requests.Timeout("secret-cookie"), Response(raw=b"not-json"), ok(account()))
    api = client(session, clock=lambda: now[0])
    with pytest.raises(FunPayReadError) as error:
        api.account()
    assert error.value.code == "network" and error.value.retry_after == 5
    assert "secret-cookie" not in str(error.value)
    now[0] = 5
    with pytest.raises(FunPayReadError) as error:
        api.account()
    assert error.value.code == "response" and error.value.retry_after == 10
    now[0] = 15
    assert api.account()["user_id"] == 7


def test_partial_account_response_does_not_count_as_success():
    now = [0]
    api = client(Session(ok({"user_id": 7}), ok({"user_id": 7})), clock=lambda: now[0])
    with pytest.raises(FunPayReadError) as first:
        api.account()
    assert first.value.retry_after == 5
    now[0] = 5
    with pytest.raises(FunPayReadError) as second:
        api.account()
    assert second.value.retry_after == 10


def test_events_baseline_pagination_and_unknown_event():
    now = [0]
    first = {"events": [{"cursor": "c2", "type": "order.paid", "created_at": "now",
                         "order": {"order_uid": "AB12", "role": "seller"}},
                        {"cursor": "c3", "type": "future", "created_at": "now"}],
             "next_cursor": "c3", "has_more": True, "cursor_expired": False}
    second = {"events": [], "next_cursor": "c3", "has_more": False, "cursor_expired": False}
    session = Session(ok(first), ok(second))
    api = client(session, clock=lambda: now[0])
    page = api.events("c1")
    assert len(page["events"]) == 1 and page["has_more"]
    assert session.calls[0][1]["params"] == {"after": "c1"}
    with pytest.raises(FunPayReadError) as paused:
        api.events(page["next_cursor"])
    assert paused.value.code == "backoff"
    now[0] = 1
    assert api.events(page["next_cursor"])["events"] == []


def test_runner_only_submits_events_object_without_action():
    session = Session(Response({"objects": [{"type": "events", "id": "7", "tag": "abc", "data": True}],
                                "response": False}),
                      Response({"objects": [], "response": False}),
                      Response({"objects": [{"type": "events", "id": 7, "tag": "", "data": False}],
                                "response": False}))
    api = client(session)
    assert api.runner_events(7) == {"tag": "abc", "changed": True}
    args, kwargs = session.calls[0]
    assert args == ("POST", "https://funpay.com/runner/")
    assert set(kwargs["data"]) == {"objects"}
    assert json.loads(kwargs["data"]["objects"]) == [{"type": "events", "id": 7, "tag": ""}]
    assert kwargs["headers"]["X-Requested-With"] == "XMLHttpRequest"
    assert api.runner_events(7, "abc") is None
    assert api.runner_events(7) == {"tag": "", "changed": False, "reset_required": True}
    with pytest.raises(ValueError):
        api.runner_events(7, "00000000")


def test_runner_chat_reads_only_explicit_node_without_action():
    session = Session(Response({"objects": [{"type": "chat_node", "id": "users-1-2", "tag": "new",
                                             "data": {"messages": [{"id": 12, "text": "Привет"}]}}],
                                "response": False}),
                      Response({"objects": [], "response": False}),
                      Response({"objects": [{"type": "chat_node", "id": "users-1-2", "data": False}],
                                "response": False}))
    api = client(session)
    result = api.runner_chat("users-1-2", last_message=11, tag="old")
    assert result["tag"] == "new" and result["data"]["messages"][0]["id"] == 12
    args, kwargs = session.calls[0]
    assert args == ("POST", "https://funpay.com/runner/")
    assert set(kwargs["data"]) == {"objects"}
    assert json.loads(kwargs["data"]["objects"]) == [
        {"type": "chat_node", "id": "users-1-2", "tag": "old", "data": {"last_message": 11}}]
    assert api.runner_chat("users-1-2", last_message=12, tag="new") is None
    assert api.runner_chat("users-1-2", last_message=12, tag="new")["reset_required"]


@pytest.mark.parametrize("name,last,tag", [("../bad", 0, ""), ("users-1-2", -1, ""),
                                           ("users-1-2", True, ""), ("users-1-2", 0, "old"),
                                           ("users-1-2", 1, "00000000")])
def test_runner_chat_invalid_input_never_requests(name, last, tag):
    session = Session()
    with pytest.raises(ValueError):
        client(session).runner_chat(name, last_message=last, tag=tag)
    assert not session.calls


@pytest.mark.parametrize("body", [
    {"objects": [{"type": "chat_node", "id": "other", "tag": "x", "data": {}}], "response": False},
    {"objects": [{"type": "chat_node", "id": "users-1-2", "tag": "x", "data": {}}], "response": {}},
    {"objects": [{"type": "chat_node", "id": "users-1-2", "tag": "x", "data": True}], "response": False},
])
def test_runner_chat_malformed_response_fails_closed(body):
    with pytest.raises(FunPayReadError) as caught:
        client(Session(Response(body))).runner_chat("users-1-2")
    assert caught.value.code == "response"


def test_response_cookies_are_retained_by_requests_session():
    class Adapter(BaseAdapter):
        def __init__(self):
            self.prepared = []

        def send(self, request, **kwargs):
            self.prepared.append(request)
            response = requests.Response()
            response.status_code = 200
            response.request = request
            response.url = request.url
            response._content = json.dumps({"status": "SUCCESS", "data": account()}).encode()
            response._content_consumed = True
            message = Message()
            message.add_header("Set-Cookie", "session_extra=new-value; Path=/; Secure")
            response.raw = SimpleNamespace(_original_response=SimpleNamespace(msg=message), close=lambda: None)
            return response

        def close(self):
            pass

    session = requests.Session()
    adapter = Adapter()
    session.mount("https://funpay.com/", adapter)
    api = client(session)
    api.account()
    api.account()
    assert "golden_key=test-cookie" in adapter.prepared[0].headers["Cookie"]
    assert "session_extra=new-value" in adapter.prepared[1].headers["Cookie"]
    api.close()


@pytest.mark.parametrize("key", ["", "bad\r\nheader", "a;b", "a b"])
def test_invalid_cookie_rejected(key):
    with pytest.raises(ValueError):
        FunPayOfficialClient(key)
