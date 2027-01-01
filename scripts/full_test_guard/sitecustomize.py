"""Ограничение Python-сокетов только для изолированного прогона тестов."""
import ipaddress
import os
import socket

ACTIVE = False
CREDENTIALS_ACTIVE = False
_log = os.environ.get("SCB_FULL_TEST_GUARD_LOG")


def _local(host):
    if host in (None, "", "localhost", b"localhost"):
        return True
    if isinstance(host, bytes):
        host = host.decode("ascii", errors="replace")
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except (ValueError, AttributeError):
        return False


def _deny(kind):
    # Не записываем адреса, заголовки и другие данные запроса.
    with open(_log, "a", encoding="ascii") as stream:
        stream.write(kind + "\n")
    raise PermissionError("Внешняя сеть отключена для полного тестового прогона")


if _log:
    try:
        # Не обращаемся к хранилищу учётных данных текущего пользователя Windows.
        # ACTIVE выставляется только после установки обоих ограничений.
        from credential_guard import install_credentials_guard
        install_credentials_guard(os.path.dirname(os.path.abspath(_log)))
        CREDENTIALS_ACTIVE = True
        os.environ["SCB_TEST_CREDENTIALS_ISOLATED"] = "1"
        _connect, _connect_ex = socket.socket.connect, socket.socket.connect_ex
        _getaddrinfo, _sendto = socket.getaddrinfo, socket.socket.sendto

        def _address(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6) and (
                not isinstance(address, tuple) or not _local(address[0])
            ):
                _deny("socket-address")

        def connect(sock, address):
            _address(sock, address)
            return _connect(sock, address)

        def connect_ex(sock, address):
            _address(sock, address)
            return _connect_ex(sock, address)

        def getaddrinfo(host, *args, **kwargs):
            if not _local(host):
                _deny("dns")
            return _getaddrinfo(host, *args, **kwargs)

        def sendto(sock, data, *args):
            if args:
                _address(sock, args[-1])
            return _sendto(sock, data, *args)

        socket.socket.connect = connect
        socket.socket.connect_ex = connect_ex
        socket.socket.sendto = sendto
        socket.getaddrinfo = getaddrinfo
        ACTIVE = True

    except BaseException:
        # Python обычно игнорирует ошибки sitecustomize. Здесь продолжать небезопасно.
        os._exit(78)
