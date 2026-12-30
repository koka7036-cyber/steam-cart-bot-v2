"""Проверка установленного приложения на отдельном дисковом профиле."""
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir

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
