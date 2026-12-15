from admin_assistant import сформировать_отчёт_администратора, уточнить_отчёт_локальной_моделью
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
