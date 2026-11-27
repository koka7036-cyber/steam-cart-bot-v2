from admin_help import build_admin_help_text


def test_help_lists_core_safe_commands():
    text = build_admin_help_text()
    assert "/catalog_update" in text
    assert "/replenishment_preview" in text
    assert "/supplier_compare" in text
    assert "/automation_status" in text


def test_help_explicitly_limits_real_operations():
    text = build_admin_help_text()
    assert "только для чтения" in text
    assert "отдельного разрешения" in text