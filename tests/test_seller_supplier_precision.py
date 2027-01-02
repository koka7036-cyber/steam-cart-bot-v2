import pytest

from services.seller_studio import SellerStudio, calculate
from services.seller_supplier_catalogs import SupplierCatalogStore
from services.seller_workspace import SellerWorkspace, initialize_workspace


@pytest.fixture
def store(tmp_path):
    (tmp_path / 'var').mkdir()
    return SupplierCatalogStore(tmp_path)


def catalog(price):
    return dict(count=1, currency='RUB', offers=[dict(id='42', name='Карта', price=price, stock=5)])


@pytest.mark.parametrize('source', ['gengine', 'littlefox'])
@pytest.mark.parametrize('cost, profit, minimum', [
    ('0.00000001', '200000.00', '0.01'),
    ('1.23456789', '76543.21', '1.24'),
    ('1.23000001', '77000.00', '1.24'),
    ('1.23456', '76544.00', '1.24'),
    ('1.2', '80000.00', '1.20'),
])
def test_purchase_price_round_trip(store, source, cost, profit, minimum):
    assert store.replace(source, catalog(cost))['offers'][0]['price'] == cost
    offer = store.load(source)['offers'][0]
    assert offer['price'] == cost
    result = calculate(offer['price'], '2', '0', '0', 100000)
    assert result['profit'] == profit
    assert result['minimum'] == minimum


@pytest.mark.parametrize('source', ['gengine', 'littlefox'])
def test_upper_price_limit(store, source):
    limit = '1000000000'
    offer = store.replace(source, catalog(limit))['offers'][0]
    assert offer['price'] == limit
    assert calculate(offer['price'], limit, '0', '0', 1)['profit'] == '0.00'


@pytest.mark.parametrize('source', ['gengine', 'littlefox'])
@pytest.mark.parametrize('cost', ['0', '0.00000000', '-1', '1e-8', '1E+0', '1.000000000', '1000000000.00000001', 1])
def test_invalid_purchase_price(store, source, cost):
    with pytest.raises(ValueError):
        store.replace(source, catalog(cost))
    with pytest.raises(ValueError):
        calculate(cost, '2', '0', '0', 1)


def test_four_decimal_inputs():
    result = calculate('1', '2.0001', '0.0001', '0.0001', 1)
    assert result['minimum'] == '1.01'


@pytest.mark.parametrize('field', ['price', 'fee', 'margin'])
@pytest.mark.parametrize('value', ['0.00001', '1.00000', '-1', '1e0', 1])
def test_invalid_studio_input(field, value):
    inputs = dict(cost='1', price='2', fee='0', margin='0', quantity=1)
    inputs[field] = value
    with pytest.raises(ValueError):
        calculate(**inputs)


@pytest.mark.parametrize('price, fee, margin', [
    ('0', '0', '0'),
    ('0.0000', '0', '0'),
    ('1000000000.0001', '0', '0'),
    ('2', '99.9999', '0.0001'),
])
def test_studio_limits(price, fee, margin):
    with pytest.raises(ValueError):
        calculate('1', price, fee, margin, 1)


@pytest.mark.parametrize('source', ['gengine', 'littlefox'])
def test_proposal_after_restart_retains_exact_unit_cost(tmp_path, source):
    root = initialize_workspace(tmp_path / 'store', isolated=True)
    SupplierCatalogStore(root).replace(source, catalog('0.00000001'))
    data = dict(source=source, offer='42', lot='', name='Карта', description='Проверка',
                price='1', fee='0', margin='0', quantity=1)
    workspace = SellerWorkspace(root, isolated=True)
    try:
        SellerStudio(workspace).save(data, confirmed=True)
    finally:
        workspace.close()

    reopened = SellerWorkspace(root, isolated=True)
    try:
        proposal, = SellerStudio(reopened).list()
        preview = proposal['preview']
        assert preview['offer']['price'] == '0.00000001'
        assert preview['figures']['total'] == '0.00000001'
        assert preview['figures']['minimum'] == '0.01'
        studio = SellerStudio(reopened)
        applied, = studio.apply_local(proposal['id'], confirmed=True)
        local = studio.preview(dict(data, source='local', offer=applied['product']))
        assert local['offer']['price'] == '0.00000001'
        assert local['figures'] == preview['figures']
    finally:
        reopened.close()
