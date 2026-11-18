def recover_interrupted_funpay_deliveries():
    """Quarantine interrupted Steam requests; never retry an ambiguous POST."""
    changed_keys = []
    with funpay_orders_lock:
        data = load_funpay_orders()
        for key, record in data["orders"].items():
            if isinstance(record, dict) and record.get("status") == "sending":
                record["status"] = "delivery_uncertain"
                record["updated_at"] = int(time.time())
                record.setdefault("notes", []).append(
                    "Бот перезапустился во время отправки Steam-предложения; повторная отправка заблокирована во избежание дубля."
                )
                changed_keys.append(key)
                log_funpay_audit(
                    key,
                    "restart_recovery",
                    "sending",
                    "quarantine_delivery",
                    "delivery_uncertain",
                )
        if changed_keys:
            save_json(FP_ORDERS_FILE, data)

    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    voucher_changes = False
    for code, voucher in db.get("vouchers", {}).items():
        if isinstance(voucher, dict) and voucher.get("delivery_state") == "sending":
            voucher["delivery_state"] = "uncertain"
            voucher["delivery_error"] = "Бот перезапустился во время запроса; проверь историю Steam вручную."
            voucher_changes = True
            changed_keys.append(f"код {code}")
    if voucher_changes:
        save_json(DB_FILE, db)