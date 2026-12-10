from services.asf_installations import summarize_installations


def test_installations_match_processes_by_binary_and_deduplicate():
    first = r"C:\ASF\ArchiSteamFarm.exe"
    second = r"D:\ASF\ArchiSteamFarm.exe"
    result = summarize_installations(
        [{"файл": first, "версия": "7.0.1.0"}, {"файл": first.lower(), "версия": "7.0.1.0"},
         {"файл": second, "версия": "6.3.8.4"}],
        [first.lower()],
        complete=True,
    )
    assert [row["состояние"] for row in result["установки"]] == ["запущен", "остановлен"]
    assert [row["версия"] for row in result["установки"]] == ["7.0.1.0", "6.3.8.4"]


def test_installations_do_not_claim_stopped_when_process_path_is_hidden():
    result = summarize_installations(
        [{"файл": r"C:\ASF\ArchiSteamFarm.exe", "версия": None}], [None], complete=True,
    )
    assert result["проверено"] is False
    assert result["установки"][0]["состояние"] == "не определено"


def test_empty_installations_distinguish_complete_and_partial_search():
    assert summarize_installations([], [], complete=True) == {"проверено": True, "установки": []}
    assert summarize_installations([], [], complete=False) == {"проверено": False, "установки": []}
