from supplier_http import HTTPНастройкиПоставщика, безопасное_описание


def test_supplier_description_never_leaks_token_or_query():
    settings = HTTPНастройкиПоставщика("api", "https://example.invalid/catalog?key=secret", "top-secret")
    text = безопасное_описание(settings)
    assert "example.invalid" in text
    assert "Токен: задан" in text
    assert "top-secret" not in text
    assert "key=secret" not in text


def test_unconfigured_supplier_is_explicit():
    assert "не настроен" in безопасное_описание(None)
