"""Проверки центра ASF без сети и реальных аккаунтов."""
import threading

import pytest

from services.asf_command_center import AsfCommandCenter


def profiles():
    return {"accounts": {
        "one": {"группа": "Фарм", "asf_bot": "SteamBotOne"},
        "two": {"группа": "Фарм", "asf_bot": "SteamBotTwo"},
    }}


def test_preview_validates_all_targets_without_calling_adapter(tmp_path):
    calls = []
    center = AsfCommandCenter(profiles, {"status": lambda profile, _binding: calls.append(profile)}, tmp_path / "history.db")
    assert center.preview("status", group="Фарм")["profiles"] == ["one", "two"]
    assert calls == []
    for command, selected in [("transfer", ["one"]), ("status", ["missing"]), ("status", ["one", "one"])]:
        with pytest.raises(ValueError):
            center.execute(command, selected)
    assert calls == []
    assert center.history() == []


def test_partial_failure_is_persisted_without_raw_secrets(tmp_path):
    path = tmp_path / "history.db"
    def adapter(profile, _binding):
        if profile == "two":
            raise RuntimeError("password=SECRET")
        return True, "cookie=SECRET"
    center = AsfCommandCenter(profiles, {"status": adapter}, path)
    result = center.execute("status", ["one", "two"])
    assert [row["outcome"] for row in result] == ["успех", "ошибка"]
    restored = AsfCommandCenter(profiles, {"status": adapter}, path)
    assert len(restored.history()) == 2
    assert "SECRET" not in str(restored.history())
    assert b"SECRET" not in path.read_bytes()


def test_timeout_is_final_and_does_not_start_remaining_profiles(tmp_path):
    release = threading.Event()
    calls = []
    def adapter(profile, _binding):
        calls.append(profile)
        release.wait(2)
        return True, ""
    center = AsfCommandCenter(profiles, {"status": adapter}, tmp_path / "h.db", timeout=0.02)
    try:
        rows = center.execute("status", ["one", "two"])
        assert [row["outcome"] for row in rows] == ["таймаут", "таймаут"]
        assert calls == ["one"]
    finally:
        release.set()
    assert all(row["outcome"] == "таймаут" for row in center.history())


@pytest.mark.parametrize("command,payload", [
    ("status", (False, "password=SECRET")),
    ("instance", {"состояние": "недоступен", "версия": None}),
    ("farming", {"подключено": False, "состояние_фарма": "не подтверждено", "игр_сейчас": None, "игр_в_очереди": None}),
])
def test_adapter_failure_is_not_reported_as_success(tmp_path, command, payload):
    center = AsfCommandCenter(profiles, {command: lambda _profile, _binding: payload}, tmp_path / "h.db")
    assert center.execute(command, ["one"])[0]["outcome"] == "недоступен"


def test_unknown_adapter_and_invalid_parameters_fail_closed(tmp_path):
    with pytest.raises(ValueError):
        AsfCommandCenter(profiles, {"transfer": lambda _profile, _binding: True}, tmp_path / "h.db")
    center = AsfCommandCenter(profiles, {}, tmp_path / "h.db")
    with pytest.raises(ValueError):
        center.preview("status", ["one"])
    with pytest.raises(ValueError):
        center.preview("status", ["one"], group="Фарм")


@pytest.mark.parametrize("command,payload,expected", [
    ("instance", {"состояние": "доступен", "версия": "7.0.1.0"}, "Версия ASF: 7.0.1.0."),
    ("plugins", [{"название": "Example", "версия": "1.0"}], "Загружено плагинов: 1."),
    ("inventory", {"количество_карточек": 10, "список_обрезан": True}, "Карточек в снимке: 10. Список неполный."),
    ("farming", {"подключено": True, "состояние_фарма": "активен", "игр_сейчас": 1, "игр_в_очереди": 2}, "Фарм: активен. Игр сейчас: 1, в очереди: 2."),
])
def test_readers_produce_useful_safe_summary(tmp_path, command, payload, expected):
    center = AsfCommandCenter(profiles, {command: lambda _profile, _binding: payload}, tmp_path / "h.db")
    row = center.execute(command, ["one"])[0]
    assert row["outcome"] == "успех"
    assert row["summary"] == expected


