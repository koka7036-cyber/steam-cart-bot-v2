"""Подключение read-only источников к планировщику локального резерва Playerok."""
from __future__ import annotations

from pathlib import Path
import time
from dataclasses import replace

from services.playerok_steam_reservation import спланировать_резерв_steam_playerok


def создать_планировщик_steam_playerok(data_root, project_root, store):
    """Создать функцию без чтения файлов и сети до запроса подтверждённого заказа."""
    data = Path(data_root)
    project = Path(project_root)

    def plan(record, event, quantity, catalog):
        from services.asf_remote_store import RemoteAsfStore
        from services.playerok_verified_digital import проверить_цифровой_заказ_playerok
        from services.steam_asf_inventory_adapter import validate_asf_reconciliation_page
        from services.steam_move_preview import source_signature
        from services.steam_profile_snapshot_source import (
            подтвердить_владельца_steam, прочитать_подтверждённые_снимки_профилей_steam,
        )
        from services.steam_route_advisory import прочитать_legacy_резервы_steam
        from services.steam_set_product_rules import SteamSetProductRules
        from steam_accounts import загрузить_аккаунты
        from steam_asf import check_steam_id_binding_for_dashboard, get_inventory_for_dashboard

        verified = проверить_цифровой_заказ_playerok(record, event, количество=quantity)
        if verified.покупка is None:
            raise ValueError("Оплата Playerok не подтверждена")
        try:
            paths = (data / "steam_accounts.json", data / "steam_set_rules.json",
                     data / "funpay_orders.json", data / "vouchers.json")
            signatures = tuple(map(source_signature, paths))
            accounts = загрузить_аккаунты(paths[0])
            rules = SteamSetProductRules.загрузить(paths[1], (p.product_id for p in catalog))
            remote = RemoteAsfStore(project)

            def identity(bot, owner):
                return check_steam_id_binding_for_dashboard(bot, owner, client_factory=remote.client_for_bot)

            def inventory(bot):
                page = get_inventory_for_dashboard(bot, client_factory=remote.client_for_bot)
                validate_asf_reconciliation_page(page)
                return page

            started = time.monotonic()
            snapshots = прочитать_подтверждённые_снимки_профилей_steam(accounts, identity, inventory)
            snapshots = replace(snapshots, получено_монотонно=started)
            for name, owner in zip(snapshots.порядок_профилей, snapshots.steamid64_по_профилям, strict=True):
                подтвердить_владельца_steam(identity, accounts["accounts"][name]["asf_bot"], owner)
            legacy = прочитать_legacy_резервы_steam(paths[2], paths[3], strict=True)
            if signatures != tuple(map(source_signature, paths)):
                raise ValueError("Исходные данные Steam изменились. Требуется повторная сверка.")
        except (OSError, ValueError) as exc:
            # Сбой источника допускает повтор очереди. Ошибки самого плана проверяются ниже.
            raise RuntimeError("Не удалось подтвердить источники Steam") from exc
        return спланировать_резерв_steam_playerok(
            record=record, event=event, quantity=quantity, catalog=catalog,
            rules=rules, snapshots=snapshots, store=store, legacy=legacy,
        )

    return plan
