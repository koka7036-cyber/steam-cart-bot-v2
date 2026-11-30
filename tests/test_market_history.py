from decimal import Decimal

import pytest

from market_history import ЗаписьИсторииРынка, загрузить_записи_истории, загрузить_историю, сохранить_снимок
from market_model import РыночноеПредложение, собрать_снимок_рынка


def entry(product="item", price="10", ts=100):
    snapshot = собрать_снимок_рынка(product, [РыночноеПредложение("FunPay", str(ts), product, price, "RUB")])
    return ЗаписьИсторииРынка(ts, snapshot)


def test_история_сохраняет_и_загружает_снимки(tmp_path):
    path = tmp_path / "history.json"
    сохранить_снимок(path, entry(price="10"))
    history = сохранить_снимок(path, entry(price="12", ts=200))
    loaded = загрузить_историю(path, "item")
    records = загрузить_записи_истории(path, "item")
    assert len(history.снимки) == 2
    assert loaded.последний.минимальная_цена == Decimal("12")
    assert loaded.изменение_за_период.изменение_минимальной_цены == Decimal("2")
    assert [record.timestamp for record in records] == [100, 200]


def test_история_ограничивает_размер_и_не_смешивает_товары(tmp_path):
    path = tmp_path / "history.json"
    for i in range(3):
        сохранить_снимок(path, entry(price=i + 1, ts=i + 1), максимум=2)
    assert len(загрузить_историю(path, "item").снимки) == 2
    assert загрузить_историю(path, "other") is None


def test_повреждённая_история_останавливает_загрузку(tmp_path):
    path = tmp_path / "history.json"
    path.write_text("{bad", encoding="utf-8")
    with pytest.raises(ValueError, match="повреждена"):
        загрузить_историю(path, "item")


@pytest.mark.parametrize(
    "contents",
    (
        b'{"entries":[],"entries":[]}',
        b'{"entries":[{"timestamp":100,"product_id":"item","offers":[{"source":"A","offer_id":"1","product_id":"item","price":"1","price":"2","currency":"RUB"}]}]}',
    ),
)
@pytest.mark.parametrize("operation", ("load", "save"))
def test_duplicate_market_history_json_keys_fail_closed_without_rewrite(tmp_path, contents, operation):
    path = tmp_path / "history.json"
    path.write_bytes(contents)

    with pytest.raises(ValueError, match="повреждена"):
        if operation == "load":
            загрузить_историю(path, "item")
        else:
            сохранить_снимок(path, entry(price="12", ts=200))

    assert path.read_bytes() == contents


@pytest.mark.parametrize("timestamp", (True, False))
def test_логический_timestamp_отклоняется_при_загрузке_и_сохранении(tmp_path, timestamp):
    path = tmp_path / "history.json"
    path.write_text(
        '{"entries":[{"timestamp":' + str(timestamp).lower()
        + ',"product_id":"item","offers":[]}]}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="повреждена"):
        загрузить_историю(path, "item")

    path.unlink()
    invalid_entry = ЗаписьИсторииРынка(
        timestamp, собрать_снимок_рынка("item", [])
    )
    with pytest.raises(ValueError, match="timestamp должен быть"):
        сохранить_снимок(path, invalid_entry)
    assert not path.exists()


@pytest.mark.parametrize("operation", ("load", "save"))
def test_история_рынка_отклоняет_неверный_utf8(tmp_path, operation):
    path = tmp_path / "history.json"
    path.write_bytes(b"\xff\xfe")

    with pytest.raises(ValueError, match="повреждена"):
        if operation == "load":
            загрузить_историю(path, "item")
        else:
            сохранить_снимок(path, entry(price="12", ts=200))


@pytest.mark.parametrize("operation", ("load", "save"))
def test_история_рынка_ограничивает_размер_при_чтении(tmp_path, monkeypatch, operation):
    import market_history

    path = tmp_path / "history.json"
    path.write_bytes(b" " * 9)
    monkeypatch.setattr(market_history, "MAX_MARKET_HISTORY_BYTES", 8)

    with pytest.raises(ValueError, match="повреждена"):
        if operation == "load":
            загрузить_историю(path, "item")
        else:
            сохранить_снимок(path, entry(price="12", ts=200))


def test_слишком_большой_снимок_не_перезаписывает_историю(tmp_path, monkeypatch):
    import market_history

    path = tmp_path / "history.json"
    сохранить_снимок(path, entry(price="10", ts=100))
    previous = path.read_bytes()
    monkeypatch.setattr(market_history, "MAX_MARKET_HISTORY_BYTES", 512)
    oversized = ЗаписьИсторииРынка(
        200,
        собрать_снимок_рынка(
            "item",
            [РыночноеПредложение("FunPay", "large", "item", "12", "RUB", продавец="x" * 2000)],
        ),
    )

    with pytest.raises(ValueError, match="превышает допустимый размер"):
        сохранить_снимок(path, oversized)

    assert path.read_bytes() == previous
