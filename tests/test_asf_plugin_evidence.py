"""Проверки оценки ASF-плагинов на синтетических метаданных."""

import pytest

from services.asf_plugin_evidence import оценить_плагины_asf


@pytest.mark.parametrize(
    ("name", "version", "asf", "status", "source"),
    [
        ("ASFEnhance", "3.0.0.6", "7.0.1.0", "загрузка подтверждена", "asfenhance-306"),
        ("ASFFreeGames", "1.9.0.0", "7.0.0.12", "загрузка не удалась", "asffreegames-19"),
        ("ASFFreeGames", "1.9.0.0", "7.0.1.0", "загрузка не удалась", "asffreegames-19"),
        ("FreePackages", "1.7.2.4", "7.0.0.12", "загрузка подтверждена", "freepackages-1724"),
    ],
)
def test_exact_evidence_is_scoped_to_load(name, version, asf, status, source):
    rows = оценить_плагины_asf([{"название": name, "версия": version}], asf)
    assert len(rows) == 1
    row = rows[0]
    assert row["название"] == name
    assert row["версия"] == version
    assert row["оценка"] == status
    assert ".NET 11." in row["среда"]
    assert row["источник"].startswith("docs/EVIDENCE/")
    assert source in row["источник"]


@pytest.mark.parametrize(
    ("name", "version", "asf"),
    [
        ("ASFEnhance", "3.0.0.6", None),
        ("ASFEnhance", "3.0.0.7", "7.0.1.0"),
        ("ASFEnhance", "3.0.0.6", "7.0.0.12"),
        ("ASFFreeGames", "1.9.0.1", "7.0.1.0"),
        ("UnknownPlugin", "1.0.0", "7.0.1.0"),
    ],
)
def test_unknown_versions_never_inherit_evidence(name, version, asf):
    row = оценить_плагины_asf([{"название": name, "версия": version}], asf)[0]
    assert row["оценка"] == "нет данных"
    assert row["среда"] is None
    assert row["источник"] is None


def test_name_matching_is_case_insensitive_and_order_is_preserved():
    rows = оценить_плагины_asf([
        {"название": "asfenhance", "версия": "3.0.0.6"},
        {"название": "Other", "версия": "1.0"},
    ], "7.0.1.0")
    assert [row["название"] for row in rows] == ["asfenhance", "Other"]
    assert [row["оценка"] for row in rows] == ["загрузка подтверждена", "нет данных"]


@pytest.mark.parametrize("plugins", [
    None,
    {},
    [None],
    [{"название": "Plugin"}],
    [{"название": "C:\\private", "версия": "1.0"}],
    [{"название": "Bearer synthetic-secret", "версия": "1.0"}],
    [{"название": "Plugin", "версия": "../private"}],
    [{"название": "Plugin", "версия": "1.0"}, {"название": "plugin", "версия": "2.0"}],
    [{"название": "Plugin", "версия": "1.0"}] * 257,
])
def test_invalid_or_ambiguous_metadata_is_rejected_without_leaking_it(plugins):
    with pytest.raises(ValueError) as error:
        оценить_плагины_asf(plugins, "7.0.1.0")
    assert "private" not in str(error.value)
    assert "synthetic-secret" not in str(error.value)


def test_invalid_asf_version_is_rejected_and_empty_list_is_supported():
    with pytest.raises(ValueError):
        оценить_плагины_asf([], "../private")
    assert оценить_плагины_asf([], None) == []
