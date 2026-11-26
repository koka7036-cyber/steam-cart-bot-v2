from types import SimpleNamespace

import steam_asf


def test_команда_asf_отправляется_через_ipc(monkeypatch):
    запросы = []

    def post(url, **kwargs):
        запросы.append((url, kwargs))
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"Success": True, "Result": "ASF OK"},
        )

    monkeypatch.setattr(steam_asf.requests, "post", post)

    успешно, результат = steam_asf.выполнить_команду_asf("status")

    assert успешно is True
    assert результат == "ASF OK"
    assert запросы[0][0].endswith("/Api/Command")
    assert запросы[0][1]["json"] == {"Command": "status"}
    assert запросы[0][1]["timeout"] == 15


def test_команда_asf_использует_пароль_через_заголовок_без_вывода(monkeypatch):
    запросы = []
    monkeypatch.setattr(steam_asf, "ПАРОЛЬ_IPC_ASF", "***REDACTED***")

    def post(url, **kwargs):
        запросы.append(kwargs)
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"Success": True, "Result": "ok"},
        )

    monkeypatch.setattr(steam_asf.requests, "post", post)

    успешно, _ = steam_asf.выполнить_команду_asf("status")

    assert успешно is True
    assert запросы[0]["headers"] == {"Authentication": "***REDACTED***"}


def test_ошибка_http_asf_не_раскрывает_ответ(monkeypatch):
    class ОшибкаЗапроса(steam_asf.requests.RequestException):
        pass

    def post(*_args, **_kwargs):
        raise ОшибкаЗапроса("секретный ответ ASF")

    monkeypatch.setattr(steam_asf.requests, "post", post)

    успешно, результат = steam_asf.выполнить_команду_asf("status")

    assert успешно is False
    assert "секретный ответ ASF" not in результат
    assert результат == "ASF IPC недоступен: ОшибкаЗапроса"


def test_специализированные_команды_asf(monkeypatch):
    команды = []

    def выполнить(команда):
        команды.append(команда)
        return True, "ok"

    monkeypatch.setattr(steam_asf, "выполнить_команду_asf", выполнить)

    assert steam_asf.проверить_доступность_asf() == (True, "ok")
    assert steam_asf.получить_код_2фа_asf("SteamBot") == (True, "ok")
    assert steam_asf.подтвердить_2фа_asf("SteamBot") == (True, "ok")
    assert steam_asf.получить_статус_бота_asf("SteamBot") == (True, "ok")
    assert команды == ["status", "2fa SteamBot", "2faok SteamBot", "status SteamBot"]


def test_статус_бота_отбрасывает_опасные_имена(monkeypatch):
    monkeypatch.setattr(steam_asf, "выполнить_команду_asf", lambda *_: (_ for _ in ()).throw(AssertionError("IPC не должен вызываться")))
    assert steam_asf.получить_статус_бота_asf("SteamBot; 2fa") == (False, "Некорректное имя бота ASF.")
