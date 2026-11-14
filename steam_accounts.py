"""Pure helpers for multi-account Steam support (no network, no secrets in output)."""
import os
import re
import hashlib
from urllib.parse import unquote

ACCOUNT_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,48}$")
LEGACY_ACCOUNT_ID = "legacy"
ACCOUNT_MISMATCH_MESSAGE = (
    "Steam-аккаунт не подтверждён: сессия принадлежит другому аккаунту. "
    "Склад не обновлён, Trade недоступен. Авторизуй выбранный аккаунт заново."
)


def is_valid_account_id(value) -> bool:
    return isinstance(value, str) and bool(ACCOUNT_ID_RE.fullmatch(value))


def normalize_steam_id(value) -> str:
    """Return a SteamID64 string or '' (ASF reports 0 for an offline bot)."""
    text = str(value if value is not None else "").strip()
    return text if text.isdigit() and len(text) == 17 and text.startswith("7656") else ""


def mask_steam_id(steam_id) -> str:
    text = normalize_steam_id(steam_id)
    return ("•" * 13 + text[-4:]) if text else "не определён"


def cookie_steam_id(cookie) -> str:
    """SteamID64 stored in a steamLoginSecure value ('<id>%7C%7C<token>'); never the token."""
    if not isinstance(cookie, str) or not cookie:
        return ""
    return normalize_steam_id(unquote(cookie).split("||", 1)[0])


def normalize_accounts_state(raw) -> dict:
    """Validate the stored accounts file; invalid entries are dropped, never repaired."""
    state = {"active": None, "accounts": {}}
    if not isinstance(raw, dict):
        return state
    accounts = raw.get("accounts")
    if isinstance(accounts, dict):
        for account_id, entry in accounts.items():
            if not is_valid_account_id(account_id) or not isinstance(entry, dict):
                continue
            asf_bot = str(entry.get("asf_bot") or account_id)
            if not is_valid_account_id(asf_bot):
                continue
            state["accounts"][account_id] = {
                "asf_bot": asf_bot,
                "display_name": str(entry.get("display_name") or account_id)[:64],
                "steam_id": normalize_steam_id(entry.get("steam_id")),
            }
    active = raw.get("active")
    if isinstance(active, str) and active in state["accounts"]:
        state["active"] = active
    return state


def account_session_path(sessions_dir: str, account_id: str) -> str:
    if not is_valid_account_id(account_id):
        raise ValueError("Некорректный идентификатор Steam-аккаунта.")
    return os.path.join(sessions_dir, f"{account_id}.json")


def account_cache_name(account_id, steam_id):
    """Derive a flat, case-sensitive account and SteamID-specific WAL target."""
    steam_id = normalize_steam_id(steam_id)
    if not is_valid_account_id(account_id) or not steam_id:
        raise ValueError("Steam-аккаунт или SteamID не подтверждён.")
    digest = hashlib.sha256(account_id.encode("utf-8")).hexdigest()
    return f"inventory_cache_{digest}_{steam_id}.json"


def is_account_cache_name(name):
    return isinstance(name, str) and bool(re.fullmatch(
        r"inventory_cache_[0-9a-f]{64}_7656[0-9]{13}\.json", name
    ))


def bind_legacy_reservations(ledger, database, account):
    """Stage attribution of unbound reservations; do not mutate inputs."""
    import copy

    if (
        account.get("account_id") != "cisternamnesty"
        or account.get("asf_bot") != "cisternamnesty"
        or not normalize_steam_id(account.get("steam_id"))
    ):
        raise ValueError("SteamID аккаунта cisternamnesty не подтверждён.")
    if not isinstance(ledger.get("orders"), dict) or not isinstance(database.get("vouchers"), dict):
        raise ValueError("Журнал резервов имеет некорректную структуру.")
    ledger = copy.deepcopy(ledger)
    database = copy.deepcopy(database)
    binding = {"account_id": account["account_id"], "steam_id": account["steam_id"]}
    changed = False
    for record in ledger["orders"].values():
        if not isinstance(record, dict):
            raise ValueError("Некорректный заказ.")
        reservation = record.get("reservation")
        if reservation is None:
            continue
        if not isinstance(reservation, dict):
            raise ValueError("Некорректный резерв.")
        if "account_id" not in reservation and "steam_id" not in reservation:
            reservation.update(binding)
            changed = True
        elif not is_valid_account_id(reservation.get("account_id")) or not normalize_steam_id(reservation.get("steam_id")):
            raise ValueError("Привязка резерва неполная или повреждена.")
        elif reservation["account_id"] == account["account_id"] and reservation["steam_id"] != account["steam_id"]:
            raise ValueError("SteamID существующего резерва cisternamnesty не совпадает с ASF.")
    for voucher in database["vouchers"].values():
        if not isinstance(voucher, dict):
            raise ValueError("Некорректный voucher.")
        if not voucher.get("reserved_asset_ids"):
            continue
        binding_data = voucher.get("steam_account")
        if binding_data is None:
            voucher["steam_account"] = dict(binding)
            changed = True
        elif not isinstance(binding_data, dict) or not is_valid_account_id(binding_data.get("account_id")) or not normalize_steam_id(binding_data.get("steam_id")):
            raise ValueError("Привязка voucher-резерва неполная или повреждена.")
        elif binding_data["account_id"] == account["account_id"] and binding_data["steam_id"] != account["steam_id"]:
            raise ValueError("SteamID существующего voucher-резерва cisternamnesty не совпадает с ASF.")
    return ledger, database, changed


def session_mismatch_error(expected_steam_id, cookie):
    """None only when the cookie provably belongs to the expected SteamID."""
    expected = normalize_steam_id(expected_steam_id)
    if not expected or cookie_steam_id(cookie) != expected:
        return ACCOUNT_MISMATCH_MESSAGE
    return None


def cache_binding_error(cache, active_account, configured_mode: bool):
    """Reject a stock cache that was not built for the active account."""
    if not isinstance(cache, dict):
        return "Структура кэша склада повреждена."
    if not isinstance(active_account, dict):
        return "Активный Steam-аккаунт не выбран; склад недоступен."
    binding = cache.get("steam_account")
    if not isinstance(binding, dict):
        if configured_mode:
            return (
                "Кэш склада не привязан к Steam-аккаунту. "
                "Выбери аккаунт и нажми «🔄 Обновить кэш склада»."
            )
        return None
    if binding.get("account_id") != active_account.get("account_id"):
        return (
            "Кэш склада принадлежит другому Steam-аккаунту. "
            "Нажми «🔄 Обновить кэш склада» для активного аккаунта."
        )
    expected = normalize_steam_id(active_account.get("steam_id"))
    if not expected or normalize_steam_id(binding.get("steam_id")) != expected:
        return "SteamID кэша склада не совпадает с активным аккаунтом. Обнови кэш склада."
    return None