@pytest.mark.parametrize("command,payload", [
    ("status", ("yes", "SECRET")),
    ("instance", {"состояние": "доступен", "версия": "password=SECRET"}),
    ("plugins", [{"название": "password=SECRET", "версия": "1.0"}]),
    ("inventory", {"количество_карточек": True, "список_обрезан": False}),
    ("farming", {"подключено": True, "состояние_фарма": "демо", "игр_сейчас": 1, "игр_в_очереди": 2}),
])
def test_malformed_adapter_result_is_rejected(tmp_path, command, payload):
    center = AsfCommandCenter(profiles, {command: lambda _profile, _binding: payload}, tmp_path / "h.db")
    assert center.execute(command, ["one"])[0]["outcome"] == "ошибка"
    assert "SECRET" not in str(center.history())


def test_timed_out_workers_are_bounded(tmp_path):
    release = threading.Event()
    calls = []
    def adapter(profile, _binding):
        calls.append(profile)
        release.wait(5)
        return True, ""
    center = AsfCommandCenter(profiles, {"status": adapter}, tmp_path / "h.db", timeout=0.01)
    try:
        for _ in range(4):
            assert center.execute("status", ["one"])[0]["outcome"] == "таймаут"
        assert center.execute("status", ["one"])[0]["outcome"] == "занят"
        assert len(calls) == 4
    finally:
        release.set()


def test_adapter_timeout_has_distinct_outcome(tmp_path):
    def adapter(_, _binding):
        raise TimeoutError("secret")
    center = AsfCommandCenter(profiles, {"status": adapter}, tmp_path / "h.db")
    assert center.execute("status", ["one"])[0]["outcome"] == "таймаут"


def test_freepackages_version_is_strictly_parsed_and_raw_output_is_not_stored(tmp_path):
    center = AsfCommandCenter(
        profiles,
        {"freepackages": lambda _profile, _binding: (True, "FreePackages 1.7.2.4")},
        tmp_path / "h.db",
    )
    row = center.execute("freepackages", ["one"])[0]
    assert row["outcome"] == "успех"
    assert row["summary"] == "Версия FreePackages: 1.7.2.4."
    assert "FreePackages 1.7.2.4" not in str(center.history())


@pytest.mark.parametrize("result", [
    "FreePackages 1.7.2.4 password=SECRET",
    "unknown response SECRET",
    "FreePackages unknown",
    1724,
])
def test_freepackages_version_rejects_unexpected_or_secret_like_output(tmp_path, result):
    center = AsfCommandCenter(
        profiles,
        {"freepackages": lambda _profile, _binding: (True, result)},
        tmp_path / "h.db",
    )
    row = center.execute("freepackages", ["one"])[0]
    assert row["outcome"] == "ошибка"
    assert "SECRET" not in str(center.history())


@pytest.mark.parametrize(("result", "expected"), [
    (
        "<SteamBotOne> Бесплатных пакетов в очереди: 12. Активаций использовано: 4/25.",
        "Пакетов FreePackages в очереди: 12; активаций использовано 4 из 25.",
    ),
    (
        "<SteamBotOne> 12 free packages queued. 4/25 activations used.",
        "Пакетов FreePackages в очереди: 12; активаций использовано 4 из 25.",
    ),
    (
        "<SteamBotOne> Бесплатных пакетов в очереди: 12. Активаций использовано: 4/25. "
        "Активации приостановлены - бот фармит карточки.",
        "Пакетов FreePackages в очереди: 12; активаций использовано 4 из 25. Активации приостановлены.",
    ),
    (
        "<SteamBotOne> 12 free packages queued. 4/25 activations used. "
        "Activations will resume at 13:15:00. 2 apps and 3 packages discovered but not processed yet. "
        "Removing 1 packages.",
        "Пакетов FreePackages в очереди: 12; активаций использовано 4 из 25. "
        "Действует временной лимит активаций. Ожидают обработки: приложений — 2, пакетов — 3. "
        "На обработке удаления: пакетов — 1.",
    ),
    (
        '<SteamBotOne> Бесплатных пакетов в очереди: 12. Активаций использовано: 4/25. '
        'Активации продолжатся в 13:15:00. '
        'Обнаружены, но ещё не обработаны приложения в количестве: "2" и пакеты числом: "3". '
        'Удалено пакетов: 1.',
        "Пакетов FreePackages в очереди: 12; активаций использовано 4 из 25. "
        "Действует временной лимит активаций. Ожидают обработки: приложений — 2, пакетов — 3. "
        "На обработке удаления: пакетов — 1.",
    ),
])
def test_freepackages_queue_status_is_summarized_without_raw_response(tmp_path, result, expected):
    center = AsfCommandCenter(
        profiles,
        {"freepackages_queue": lambda _profile, _binding: (True, result)},
        tmp_path / "h.db",
    )
    row = center.execute("freepackages_queue", ["one"])[0]
    assert row["outcome"] == "успех"
    assert row["summary"] == expected
    assert "SteamBotOne" not in str(center.history())
    assert result not in str(center.history())


