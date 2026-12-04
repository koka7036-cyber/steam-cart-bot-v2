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


def test_supplier_status_redacts_configured_token_from_supplier_name(monkeypatch):
    token = "synthetic-supplier-secret-token"
    monkeypatch.setenv("SUPPLIER_TOKEN", token)
    settings = HTTPНастройкиПоставщика(token, "https://example.invalid/catalog", token)

    text = безопасное_описание(settings)

    assert token not in text
    assert "[REDACTED]" in text
    assert "Токен: задан" in text


def test_supplier_description_omits_path_query_and_fragment_values():
    settings = HTTPНастройкиПоставщика(
        "api",
        "https://example.invalid/private-token/catalog?access=path-secret#fragment-secret",
        "query-secret",
    )

    text = безопасное_описание(settings)

    assert "example.invalid" in text
    for secret in ("private-token", "access", "path-secret", "fragment-secret", "query-secret"):
        assert secret not in text
    assert "Токен: задан" in text
