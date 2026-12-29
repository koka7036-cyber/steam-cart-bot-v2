"""Проверка подключения сверки возврата без импорта и запуска бота."""
import ast
import os
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock


def test_playerok_worker_connects_refund_verifier(monkeypatch):
    monkeypatch.delenv("CARDBOT_PLAYEROK_STEAM_RESERVATION", raising=False)
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                    and node.name == "_process_playerok_core_inbox")
    module = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
    verifier = object()
    factory = Mock(return_value=verifier)
    consumer = Mock()
    namespace = {
        "os": os,
        "_playerok_quantity_provider": object(), "_playerok_core_store_lock": nullcontext(),
        "_get_playerok_core_store": Mock(return_value=object()), "PlayerokInboxConsumer": consumer,
        "поставщик_сверки_возврата_playerok": factory, "BASE_DIR": Path("project"),
    }
    exec(compile(module, "bot.py", "exec"), namespace)
    namespace["_process_playerok_core_inbox"](1)
    factory.assert_called_once_with(Path("project"))
    assert consumer.call_args.kwargs["проверить_возврат"] is verifier
    consumer.return_value.обработать.assert_called_once_with(1)
