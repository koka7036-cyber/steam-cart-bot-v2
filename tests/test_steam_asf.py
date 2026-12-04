from types import SimpleNamespace

import steam_asf


def test_команда_asf_отправляется_через_ipc(monkeypatch):
    запросы = []
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://127.0.0.1:1242/Api/Command")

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
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://127.0.0.1:1242/Api/Command")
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
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://127.0.0.1:1242/Api/Command")
    class ОшибкаЗапроса(steam_asf.requests.RequestException):
        pass

    def post(*_args, **_kwargs):
        raise ОшибкаЗапроса("секретный ответ ASF")

    monkeypatch.setattr(steam_asf.requests, "post", post)

    успешно, результат = steam_asf.выполнить_команду_asf("status")

    assert успешно is False
    assert "секретный ответ ASF" not in результат
    assert результат == "ASF IPC недоступен: ОшибкаЗапроса"


def test_plain_http_remote_asf_endpoint_is_rejected_before_sending_password(monkeypatch):
    from unittest.mock import Mock

    post = Mock()
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://192.0.2.10:1242/Api/Command")
    monkeypatch.setattr(steam_asf, "ПАРОЛЬ_IPC_ASF", "synthetic-asf-password")
    monkeypatch.setattr(steam_asf.requests, "post", post)

    result = steam_asf.проверить_доступность_asf()

    assert result == (False, "Удалённый ASF IPC требует HTTPS.")
    post.assert_not_called()


def test_https_remote_asf_endpoint_remains_supported_with_password_header(monkeypatch):
    from unittest.mock import Mock

    post = Mock(return_value=SimpleNamespace(
        raise_for_status=lambda: None,
        json=lambda: {"Success": True, "Result": "ok"},
    ))
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "https://asf.example.test:1242/Api/Command")
    monkeypatch.setattr(steam_asf, "ПАРОЛЬ_IPC_ASF", "synthetic-asf-password")
    monkeypatch.setattr(steam_asf.requests, "post", post)

    assert steam_asf.проверить_доступность_asf() == (True, "ok")
    assert post.call_args.kwargs["headers"] == {"Authentication": "synthetic-asf-password"}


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


def test_команды_steam_guard_отбрасывают_опасные_имена_до_ipc(monkeypatch):
    monkeypatch.setattr(steam_asf, "выполнить_команду_asf", lambda *_: (_ for _ in ()).throw(AssertionError("IPC не должен вызываться")))
    for команда in (steam_asf.получить_код_2фа_asf, steam_asf.подтвердить_2фа_asf):
        for имя in ("SteamBot; 2fa", "SteamBot\n2fa", "   ", None):
            assert команда(имя) == (False, "Некорректное имя бота ASF.")
