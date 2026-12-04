"""FunPay domain facade used during the incremental bot decomposition.

The underlying parsers and ledger transitions remain in ``funpay_orders`` for
backward compatibility. This module is the stable import boundary for future
network/service extraction and contains no FunPay write operation by itself.
"""
from funpay_orders import (
    compact_funpay_text,
    collect_consumed_asset_ids,
    collect_consumed_asset_ids_by_steamid,
    consume_reserved_assets,
    download_text_attachment,
    extract_order_number,
    extract_steam_trade_url,
    extract_text_attachment_href,
    filter_reserved_assets,
    find_open_order_for_chat,
    funpay_cold_start_blockers,
    funpay_input_signature,
    inventory_cache_freshness_error,
    message_signature,
    open_orders_for_chat,
    parse_funpay_history_payload,
    payment_key,
    register_payment,
    restore_reserved_assets,
    summarize_funpay_chat_diagnostics,
    voucher_redemption_block_reason,
    voucher_reset_block_reason,
)

__all__ = [name for name in globals() if not name.startswith("_")]