@pytest.mark.parametrize("result", [
    "<SteamBotTwo> Бесплатных пакетов в очереди: 12. Активаций использовано: 4/25.",
    "<SteamBotOne> Бесплатных пакетов в очереди: 12. Активаций использовано: 26/25.",
    "<SteamBotOne> Бесплатных пакетов в очереди: 12. Активаций использовано: 4/25. token=SECRET",
    "<SteamBotOne> Queue status changed format: SECRET",
    "<SteamBotOne> Бесплатных пакетов в очереди: 12. Активаций использовано: 4/25.\n<OtherBot> SECRET",
])
def test_freepackages_queue_status_rejects_unbound_or_unexpected_output(tmp_path, result):
    center = AsfCommandCenter(
        profiles,
        {"freepackages_queue": lambda _profile, _binding: (True, result)},
        tmp_path / "h.db",
    )
    row = center.execute("freepackages_queue", ["one"])[0]
    assert row["outcome"] == "ошибка"
    assert "SECRET" not in str(center.history())


def test_freepackages_queue_requires_bound_bot_before_preview_or_ipc(tmp_path):
    state = {"accounts": {"one": {"asf_bot": None}}}
    calls = []
    center = AsfCommandCenter(
        lambda: state,
        {"freepackages_queue": lambda *_args: calls.append(True)},
        tmp_path / "h.db",
    )
    with pytest.raises(ValueError, match="привязка ASF-бота"):
        center.preview("freepackages_queue", ["one"])
    assert calls == []
    assert center.history() == []


def test_group_change_after_preview_is_rejected_before_ipc(tmp_path):
    state = profiles()
    calls = []
    center = AsfCommandCenter(lambda: state, {"status": lambda profile, _binding: calls.append(profile)}, tmp_path / "h.db")
    plan = center.preview("status", group="Фарм")
    state["accounts"]["two"]["группа"] = "Резерв"
    with pytest.raises(ValueError, match="Состав группы"):
        center.execute(plan["command"], plan["profiles"], group="Фарм")
    assert calls == []
    assert center.history() == []


def test_changed_asf_profile_binding_rejects_preview_before_ipc(tmp_path):
    state = {"accounts": {"one": {"asf_bot": "first", "steam_id": "76561198000000001"}}}
    calls = []
    center = AsfCommandCenter(lambda: state, {"status": calls.append}, tmp_path / "h.db")
    plan = center.preview("status", ["one"])
    assert isinstance(plan["revision"], str) and len(plan["revision"]) == 64
    state["accounts"]["one"]["asf_bot"] = "second"
    with pytest.raises(ValueError, match="изменилась"):
        center.execute("status", plan["profiles"], revision=plan["revision"])
    assert calls == []
    assert center.history() == []


