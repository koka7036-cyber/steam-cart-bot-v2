from services.funpay_official_selfcheck import check_funpay_official


def test_selfcheck_uses_canonical_temp_path(tmp_path, monkeypatch):
    # TEMP может содержать перенаправление или краткое имя Windows.
    alias = tmp_path / ".." / tmp_path.name
    monkeypatch.setattr("services.funpay_official_selfcheck.gettempdir", lambda: str(alias))
    check_funpay_official()
