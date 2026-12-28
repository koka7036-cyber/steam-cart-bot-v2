import pytest

from admin_assistant import ответ_администратору, сформировать_отчёт_администратора, уточнить_отчёт_локальной_моделью
from system_status import КомпонентСостояния, СводкаОчереди, Состояние, собрать_снимок


def test_report_classifies_without_exposing_log_or_component_secrets():
    snapshot = собрать_снимок(
        [КомпонентСостояния("private-service", Состояние.ОШИБКА, ошибка="token=secret")],
        сводка_очереди=СводкаОчереди(0, 0, 0, 2),
    )
    report = сформировать_отчёт_администратора(snapshot, {"журналы": [{"строки": [
        "HTTP 429 token=secret", "connection refused password=secret", "unexpected error secret",
    ]}]})
    assert report.журналы_доступны
    assert {item.тема for item in report.советы} == {
        "состояние служб", "очередь", "лимит запросов", "сетевая связь", "другие ошибки",
    }
    assert "secret" not in repr(report) and "private-service" not in repr(report)


def test_missing_logs_and_untrusted_provider_preserve_report():
    snapshot = собрать_снимок([])
    report = сформировать_отчёт_администратора(snapshot, None)
    assert not report.журналы_доступны
    class BadProvider:
        def select(self, *_):
            return "invented"
    assert уточнить_отчёт_локальной_моделью(report, BadProvider()) == report
    assert not сформировать_отчёт_администратора(snapshot, {"журналы": [{"ошибка": True, "строки": []}]}).журналы_доступны


def test_financial_advice_requires_confirmed_single_currency():
    snapshot = собрать_снимок([])
    row = {"confirmed": True, "revenue": "10", "cost": "12", "commission": "1", "currency": "RUB"}
    report = сформировать_отчёт_администратора(snapshot, None, финансовые_записи=[row], каталог=[])
    assert {item.тема for item in report.советы} >= {"цены и прибыль", "ассортимент"}
    report = сформировать_отчёт_администратора(snapshot, None, финансовые_записи=[row, {**row, "currency": "USD"}])
    assert "финансы" in {item.тема for item in report.советы}
    assert "цены и прибыль" not in {item.тема for item in report.советы}


def test_financial_advice_uses_confirmed_net_loss():
    record = {"confirmed": True, "revenue": "100", "cost": "60", "commission": "10",
              "currency": "RUB", "refunds": "25", "expenses": "10"}
    report = сформировать_отчёт_администратора(собрать_снимок([]), None, финансовые_записи=[record])
    assert any("чистая прибыль по заказам — -5.00 RUB" in text for _, text in report.факты)
    assert any(item.тема == "цены и прибыль" for item in report.советы)


def test_questions_use_only_requested_aggregates_and_never_send_question_to_model():
    snapshot = собрать_снимок([КомпонентСостояния("FunPay", Состояние.ОШИБКА, ошибка="secret")])
    report = сформировать_отчёт_администратора(snapshot, {"журналы": [{"строки": ["HTTP 429 token=secret"]}]},
        финансовые_записи=[{"confirmed": True, "revenue": "10", "cost": "12", "commission": "1", "currency": "RUB"}])
    calls = []

    class Provider:
        def select(self, *args):
            calls.append(args)
            return args[2][0][0]

    answer = ответ_администратору("Какая прибыль? secret", report, Provider())
    assert answer["темы"] == ["финансы"]
    assert "RUB" in repr(answer) and "secret" not in repr(answer)
    assert "secret" not in repr(calls)
    assert all(f["тема"] == "финансы" for f in answer["факты"])
    assert "службы" not in repr(answer)


def test_questions_report_missing_data_and_reject_invalid_input():
    report = сформировать_отчёт_администратора(собрать_снимок([]), None)
    assert "Недостаточно" in ответ_администратору("Что в очереди?", report)["сообщение"]
    assert not ответ_администратору("Расскажи анекдот", report)["темы"]
    for question in ("", "x" * 501, "a\x00b", None):
        with pytest.raises(ValueError):
            ответ_администратору(question, report)


def test_platform_questions_use_only_matching_queue_and_service_facts():
    snapshot = собрать_снимок([
        КомпонентСостояния("FunPay", Состояние.ОШИБКА, ошибка="secret"),
        КомпонентСостояния("Playerok", Состояние.ОК),
        КомпонентСостояния("Сверка очереди FunPay", Состояние.ОК),
    ], сводка_очереди=СводкаОчереди(1, 0, 1, 2, аренда_истекла=0, аренда_неизвестна=1),
       сводка_очереди_funpay=СводкаОчереди(2, 1, 2, 0, аренда_истекла=1, аренда_неизвестна=1))
    report = сформировать_отчёт_администратора(snapshot, None)
    answer = ответ_администратору("Что с очередью FunPay?", report)
    assert answer["темы"] == ["службы", "очередь"]
    assert all(f["текст"].startswith("FunPay ·") for f in answer["факты"])
    assert any("Аренд истекло — 1" in f["текст"] for f in answer["факты"])
    assert any("истекло аренд" in s["наблюдение"] for s in answer["советы"])
    assert "secret" not in repr(answer) and "Playerok" not in repr(answer)
    other = ответ_администратору("Очередь Playerok", report)
    assert all(f["текст"].startswith("Playerok ·") for f in other["факты"])
    assert all(s["наблюдение"].startswith("Playerok ·") for s in other["советы"] if s["тема"] == "очередь")


def test_unknown_lease_and_absent_platform_queue_are_not_reported_as_zero():
    snapshot = собрать_снимок([], сводка_очереди=СводкаОчереди(0, 0, 2, 0))
    report = сформировать_отчёт_администратора(snapshot, None)
    answer = ответ_администратору("Очередь Playerok", report)
    assert any("Сроки аренды не измерены" in f["текст"] for f in answer["факты"])
    assert not any("Аренд истекло — 0" in f["текст"] for f in answer["факты"])
    for platform in ("FunPay", "Steam"):
        answer = ответ_администратору("Очередь " + platform, report)
        assert not answer["факты"] and not answer["советы"]
        assert "Недостаточно" in answer["сообщение"]
