"""Отдельный помощник Telegram с командами чтения для одного администратора."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import time


def admin_reply(root: Path, admin_id: int, update: dict) -> str | None:
    message = update.get("message") if isinstance(update, dict) else None
    if not isinstance(message, dict):
        return None
    chat, sender = message.get("chat"), message.get("from")
    if (not isinstance(chat, dict) or not isinstance(sender, dict) or chat.get("type") != "private"
            or chat.get("id") != admin_id or sender.get("id") != admin_id or sender.get("is_bot") is not False):
        return None
    text = message.get("text")
    words = text.split(maxsplit=1) if isinstance(text, str) else []
    command = words[0].split("@", 1)[0] if words else ""
    if command in ("/start", "/help"):
        return ("Steam Cart Manager · команды чтения\n/status — состояние\n/accounts — подключения"
                "\n/catalog — каталог\n/stock — склад\n/orders — заказы\n/queue — очередь"
                "\n/finance — финансы\n/suppliers — каталоги поставщиков")
    if command == "/accounts":
        from services.seller_accounts import SellerAccounts
        from services.seller_workspace import SellerWorkspace
        try:
            rows = SellerAccounts(SellerWorkspace(root)).list()
        except (ValueError, OSError, sqlite3.Error):
            return "Подключения недоступны. Проверьте профиль в приложении."
        lines = [f'{row["platform"]} · {row["label"]} · {row["state"]}' for row in rows[:30]]
        return "Подключения\n" + ("\n".join(lines) or "Дополнительных аккаунтов пока нет.")
    if command == "/queue":
        from services.sqlite_trading_read_model import прочитать_сводку_очереди
        lines = []
        try:
            for source in ("FunPay", "Playerok"):
                counts = прочитать_сводку_очереди(root / "trading_core.sqlite3", source)
                if counts is None:
                    return "Очередь недоступна. Проверьте базу в приложении."
                lines.append(source + " · " + ", ".join(f"{key}: {value}" for key, value in counts.items()))
        except (OSError, RuntimeError, ValueError):
            return "Очередь недоступна. Проверьте базу в приложении."
        return "Локальная очередь\n" + "\n".join(lines)
    if command == "/suppliers":
        from services.seller_supplier_catalogs import SupplierCatalogStore, SOURCES, catalog_is_fresh
        store = SupplierCatalogStore(root)
        lines = []
        try:
            for source in SOURCES:
                snapshot = store.load(source)
                if snapshot is None:
                    lines.append(f"{source} · каталог ещё не загружен")
                else:
                    state = "актуален" if catalog_is_fresh(snapshot) else "требует обновления"
                    lines.append(f'{source} · {snapshot["count"]} · {snapshot["currency"]} · {state}')
        except (ValueError, OSError, sqlite3.Error):
            return "Каталоги недоступны. Проверьте профиль в приложении."
        return "Каталоги поставщиков\n" + "\n".join(lines)
    if command == "/finance":
        from financial_preview import load_financial_records, build_financial_dashboard_snapshot
        from services.seller_financial_ledger import financial_records_with_ledger
        from services.seller_workspace import _plain
        path = root / "financial_records.json"
        try:
            _plain(path)
            records = financial_records_with_ledger(root, load_financial_records(path))
            snapshot = build_financial_dashboard_snapshot(records)
        except (OSError, RuntimeError, ValueError):
            return "Финансовые данные недоступны. Проверьте профиль в приложении."
        if snapshot.get("статус") == "пусто":
            return "Подтверждённых финансовых записей пока нет."
        if snapshot.get("статус") != "готово":
            return "Финансовые данные требуют проверки в приложении."
        return (f'Финансы · заказов: {snapshot.get("заказов", 0)}\n'
                f'Валюта: {snapshot.get("валюта") or "не указана"}\n'
                f'Чистая прибыль: {snapshot.get("чистая_прибыль") if snapshot.get("чистая_прибыль") is not None else "нет данных"}')
    if command == "/catalog":
        from product_catalog import load_catalog
        products = load_catalog(root / "products.json")
        return "Каталог\n" + ("\n".join(p.name for p in products[:30]) or "Товаров пока нет.")
    if command in ("/stock", "/orders", "/status"):
        from services.sqlite_trading_read_model import прочитать_сводку_склада, прочитать_сводку_заказов
        database = root / "trading_core.sqlite3"
        stock = прочитать_сводку_склада(database)
        orders = прочитать_сводку_заказов(database)
        if stock is None or orders is None:
            return "База недоступна. Проверьте рабочий профиль в приложении."
        if command == "/stock":
            return f"Склад\nСвободно · {stock.доступно}\nВ резерве · {stock.зарезервировано}"
        if command == "/orders":
            return "Заказы\n" + "\n".join(f"{key} · {value}" for key, value in orders.items())
        return "Рабочий профиль доступен.\n" + "\n".join(f"{key} · {value}" for key, value in orders.items())
    return None


def run_worker(root: Path) -> int:
    from services.seller_workspace import SellerWorkspace, initialize_workspace
    root = initialize_workspace(root)
    workspace = SellerWorkspace(root)
    admin_id = workspace.settings().get("admin_id")
    token = workspace.secret("telegram")
    if not admin_id or not token:
        return 2
    # Блокировка действует только для помощников этого профиля.
    lock = (root / "telegram-worker.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return 3
    state = root / "telegram-state.json"
    def report(value):
        temp = state.with_suffix(".tmp")
        try:
            temp.write_text(json.dumps({"state": value}), encoding="utf-8")
            os.replace(temp, state)
        except OSError:
            pass
    import requests
    parent = None
    if os.name == "nt":
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        parent = kernel.OpenProcess(0x00100000, False, os.getppid())
        if not parent:
            lock.close()
            return 6
    endpoint = "https://api.telegram.org/bot" + token + "/"
    offset, failures = 0, 0
    try:
        with requests.Session() as session:
            def call(method, payload):
                response = session.post(endpoint + method, json=payload, timeout=30, allow_redirects=False)
                if response.status_code in (401, 403, 409):
                    raise PermissionError()
                if response.status_code == 429:
                    raise TimeoutError()
                response.raise_for_status()
                data = response.json()
                if data.get("ok") is not True:
                    raise ValueError()
                return data.get("result")
            if call("getWebhookInfo", {}).get("url"):
                report("У бота настроен webhook. Остановите другой обработчик вручную.")
                return 4
            report("Помощник запущен. Принимает только команды администратора.")
            while True:
                if parent and kernel.WaitForSingleObject(parent, 0) != 258:
                    return 0
                try:
                    updates = call("getUpdates", {"offset": offset, "timeout": 20, "allowed_updates": ["message"]})
                    for update in updates:
                        reply = admin_reply(root, admin_id, update)
                        if reply:
                            call("sendMessage", {"chat_id": admin_id, "text": reply[:4000]})
                        offset = max(offset, int(update["update_id"]) + 1)
                    failures = 0
                except PermissionError:
                    report("Доступ отклонён или бот уже используется другим обработчиком.")
                    return 5
                except Exception:
                    failures += 1
                    report("Сеть или Telegram недоступны. Повторяю проверку.")
                    time.sleep(min(60, 2 ** min(failures, 6)))
    except PermissionError:
        report("Доступ отклонён или бот уже используется другим обработчиком.")
        return 5
    except Exception:
        report("Не удалось запустить помощник. Проверьте подключение.")
        return 1
    finally:
        if parent:
            kernel.CloseHandle(parent)
        lock.close()
