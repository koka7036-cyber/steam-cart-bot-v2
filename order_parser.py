"""Pure parsing helpers for FunPay order messages; no network or bot imports."""
import html
import re


def is_paid_order_notification(order_text):
    """Require explicit payment-success wording; order creation alone isn't proof of payment."""
    text = html.unescape(order_text or "").lower().replace("ё", "е")
    if re.search(
        r"\bне\s+(?:оплатил|оплачен|оплачена|оплачено|оплачены)\b|"
        r"\bоплата\s+не\s+(?:прошла|получена|подтверждена)\b",
        text,
    ):
        return False

    paid_markers = (
        # FunPay's system message includes the buyer's nickname between "Покупатель" and "оплатил".
        r"\bпокупатель\b[\s\S]{0,120}\bоплатил(?:\s+заказ)?\b",
        r"\b(?:покупатель\s+)?оплатил(?:\s+заказ)?\b",
        r"\bзаказ\s+(?:успешно\s+)?оплачен(?:а|о|ы)?\b",
        r"\bоплата\s+(?:успешно\s+)?(?:прошла|получена|подтверждена|успешна)\b",
        r"\b(?:успешная|успешную)\s+оплата\b",
        r"\bплат[её]ж\s+(?:получен|успешен|подтвержден)\b",
        r"\bbuyer\b[\s\S]{0,120}\bpaid\s+(?:for\s+)?(?:order\b)?",
        r"\border\s*(?:#[A-Z0-9]{4,24})?\s+(?:has\s+been\s+)?paid\b",
        r"\bpayment\s+(?:was\s+)?(?:received|successful|confirmed)\b",
    )
    return any(re.search(pattern, text) for pattern in paid_markers)


def is_funpay_completion_notification(order_text):
    """Recognize FunPay's authenticated buyer-confirmation event."""
    text = html.unescape(order_text or "").lower().replace("ё", "е")
    markers = (
        r"\bпокупатель\b[\s\S]{0,160}\bподтвердил(?:а)?\b[\s\S]{0,160}\bвыполнени",
        r"\bзаказ\b[\s\S]{0,120}\bподтвержден\b[\s\S]{0,120}\bпокупател",
        r"\bbuyer\b[\s\S]{0,160}\bconfirmed\b[\s\S]{0,160}\border",
        r"\border\b[\s\S]{0,120}\bcompleted\b[\s\S]{0,120}\bby\s+buyer",
    )
    has_order_number = bool(re.search(
        r"(?:заказ(?:у|а|ом)?|order)\s*[№#]?\s*[A-Z0-9]{4,24}\b",
        text, re.IGNORECASE,
    ))
    return has_order_number and any(re.search(pattern, text) for pattern in markers)


def is_funpay_refund_notification(order_text):
    """Recognize an explicit system refund/return notification for a numbered order."""
    text = html.unescape(order_text or "").lower().replace("ё", "е")
    refund_markers = (
        r"\bпродавец\b[\s\S]{0,160}\bвернул(?:а)?\s+деньги\b[\s\S]{0,160}\bпокупател",
        r"\bденьги\s+возвращены\b[\s\S]{0,120}\bзаказ\b",
        r"\bвозврат\s+(?:денег|средств)\b[\s\S]{0,120}\bзаказ\b",
        r"\brefund(?:ed)?\b[\s\S]{0,160}\border\b",
        r"\bseller\b[\s\S]{0,120}\brefunded?\b[\s\S]{0,120}\bbuyer\b",
    )
    has_order_number = bool(re.search(
        r"(?:заказ(?:у|а|ом)?|order)\s*[№#]?\s*[A-Z0-9]{4,24}\b",
        text,
        re.IGNORECASE,
    ))
    return has_order_number and any(re.search(pattern, text) for pattern in refund_markers)


def detect_order_sets_and_quantity(order_text):
    """Return (sets_per_item, quantity) for supported FunPay card-set listings."""
    text = html.unescape(order_text or "").lower().replace("ё", "е")
    five_set_patterns = (
        r"\bset\s*5\b",
        r"5\s*(?:полных\s*)?(?:сет(?:а|ов|ы)?|набор(?:а|ов|ы)?)",
        r"(?:пять)\s*(?:полных\s*)?(?:сет(?:а|ов|ы)?|набор(?:а|ов|ы)?)",
        r"25\s*карт",
        r"500\s*xp",
    )
    one_set_patterns = (
        r"\bset\s*1\b",
        r"1\s*(?:полный\s*)?(?:сет|набор)",
        r"(?:один|одна)\s*(?:полный\s*)?(?:сет|набор)",
        r"5\s*шт\s*=\s*100\s*xp",
        r"100\s*xp",
    )
    if any(re.search(pattern, text) for pattern in five_set_patterns):
        sets_per_item = 5
    elif any(re.search(pattern, text) for pattern in one_set_patterns):
        sets_per_item = 1
    else:
        sets_per_item = None

    quantity = 1
    quantity_token = r"([0-9](?:[0-9., ]*[0-9])?)"
    quantity_patterns = (
        rf"(?:количество|кол-во|кол\.?|quantity|экземпляр(?:ов|а)?)\s*[:xх=]?\s*{quantity_token}",
        rf"(?:x|х)\s*{quantity_token}",
        rf"\b{quantity_token}\s*(?:шт(?:ук)?|экземпляр(?:а|ов)?)\b",
    )
    for pattern in quantity_patterns:
        match = re.search(pattern, text)
        if match:
            raw_quantity = match.group(1)
            if not raw_quantity.isascii() or not raw_quantity.isdigit() or len(raw_quantity) > 9:
                quantity = None
            else:
                parsed_quantity = int(raw_quantity)
                quantity = parsed_quantity if parsed_quantity > 0 else None
            break
    return sets_per_item, quantity
