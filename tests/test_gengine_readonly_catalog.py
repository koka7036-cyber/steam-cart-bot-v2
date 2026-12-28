"""Проверки ручного чтения G-Engine без сети и ключей."""
import json
from pathlib import Path

import pytest

from scripts import fetch_gengine_catalog as cli
from services.gengine_readonly_catalog import GEngineCatalogError, GEngineReadOnlyCatalog


def product(n):
    return {"id": n, "name": f"Ключ {n}", "private": "do-not-export", "denominations": [
        {"id": n + 1000, "amount": "10.5", "unit": "USD", "activation_required": False,
         "listings": [{"id": n + 2000, "price": "12.34", "stock": 2,
                       "delivery_seconds": 30, "stability": "99.5", "secret": "do-not-export"}]}]}


def page(start, count, total):
    return {"offset": start, "limit": 100, "total": total,
            "items": [product(n + 1) for n in range(start, start + count)]}


class Response:
    def __init__(self, value=None, *, status=200, raw=None, headers=None):
        self.status_code = status
        self.headers = headers or {}
        self.raw = raw if raw is not None else json.dumps(value).encode()
        self.closed = False

    def iter_content(self, chunk_size):
        for pos in range(0, len(self.raw), chunk_size):
            yield self.raw[pos:pos + chunk_size]

    def close(self):
        self.closed = True


def test_pagination_is_readonly_and_snapshot_is_allowlisted():
    responses = [Response(page(0, 100, 101)), Response(page(100, 1, 101))]
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return responses[len(calls) - 1]

    result = GEngineReadOnlyCatalog("fake-key", "RUB", access_confirmed=True, get=get).snapshot()
    assert [p["offset"] for p in result] == [0, 100]
    assert all(r.closed for r in responses)
    assert all(url == "https://api.g-engine.net/v2.1/keys/storefront" for url, _ in calls)
    assert [kw["params"]["offset"] for _, kw in calls] == [0, 100]
    assert all(kw["allow_redirects"] is False and kw["stream"] is True for _, kw in calls)
    assert all(kw["headers"] == {"X-API-Key": "fake-key"} for _, kw in calls)
    assert "do-not-export" not in json.dumps(result)
    assert result[0]["items"][0]["denominations"][0]["listings"][0]["price"] == "12.34"


@pytest.mark.parametrize("key,currency,confirmed", [
    ("fake-key", "RUB", False), ("", "RUB", True), ("a b", "RUB", True),
    ("ключ", "RUB", True), ("fake-key", "", True), ("fake-key", "rub", True),
])
def test_invalid_configuration_never_calls_network(key, currency, confirmed):
    def forbidden(*args, **kwargs):
        pytest.fail("Запрос не должен выполняться")

    with pytest.raises(GEngineCatalogError):
        GEngineReadOnlyCatalog(key, currency, access_confirmed=confirmed, get=forbidden)


@pytest.mark.parametrize("response", [
    Response(status=302), Response(status=429), Response(status=500),
    Response(raw=b'{"total":1,"total":2}'),
    Response(raw=b'{"x":NaN}'),
    Response(raw=b"x" * (2 * 1024 * 1024 + 1)),
    Response(raw=b"{}", headers={"Content-Length": "99999999"}),
])
def test_bad_responses_are_closed_without_retry(response):
    calls = []

    def get(*args, **kwargs):
        calls.append(1)
        return response

    with pytest.raises(GEngineCatalogError):
        GEngineReadOnlyCatalog("fake-key", "RUB", access_confirmed=True, get=get).snapshot()
    assert response.closed and len(calls) == 1


@pytest.mark.parametrize("second", [page(100, 1, 102), page(99, 1, 101), page(100, 0, 101)])
def test_inconsistent_pagination_is_rejected(second):
    responses = iter([Response(page(0, 100, 101)), Response(second)])
    with pytest.raises(GEngineCatalogError):
        GEngineReadOnlyCatalog("fake-key", "RUB", access_confirmed=True,
                               get=lambda *a, **k: next(responses)).snapshot()


def test_transport_errors_do_not_expose_key():
    def get(*args, **kwargs):
        raise RuntimeError("fake-secret")

    with pytest.raises(GEngineCatalogError) as error:
        GEngineReadOnlyCatalog("fake-secret", "RUB", access_confirmed=True, get=get).snapshot()
    assert "fake-secret" not in str(error.value)


def test_cli_saves_only_new_project_file(tmp_path):
    pages = [page(0, 1, 1)]
    target = cli._write_snapshot(tmp_path, "catalog-001.json", pages)
    assert target == tmp_path / "var" / "gengine-snapshots" / "catalog-001.json"
    assert json.loads(target.read_text(encoding="utf-8")) == pages
    with pytest.raises(FileExistsError):
        cli._write_snapshot(tmp_path, "catalog-001.json", pages)


@pytest.mark.parametrize("name", ["../bad.json", "CON.json", "x/y.json", "x.txt", "a\\b.json"])
def test_cli_rejects_unsafe_names(tmp_path, name):
    with pytest.raises(ValueError):
        cli._write_snapshot(tmp_path, name, [])
    assert not (tmp_path / "var").exists()
