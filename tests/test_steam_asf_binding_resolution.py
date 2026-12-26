"""Проверки разрешения привязок на синтетических профилях."""
import pytest

from services.steam_asf_binding_resolution import resolve_expected_steam_ids

FIRST = "76561198000000001"
SECOND = "76561198000000002"


def test_resolves_only_selected_names_and_reports_missing():
    accounts = {
        "First": {"asf_bot": "BotOne", "steam_id": FIRST},
        "Second": {"asf_bot": "BotTwo", "steam_id": SECOND},
    }
    expected, reasons = resolve_expected_steam_ids(accounts, ["botone", "Absent"])
    assert expected == {"botone": FIRST}
    assert reasons == {"Absent": "нет привязки"}


@pytest.mark.parametrize("accounts", [
    {"First": {"asf_bot": "Bot", "steam_id": FIRST},
     "Second": {"asf_bot": "bOT", "steam_id": SECOND}},
    {"First": {"asf_bot": "Bot", "steam_id": FIRST},
     "first": {"asf_bot": "Other", "steam_id": SECOND}},
    {"First": {"asf_bot": "Bot", "steam_id": FIRST},
     "Second": {"asf_bot": "Other", "steam_id": FIRST}},
    {"First": {"asf_bot": "Bot", "steam_id": FIRST},
     "Second": {"asf_bot": "bot", "steam_id": "invalid"}},
])
def test_ambiguous_binding_never_returns_owner(accounts):
    expected, reasons = resolve_expected_steam_ids(accounts, ["Bot"])
    assert expected == {}
    assert reasons == {"Bot": "неоднозначная привязка"}
    assert FIRST not in str(reasons) and SECOND not in str(reasons)


@pytest.mark.parametrize("owner", [None, 123, "", "private", "７６５６１１９８００００００００１",
                                   "00000000000000000", "76561197960265728",
                                   "76561202255233024", " " + FIRST])
def test_invalid_owner_is_reported_without_disclosing_value(owner):
    expected, reasons = resolve_expected_steam_ids(
        {"First": {"asf_bot": "Bot", "steam_id": owner}}, ["Bot"],
    )
    assert expected == {}
    assert reasons == {"Bot": "некорректная привязка"}


@pytest.mark.parametrize("name,bot", [(" First", "Bot"), ("First", " Bot ")])
def test_noncanonical_binding_is_not_used(name, bot):
    expected, reasons = resolve_expected_steam_ids(
        {name: {"asf_bot": bot, "steam_id": FIRST}}, ["Bot"],
    )
    assert expected == {}
    assert reasons == {"Bot": "некорректная привязка"}


@pytest.mark.parametrize("bots", [[], ["Bot", "bot"], ["../Bot"], ["All Bots"], ["a"] * 9, "Bot"])
def test_invalid_selection_rejected(bots):
    with pytest.raises(ValueError):
        resolve_expected_steam_ids({}, bots)


@pytest.mark.parametrize("accounts", [None, [], {"First": None}, {"First": {"asf_bot": 123}},
                                       {"First": {"asf_bot": "../Bot"}}])
def test_malformed_source_rejected(accounts):
    with pytest.raises(ValueError):
        resolve_expected_steam_ids(accounts, ["Bot"])


def test_missing_assignment_does_not_invent_owner():
    expected, reasons = resolve_expected_steam_ids({"First": {"steam_id": FIRST}}, ["Bot"])
    assert expected == {}
    assert reasons == {"Bot": "нет привязки"}
