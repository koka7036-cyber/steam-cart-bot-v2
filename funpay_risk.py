"""Безопасный адаптер FunPay для пробной проверки выдачи.

Модуль не выполняет FunPay/Steam операции и не хранит trade-ссылки.
Он связывает фактическое состояние заказа, резерва и доступного склада
с общим детерминированным контролем риска.
"""
from __future__ import annotations

from dataclasses import dataclass

from risk_control import КонтекстРиска, РежимРиска, РезультатРиска, РешениеРиска, оценить_риск
from services.steam_offer_service import classify_recipient_match, normalize_steam_account_id


def получатель_подтверждён_для_предпросмотра(заказ: dict, partner_id: object) -> bool:
    """Require an independent admin attestation and a matching latest trade URL partner."""
    if not isinstance(заказ, dict) or заказ.get("payment_terms_mismatch"):
        return False
    if заказ.get("manual_review_reason"):
        return False
    evidence = заказ.get("expected_recipient_verification")
    if not isinstance(evidence, dict) or evidence.get("source") != "admin_independent_attestation":
        return False
    verified_by = evidence.get("verified_by")
    verified_at = evidence.get("verified_at")
    if (
        isinstance(verified_by, bool) or not isinstance(verified_by, int) or verified_by <= 0
        or isinstance(verified_at, bool) or not isinstance(verified_at, int) or verified_at <= 0
    ):
        return False
    expected_id = normalize_steam_account_id(заказ.get("expected_steam_partner_id"))
    actual_id = normalize_steam_account_id(partner_id)
    attested_id = normalize_steam_account_id(evidence.get("expected_partner_id"))
    return bool(
        expected_id
        and expected_id == attested_id
        and actual_id
        and classify_recipient_match(expected_id, actual_id) == "same_profile"
    )


@dataclass(frozen=True)
class ПредварительныйПросмотрВыдачи:
    """Безопасное описание предполагаемой выдачи без чувствительных данных."""

    ключ_заказа: str
    статус: str
    наборов: int
    карточек: int
    ссылка_проверена: bool
    резерв_готов: bool
    склад_готов: bool
    доступных_наборов: int | None


def _проверить_резерв(заказ: dict, наборов: int) -> tuple[bool, int]:
    резерв = заказ.get("reservation")
    if not isinstance(резерв, dict):
        return False, 0

    идентификаторы = резерв.get("asset_ids")
    расположения = резерв.get("asset_locations")
    if not isinstance(идентификаторы, list) or not isinstance(расположения, list):
        return False, 0

    нормализованные = [str(значение) for значение in идентификаторы if str(значение)]
    идентификаторы_расположений = [
        str(элемент.get("asset_id", ""))
        for элемент in расположения
        if isinstance(элемент, dict)
    ]
    ожидаемое_количество = наборов * 5

    готов = (
        наборов > 0
        and len(нормализованные) == ожидаемое_количество
        and len(set(нормализованные)) == len(нормализованные)
        and len(расположения) == ожидаемое_количество
        and len(set(идентификаторы_расположений)) == len(идентификаторы_расположений)
        and set(нормализованные) == set(идентификаторы_расположений)
    )
    return готов, len(нормализованные)


def оценить_выдачу_в_пробном_режиме(
    заказ: dict,
    *,
    ссылка_проверена: bool,
    авторизован: bool,
    доступные_наборы: int | None = None,
) -> tuple[РезультатРиска, ПредварительныйПросмотрВыдачи]:
    """Проверить готовность заказа, резерва или склада без изменения состояния."""

    if not isinstance(заказ, dict):
        raise ValueError("Запись заказа повреждена.")

    статус = str(заказ.get("status") or "unknown")
    try:
        наборов = int(заказ.get("sets_total", 0) or 0)
    except (TypeError, ValueError):
        наборов = 0

    резерв_готов, количество_зарезервированных = _проверить_резерв(заказ, наборов)
    склад_готов = (
        isinstance(доступные_наборы, int)
        and not isinstance(доступные_наборы, bool)
        and доступные_наборы >= наборов > 0
    )

    предпросмотр = ПредварительныйПросмотрВыдачи(
        ключ_заказа=str(заказ.get("key") or заказ.get("funpay_order_number") or ""),
        статус=статус,
        наборов=наборов,
        карточек=количество_зарезервированных,
        ссылка_проверена=bool(ссылка_проверена),
        резерв_готов=резерв_готов,
        склад_готов=склад_готов,
        доступных_наборов=(
            доступные_наборы if isinstance(доступные_наборы, int) else None
        ),
    )

    безопасные_состояния = {
        "awaiting_input",
        "input_received",
        "reserved",
        "review",
        "retry_required",
    }
    готовность_товара = (
        резерв_готов
        if статус == "reserved"
        else склад_готов or резерв_готов
    )
    условия_выполнены = (
        статус in безопасные_состояния
        and not заказ.get("funpay_refunded")
        and not заказ.get("steam_trade_offer_id")
        and bool(ссылка_проверена)
        and готовность_товара
    )

    контекст = КонтекстРиска(
        режим=РежимРиска.ПРОБНЫЙ_ЗАПУСК,
        авторизован=bool(авторизован),
        состояние_известно=статус in безопасные_состояния,
        условия_выполнены=условия_выполнены,
        предварительный_просмотр_готов=True,
    )
    результат = оценить_риск(контекст)
    return результат, предпросмотр


def оценить_реальную_выдачу(
    заказ: dict,
    *,
    ссылка_проверена: bool,
    авторизован: bool,
    доступные_наборы: int | None = None,
    разрешение_оператора: bool = False,
) -> tuple[РезультатРиска, ПредварительныйПросмотрВыдачи]:
    """Проверить реальную выдачу и намеренно остановить её до отдельного разрешения."""

    результат_просмотра, просмотр = оценить_выдачу_в_пробном_режиме(
        заказ,
        ссылка_проверена=ссылка_проверена,
        авторизован=авторизован,
        доступные_наборы=доступные_наборы,
    )
    if результат_просмотра.решение is РешениеРиска.ОСТАНОВИТЬ:
        return результат_просмотра, просмотр

    if разрешение_оператора:
        return (
            РезультатРиска(РешениеРиска.РАЗРЕШИТЬ, "разрешено_оператором_для_одного_теста"),
            просмотр,
        )
    результат = РезультатРиска(
        РешениеРиска.ОСТАНОВИТЬ,
        "для_реальной_операции_требуется_отдельное_разрешение",
    )
    return результат, просмотр
