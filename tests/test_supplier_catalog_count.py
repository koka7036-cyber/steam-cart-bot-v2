import pytest

from services.seller_supplier_catalogs import SupplierCatalogStore


@pytest.fixture(params=['gengine', 'littlefox'])
def source(request):
    return request.param


@pytest.fixture
def store(tmp_path):
    (tmp_path / 'var').mkdir()
    return SupplierCatalogStore(tmp_path)


def catalog(size):
    offers = [
        dict(id=str(42 + index), name='Карта', price='10.50', stock=5)
        for index in range(size)
    ]
    return dict(count=size, currency='RUB', offers=offers)


@pytest.mark.parametrize('size', [0, 1, 2])
def test_replace_accepts_matching_integer_count(store, source, size):
    data = catalog(size)
    snapshot = store.replace(source, data)

    assert store.load(source) == snapshot
    assert type(snapshot['count']) is int
    assert snapshot['count'] == size
    assert snapshot['currency'] == data['currency']
    assert len(snapshot['offers']) == size
    for saved, original in zip(snapshot['offers'], data['offers']):
        for key, value in original.items():
            assert saved[key] == value


@pytest.mark.parametrize('size, count', [
    (0, False),
    (1, True),
    (0, 0.0),
    (1, 1.0),
    (1, 0),
    (0, 1),
    (1, -1),
    (1, '1'),
    (0, None),
])
def test_invalid_count_preserves_previous_snapshot(store, source, size, count):
    store.replace(source, catalog(2))
    previous = store.load(source)
    replacement = catalog(size)
    replacement['count'] = count

    with pytest.raises(ValueError):
        store.replace(source, replacement)

    assert store.load(source) == previous


def test_missing_count_preserves_previous_snapshot(store, source):
    store.replace(source, catalog(1))
    previous = store.load(source)
    replacement = catalog(0)
    del replacement['count']

    with pytest.raises(ValueError):
        store.replace(source, replacement)

    assert store.load(source) == previous
