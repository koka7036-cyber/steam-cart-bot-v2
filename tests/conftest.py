"""Изолированное окружение для тестов, явно запросивших фикстуру Playerok."""
import socket

import pytest


@pytest.fixture
def isolated_playerok(monkeypatch):
    from services import playerok_credentials

    monkeypatch.delenv("PLAYEROK_API_KEY", raising=False)
    monkeypatch.delenv("PLAYEROK_TOKEN", raising=False)
    monkeypatch.setattr(playerok_credentials, "_windows_key", lambda: "")

    # Windows asyncio использует loopback для внутреннего socketpair.
    connect, connect_ex, getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def loopback_only(method):
        def guarded(sock, address):
            if not isinstance(address, tuple) or address[0] not in ("127.0.0.1", "::1"):
                raise AssertionError("Внешняя сеть запрещена в тесте Playerok")
            return method(sock, address)
        return guarded

    def guarded_lookup(host, *args, **kwargs):
        if host not in ("127.0.0.1", "::1"):
            raise AssertionError("Внешний DNS запрещён в тесте Playerok")
        return getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", loopback_only(connect))
    monkeypatch.setattr(socket.socket, "connect_ex", loopback_only(connect_ex))
    monkeypatch.setattr(socket, "getaddrinfo", guarded_lookup)
