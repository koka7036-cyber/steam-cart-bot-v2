"""Проверка параметров и ответа сравнения цен для панели."""
from datetime import datetime
from decimal import Decimal
import re
import unicodedata
from urllib.parse import parse_qs

from services.pricing_rules import match_pricing_rules
from decimal_limits import is_within_monetary_range
from log_redaction import redact_text


MAX_PRICING_RESPONSE_BYTES = 1024 * 1024

_PLATFORMS = ("FunPay", "Playerok")
_FIELDS = {"товар_id", "название", "площадка", "валюта", "базовая_цена", "комиссия_продажи",
           "минимальная_цена", "минимум_рынка", "снимок_utc", "предложенная_цена",
           "прибыль_после_комиссии", "изменение_процентов", "статус", "причина"}


def _number(value, *, signed=False):
    if (not isinstance(value, str) or len(value) > 128
            or not re.fullmatch(r"-?[0-9]+(?:[.][0-9]+)?", value, re.ASCII)):
        raise ValueError("Некорректное число")
    number = Decimal(value)
    if not is_within_monetary_range(number) or (not signed and number < 0):
        raise ValueError("Число вне диапазона")
    return number


def _query_params(query):
    if (type(query) is not str or len(query) > 2048 or not query.isascii()
            or re.search(r"%(?![0-9a-fA-F]{2})", query)):
        raise ValueError("Некорректная строка параметров")
    params = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=8,
                      encoding="utf-8", errors="strict")
    required = {"mode", "margin", "supplier_fee", "max_change", "funpay_fee", "playerok_fee"}
    if not required <= set(params) or set(params) - required - {"limit", "product_id"} or any(len(v) != 1 for v in params.values()):
        raise ValueError("Неоднозначные параметры")
    product = params.get("product_id", [None])[0]
    if product is not None and (
        not product or product != product.strip() or len(product) > 128
        or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in product)
        or redact_text(product) != product or "[REDACTED]" in product.upper()
        or re.search(r"(?i)\b(?:token|password|secret|api[_-]?key|authorization)\s*[:=]\s*\S+", product)
    ):
        raise ValueError("Некорректный ID товара")
    return params


def parse_product_filter(query):
    """Точный ID товара или None. Проверяет также остальные параметры сценария."""
    parse_query(query)
    return _query_params(query).get("product_id", [None])[0]


def parse_query(query):
    params = _query_params(query)
    mode = params["mode"][0]
    if mode not in {"safe", "competitive"}:
        raise ValueError("Неизвестный режим")
    raw_limit = params.get("limit", ["50"])[0]
    if not re.fullmatch(r"[0-9]{1,3}", raw_limit, re.ASCII) or not 1 <= int(raw_limit) <= 100:
        raise ValueError("Некорректный лимит")
    margin = _number(params["margin"][0])
    fees = {"FunPay": _number(params["funpay_fee"][0]), "Playerok": _number(params["playerok_fee"][0])}
    supplier = _number(params["supplier_fee"][0])
    change = _number(params["max_change"][0])
    if any(margin + fee >= 1 for fee in fees.values()) or change > 100:
        raise ValueError("Маржа, комиссии или предел изменения вне диапазона")
    return int(raw_limit), mode, margin, fees, supplier, change


def _text(value, limit):
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError("Некорректный текст ответа")
    return value


def validate_response(payload, limit, mode, fees):
    if (not isinstance(payload, dict) or set(payload) != {"лимит", "режим", "обрезано", "база", "строки"}
            or type(payload["лимит"]) is not int or payload["лимит"] != limit or payload["режим"] != mode
            or type(payload["обрезано"]) is not bool or payload["база"] != "цена_каталога"
            or not isinstance(payload["строки"], list) or len(payload["строки"]) > 2 * limit
            or len(payload["строки"]) % 2):
        raise ValueError("Некорректный ответ сравнения")
    seen = set()
    rows = []
    for index, row in enumerate(payload["строки"]):
        platform = _PLATFORMS[index % 2]
        if (not isinstance(row, dict) or set(row) not in (_FIELDS, _FIELDS | {"правило"})
                or row["площадка"] != platform):
            raise ValueError("Некорректная строка сравнения")
        for field, size in (("товар_id", 128), ("название", 200), ("валюта", 12), ("причина", 200)):
            _text(row[field], size)
        if index % 2 == 0:
            if row["товар_id"] in seen:
                raise ValueError("Повтор товара")
            seen.add(row["товар_id"])
        else:
            for field in ("товар_id", "название", "валюта", "базовая_цена", "правило"):
                if row.get(field) != rows[-1].get(field):
                    raise ValueError("Строки товара расходятся")
        rule = None
        if "правило" in row:
            entry = row["правило"]
            match_pricing_rules([entry])
            rule = entry["rule"]
            if rule["scope"] == "product" and rule["key"] != row["товар_id"]:
                raise ValueError("Правило относится к другому товару")
        expected_fee = Decimal(rule[platform.lower() + "_fee"]) if rule else fees[platform]
        if _number(row["комиссия_продажи"]) != expected_fee:
            raise ValueError("Комиссия не подтверждена")
        for field in ("базовая_цена", "минимальная_цена", "минимум_рынка", "предложенная_цена",
                      "прибыль_после_комиссии", "изменение_процентов"):
            value = row[field]
            if value is not None:
                _number(value, signed=field in ("прибыль_после_комиссии", "изменение_процентов"))
        mismatch = bool(rule and (row["валюта"] not in ("RUB", "USD", "EUR")
                                 or rule["currency"] not in ("*", row["валюта"])))
        if (row["базовая_цена"] is None or (row["минимальная_цена"] is None) != mismatch
                or (mismatch and row["статус"] != "остановить")):
            raise ValueError("Отсутствует база расчёта")
        if row["снимок_utc"] is not None:
            datetime.strptime(_text(row["снимок_utc"], 20), "%Y-%m-%dT%H:%M:%SZ")
        if row["статус"] not in {"dry_run", "остановить"}:
            raise ValueError("Некорректный статус")
        if row["статус"] == "dry_run" and (row["предложенная_цена"] is None or row["прибыль_после_комиссии"] is None):
            raise ValueError("Нет результата расчёта")
        if row["статус"] == "остановить" and any(row[key] is not None for key in
                ("предложенная_цена", "прибыль_после_комиссии", "изменение_процентов")):
            raise ValueError("Противоречивый результат")
        rows.append(dict(row))
    return {**payload, "строки": rows}
