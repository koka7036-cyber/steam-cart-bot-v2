"""Проверка установленного приложения на отдельном дисковом профиле."""
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
import os
import subprocess
import sys

from services.seller_studio import SellerStudio
from services.seller_workspace import SellerWorkspace, initialize_workspace


def check_seller_workspace():
    # Windows CI может выдавать краткое имя или перенаправленный TEMP.
    # Создаём профиль по каноническому пути, сохраняя проверку _plain.
    with TemporaryDirectory(prefix="steam-cart-acceptance-", dir=Path(gettempdir()).resolve(strict=True)) as temporary:
        root = initialize_workspace(Path(temporary) / "profile", isolated=True)
        workspace = SellerWorkspace(root, isolated=True)
        try:
            workspace.save_settings("Проверка продавца", "RUB")
            workspace.operations().sandbox_queue("seed")
            studio = SellerStudio(workspace)
            draft = dict(source="local", offer="sandbox-queue-product", lot="sandbox-queue-product:FunPay",
                         name="Тестовый лот", description="Проверка", price="3", fee="0", margin="10", quantity=1)
            proposal = studio.save(draft, True)[0]["id"]
            action = studio.prepare_listing(proposal, True)[0]["id"]
        finally:
            workspace.close()
        reopened = SellerWorkspace(initialize_workspace(root, isolated=True), isolated=True)
        try:
            if reopened.settings()["name"] != "Проверка продавца":
                raise ValueError("Настройки не сохранились.")
            operations = reopened.operations()
            if operations.status()["queues"]["FunPay"]["готово"] != 1:
                raise ValueError("Очередь не сохранилась.")
            studio = SellerStudio(reopened)
            actions = studio.execute_listing_sandbox(action, True)
            if not any(row["id"] == action and row["state"] == "simulated" for row in actions):
                raise ValueError("Изменение тестового лота не подтверждено.")
            studio.execute_listing_sandbox(action, True)
            operations.sandbox_queue("process")
            result = operations.sandbox_queue("deliver")
            if not result["financial"] or not operations.sandbox_queue("deliver")["delivered"]:
                raise ValueError("Учёт тестовой выдачи не подтверждён.")
        finally:
            reopened.close()


def seller_restart_stage(profile, stage):
    """Внутренний этап проверки. Принимает только временный синтетический профиль."""
    root = Path(profile).absolute()
    temporary = Path(gettempdir()).resolve(strict=True)
    if (root.resolve() != root or root.name != "profile" or root.parent.parent != temporary
            or not root.parent.name.startswith("scm-restart-check-")
            or (root.parent / ".synthetic-check").read_text(encoding="utf-8") != "scm-restart-v1"):
        raise ValueError("Недопустимый профиль проверки.")
    def deny_network(event, args):
        if event == "socket.connect":
            raise OSError("Сеть отключена для проверки.")
    sys.addaudithook(deny_network)
    workspace = SellerWorkspace(initialize_workspace(root, isolated=True), isolated=True)
    try:
        operations = workspace.operations()
        if stage == "process":
            if operations.status()["queues"]["FunPay"]["готово"] != 1:
                raise ValueError("Очередь не сохранилась после запуска.")
            operations.sandbox_queue("process")
        elif stage == "deliver":
            if not operations.sandbox_queue("deliver")["financial"]:
                raise ValueError("Тестовая выдача не учтена.")
        elif stage == "verify":
            if workspace.settings()["name"] != "Проверка перезапуска":
                raise ValueError("Настройки не сохранились.")
            if not operations.sandbox_queue("deliver")["delivered"]:
                raise ValueError("Повтор тестовой выдачи не подтверждён.")
        else:
            raise ValueError("Неизвестный этап проверки.")
    finally:
        workspace.close()


def check_seller_restart():
    with TemporaryDirectory(prefix="scm-restart-check-", dir=Path(gettempdir()).resolve(strict=True)) as temporary:
        base = Path(temporary)
        (base / ".synthetic-check").write_text("scm-restart-v1", encoding="utf-8")
        root = initialize_workspace(base / "profile", isolated=True)
        workspace = SellerWorkspace(root, isolated=True)
        try:
            workspace.save_settings("Проверка перезапуска", "RUB")
            workspace.operations().sandbox_queue("seed")
        finally:
            workspace.close()
        command = ([sys.executable] if getattr(sys, "frozen", False) else
                   [sys.executable, str(Path(__file__).resolve().parents[1] / "desktop_app.py")])
        for stage in ("process", "deliver", "verify"):
            result = subprocess.run(command + ["--seller-acceptance-stage", str(root), stage],
                                    timeout=45, capture_output=True,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode:
                raise ValueError("Проверка перезапуска тестового магазина не пройдена: " + stage)