def test_binding_changed_during_read_is_not_reported_as_success(tmp_path):
    state = {"accounts": {
        "one": {"asf_bot": "first", "steam_id": "76561198000000001"},
        "two": {"asf_bot": "other", "steam_id": "76561198000000002"},
    }}
    calls = []

    def reader(profile, _binding):
        calls.append(profile)
        state["accounts"]["one"]["asf_bot"] = "changed"
        return True, ""

    center = AsfCommandCenter(lambda: state, {"status": reader}, tmp_path / "h.db")
    plan = center.preview("status", ["one", "two"])
    rows = center.execute(plan["command"], plan["profiles"], revision=plan["revision"])
    assert calls == ["one"]
    assert len(rows) == 1
    assert rows[0]["outcome"] == "изменён"
    assert "предпросмотр" in rows[0]["summary"]
    assert center.history() == rows


def test_reader_receives_immutable_profile_binding_snapshot(tmp_path):
    state = {"accounts": {
        "one": {"asf_bot": "first", "steam_id": "76561198000000001", "группа": "Фарм"},
    }}
    received = []

    def reader(profile, binding):
        received.append((profile, binding["asf_bot"], binding["steam_id"], binding["группа"]))
        state["accounts"]["one"]["asf_bot"] = "temporary"
        state["accounts"]["one"]["asf_bot"] = "first"
        with pytest.raises(TypeError):
            binding["asf_bot"] = "other"
        return True, ""

    center = AsfCommandCenter(lambda: state, {"status": reader}, tmp_path / "h.db")
    plan = center.preview("status", ["one"])
    rows = center.execute(plan["command"], plan["profiles"], revision=plan["revision"])

    assert received == [("one", "first", "76561198000000001", "Фарм")]
    assert rows[0]["outcome"] == "успех"


def test_group_changed_during_read_stops_remaining_profiles(tmp_path):
    state = profiles()
    calls = []

    def reader(profile, _binding):
        calls.append(profile)
        state["accounts"]["two"]["группа"] = "Резерв"
        return True, ""

    center = AsfCommandCenter(lambda: state, {"status": reader}, tmp_path / "h.db")
    plan = center.preview("status", group="Фарм")
    rows = center.execute(plan["command"], plan["profiles"], group="Фарм", revision=plan["revision"])
    assert calls == ["one"]
    assert len(rows) == 1 and rows[0]["outcome"] == "изменён"
    assert center.history() == rows

@pytest.mark.parametrize("action,seconds", [("pause", None), ("pause_timed", 60), ("resume", None)])
def test_farming_plan_is_preview_only_and_never_calls_ipc(tmp_path, action, seconds):
    calls = []
    center = AsfCommandCenter(profiles, {"status": lambda *args: calls.append(args)}, tmp_path / "history.db")
    plan = center.preview_farming(action, group="Фарм", seconds=seconds)
    assert plan["profiles"] == ["one", "two"] and plan["seconds"] == seconds
    assert plan["read_only"] is False and plan["executable"] is False
    assert len(plan["revision"]) == 64
    with pytest.raises(ValueError):
        center.execute(action, plan["profiles"], revision=plan["revision"])
    assert calls == [] and center.history() == []


@pytest.mark.parametrize("action,seconds", [
    ("pause_timed", None), ("pause_timed", 0), ("pause_timed", 86401),
    ("pause_timed", True), ("pause_timed", "60"), ("pause", 60), ("unknown", None),
])
def test_farming_plan_rejects_invalid_parameters(tmp_path, action, seconds):
    center = AsfCommandCenter(profiles, {}, tmp_path / "history.db")
    with pytest.raises(ValueError):
        center.preview_farming(action, ["one"], seconds=seconds)


def test_farming_plan_requires_unique_bound_bots(tmp_path):
    state = profiles()
    center = AsfCommandCenter(lambda: state, {}, tmp_path / "history.db")
    state["accounts"]["two"]["asf_bot"] = "steambotone"
    with pytest.raises(ValueError, match="одному ASF"):
        center.preview_farming("pause", group="Фарм")
    for bot in (None, "all", "Bot,Other", "*", "Bot;resume"):
        state["accounts"]["one"]["asf_bot"] = bot
        with pytest.raises(ValueError, match="привязка"):
            center.preview_farming("pause", ["one"])
    with pytest.raises(ValueError):
        center.preview_farming("resume", ["missing"])
