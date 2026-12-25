"""Проверки безопасного файла токена локальной панели."""
import os

import pytest

import run_dashboard


TOKEN = "aB_9-" * 8


class Server:
    server_port = 12345

    def serve_forever(self):
        raise KeyboardInterrupt

    def server_close(self):
        pass


@pytest.mark.parametrize("value", [TOKEN, TOKEN + "\n", TOKEN + "\r\n", "a" * 32, "_" * 128])
def test_valid_token_file(tmp_path, value):
    path = tmp_path / "token"
    path.write_bytes(value.encode("ascii"))
    assert run_dashboard._прочитать_файл_токена(path) == value.rstrip("\r\n")


@pytest.mark.parametrize("value", [
    b"a" * 31, b"a" * 129, b"a" * 128 + b"\nextra",
    b"a" * 32 + b" ", b"a" * 32 + b"\n\n", b"a" * 32 + b"\x00",
    b"a" * 32 + b"\xff", b"a" * 32 + b"+", b"a" * 10000,
])
def test_invalid_token_is_redacted(tmp_path, value):
    path = tmp_path / "private-name"
    path.write_bytes(value)
    with pytest.raises(ValueError) as error:
        run_dashboard._прочитать_файл_токена(path)
    assert "private-name" not in str(error.value)
    assert "aaaa" not in str(error.value)


def test_missing_file_and_directory_rejected(tmp_path):
    for path in (tmp_path / "private-name", tmp_path):
        with pytest.raises(ValueError, match="файл токена") as error:
            run_dashboard._прочитать_файл_токена(path)
        assert str(tmp_path) not in str(error.value)


def test_symlinks_rejected(tmp_path):
    folder = tmp_path / "actual"
    folder.mkdir()
    target = folder / "token"
    target.write_text(TOKEN, encoding="ascii")
    link = tmp_path / "link"
    dir_link = tmp_path / "dir-link"
    try:
        link.symlink_to(target)
        dir_link.symlink_to(folder, target_is_directory=True)
    except OSError:
        pytest.skip("Создание символьных ссылок недоступно")
    for path in (link, dir_link / "token"):
        with pytest.raises(ValueError):
            run_dashboard._прочитать_файл_токена(path)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO доступен только на POSIX")
def test_fifo_is_rejected_without_waiting(tmp_path):
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    with pytest.raises(ValueError):
        run_dashboard._прочитать_файл_токена(fifo)


def test_local_start_uses_file_without_printing_token(tmp_path, monkeypatch, capsys):
    path = tmp_path / "token"
    path.write_text(TOKEN, encoding="ascii")
    received = []

    def create(data, *, порт, токен):
        received.append((data, порт, токен))
        return Server(), токен

    monkeypatch.setattr(run_dashboard, "создать_локальный_сервер", create)
    monkeypatch.setattr("sys.argv", [
        "run_dashboard.py", "--local", "--data-dir", str(tmp_path),
        "--token-file", str(path), "--no-browser",
    ])
    assert run_dashboard.main() == 0
    captured = capsys.readouterr()
    assert received == [(tmp_path, 8765, TOKEN)]
    assert TOKEN not in captured.out + captured.err
    assert "12345" in captured.out


def test_demo_rejects_token_file_before_reading(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run_dashboard, "_прочитать_файл_токена", lambda _: pytest.fail("Чтение запрещено"))
    monkeypatch.setattr("sys.argv", ["run_dashboard.py", "--demo", "--token-file", str(tmp_path / "private-name")])
    with pytest.raises(SystemExit) as error:
        run_dashboard.main()
    assert error.value.code == 2
    assert "private-name" not in capsys.readouterr().err


def test_start_errors_do_not_leak_token_or_path(tmp_path, monkeypatch, capsys):
    path = tmp_path / "private-name"
    path.write_text(TOKEN, encoding="ascii")

    def fail(*args, **kwargs):
        raise ValueError(f"{path} {TOKEN}")

    monkeypatch.setattr(run_dashboard, "создать_локальный_сервер", fail)
    monkeypatch.setattr("sys.argv", [
        "run_dashboard.py", "--local", "--data-dir", str(tmp_path), "--token-file", str(path),
    ])
    with pytest.raises(SystemExit) as error:
        run_dashboard.main()
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert TOKEN not in captured.out + captured.err
    assert "private-name" not in captured.out + captured.err


def test_missing_token_file_never_starts_server(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run_dashboard, "создать_локальный_сервер", lambda *a, **k: pytest.fail("Запуск запрещён"))
    monkeypatch.setattr("sys.argv", [
        "run_dashboard.py", "--local", "--token-file", str(tmp_path / "private-name"),
    ])
    with pytest.raises(SystemExit) as error:
        run_dashboard.main()
    assert error.value.code == 2
    assert "private-name" not in capsys.readouterr().err
