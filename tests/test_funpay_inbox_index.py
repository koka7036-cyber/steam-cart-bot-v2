"""Локальный индекс чатов не раскрывает данные покупателей и не обращается к сети."""
import json
import os

import pytest

from services import funpay_inbox_index as index


def order(number, chat, updated=None, created=None):
    return {"key": f"fp-order-{number}", "funpay_order_number": number, "node_id": chat,
            "updated_at": updated, "created_at": created, "buyer": "private-buyer", "notes": ["private-note"]}


def write(path, rows):
    path.write_text(json.dumps({"orders": rows}), encoding="utf-8")


def test_missing_and_empty_ledger_are_distinguished(tmp_path):
    path = tmp_path / "funpay_orders.json"
    assert index.прочитать_индекс_чатов_funpay(path) == {"источник": "нет_файла", "чаты": []}
    write(path, {})
    assert index.прочитать_индекс_чатов_funpay(path) == {"источник": "локальный_журнал", "чаты": []}


def test_groups_only_matching_orders_and_never_exposes_buyer_data(tmp_path):
    path = tmp_path / "funpay_orders.json"
    rows = {f"fp-order-{n}": order(n, chat, updated, created) for n, chat, updated, created in (
        ("AAAA", "123", 20, 1), ("BBBB", "123", None, 25), ("CCCC", "456", 25, 1),
        ("DDDD", "789", None, None), ("EEEE", "012", 90, 1), ("FFFF", "１２３", 90, 1),
        ("GGGG", "1" * 16, 90, 1), ("HHHH", 123, 90, 1),
    )}
    rows["wrong"] = order("IIII", "555", 100)
    rows["fp-order-JJJJ"] = {**order("JJJJ", "555", 100), "key": "wrong"}
    rows["fp-order-bad"] = order("bad", "555", 100)
    rows["other"] = None
    write(path, rows)
    result = index.прочитать_индекс_чатов_funpay(path)
    assert result == {"источник": "локальный_журнал", "чаты": [
        {"чат_id": "123", "заказы": ["BBBB", "AAAA"], "число_заказов": 2, "изменено": 25},
        {"чат_id": "456", "заказы": ["CCCC"], "число_заказов": 1, "изменено": 25},
        {"чат_id": "789", "заказы": ["DDDD"], "число_заказов": 1, "изменено": None},
    ]}
    assert "private" not in json.dumps(result)


def test_limits_and_stable_order(tmp_path):
    path = tmp_path / "funpay_orders.json"
    rows = {}
    for i in range(50):
        number = f"A{i:03}"
        rows[f"fp-order-{number}"] = order(number, str(i + 1), i + 1)
    for i in range(25):
        number = f"B{i:03}"
        rows[f"fp-order-{number}"] = order(number, "50", 100 + i)
    write(path, dict(reversed(list(rows.items()))))
    result = index.прочитать_индекс_чатов_funpay(path)["чаты"]
    assert len(result) == 24
    assert result[0]["чат_id"] == "50" and result[0]["число_заказов"] == 26
    assert len(result[0]["заказы"]) == 20 and result[0]["заказы"][0] == "B024"
    assert result[1]["чат_id"] == "49"
    write(path, rows)
    assert index.прочитать_индекс_чатов_funpay(path)["чаты"] == result


@pytest.mark.parametrize("raw", [b"{", b'{"orders":{},"orders":{}}', b"[]", b'{"orders":null}', b"\xff"],
                         ids=["broken", "duplicate", "array", "null-orders", "encoding"])
def test_corrupt_ledger_fails_closed(tmp_path, raw):
    path = tmp_path / "funpay_orders.json"
    path.write_bytes(raw)
    with pytest.raises(ValueError, match="недоступен или повреждён"):
        index.прочитать_индекс_чатов_funpay(path)
    assert path.read_bytes() == raw


def test_changed_file_is_rejected(tmp_path, monkeypatch):
    path = tmp_path / "funpay_orders.json"
    write(path, {})
    original_fdopen = os.fdopen

    class ChangedStream:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.stream.close()

        def fileno(self):
            return self.stream.fileno()

        def read(self, size):
            raw = self.stream.read(size)
            write(path, {"fp-order-AAAA": order("AAAA", "123", 20)})
            return raw

    monkeypatch.setattr(index.os, "fdopen", lambda *a, **kw: ChangedStream(original_fdopen(*a, **kw)))
    with pytest.raises(ValueError):
        index.прочитать_индекс_чатов_funpay(path)


def test_substituted_descriptor_is_rejected_even_when_path_is_unchanged(tmp_path, monkeypatch):
    path = tmp_path / "funpay_orders.json"
    other = tmp_path / "other.json"
    write(path, {})
    write(other, {"fp-order-AAAA": order("AAAA", "123", 20)})
    original_open = os.open

    def substitute(target, flags, *args, **kwargs):
        assert target == path
        return original_open(other, flags, *args, **kwargs)

    monkeypatch.setattr(index.os, "open", substitute)
    with pytest.raises(ValueError):
        index.прочитать_индекс_чатов_funpay(path)

def test_links_are_rejected(tmp_path):
    original = tmp_path / "original.json"
    write(original, {})
    path = tmp_path / "funpay_orders.json"
    try:
        path.symlink_to(original)
    except OSError:
        pytest.skip("Нет разрешения на символические ссылки")
    with pytest.raises(ValueError):
        index.прочитать_индекс_чатов_funpay(path)
    path.unlink()
    try:
        os.link(original, path)
    except OSError:
        pytest.skip("Нет поддержки жёстких ссылок")
    with pytest.raises(ValueError):
        index.прочитать_индекс_чатов_funpay(path)


def test_wrong_path_or_missing_directory_is_not_an_empty_ledger(tmp_path):
    for path in (tmp_path / "other.json", tmp_path / "missing" / "funpay_orders.json"):
        with pytest.raises(ValueError):
            index.прочитать_индекс_чатов_funpay(path)
