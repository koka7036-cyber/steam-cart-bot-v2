from hashlib import sha256

import pytest

from plugin_registry import (
    МанифестМодуля,
    ОшибкаМодуля,
    РеестрМодулей,
    УровеньДоверия,
)


def manifest(**changes):
    values = {
        "название": "catalog",
        "версия": "1.0.0",
        "автор_источник": "test",
        "контрольная_сумма": "a" * 64,
        "совместимая_версия_проекта": ">=2.0",
    }
    values.update(changes)
    return МанифестМодуля(**values)


def test_registers_manifest_and_verifies_file(tmp_path):
    path = tmp_path / "module.bin"
    path.write_bytes(b"module bytes")
    item = manifest(контрольная_сумма=sha256(b"module bytes").hexdigest())
    registry = РеестрМодулей()
    registry.зарегистрировать(item)
    assert registry.проверить_файл("catalog", path)


def test_rejects_blocked_duplicate_and_missing_dependency():
    registry = РеестрМодулей()
    with pytest.raises(ОшибкаМодуля):
        registry.зарегистрировать(manifest(уровень_риска=УровеньДоверия.ЗАБЛОКИРОВАН))
    registry.зарегистрировать(manifest())
    with pytest.raises(ОшибкаМодуля):
        registry.зарегистрировать(manifest())
    with pytest.raises(ОшибкаМодуля):
        registry.зарегистрировать(manifest(название="other", зависимости=("missing",)))


@pytest.mark.parametrize("право", ["secrets.read", "financial.write", "marketplace.write"])
def test_rejects_sensitive_permissions_by_default(право):
    with pytest.raises(ОшибкаМодуля):
        РеестрМодулей().зарегистрировать(manifest(права=(право,)))


def test_invalid_checksum_is_rejected():
    with pytest.raises(ОшибкаМодуля):
        manifest(контрольная_сумма="bad")


@pytest.mark.parametrize("field", ["права", "зависимости", "журнал_изменений"])
def test_manifest_rejects_string_where_tuple_of_items_is_required(field):
    with pytest.raises(ОшибкаМодуля, match="должны быть кортежами"):
        manifest(**{field: "x"})
