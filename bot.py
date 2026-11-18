    if response.status_code >= 500 or response.status_code == 429:
        if response.status_code == 429:
            return "unknown", "Steam вернул HTTP 429 (ограничение частоты); результат создания предложения неясен.", None
        return "unknown", f"Steam вернул HTTP {response.status_code}; результат создания предложения неясен.", None
    try:
        res_json = response.json()
    except (ValueError, requests.RequestException):
        if response.status_code >= 400:
            return "failed", f"Steam отклонил запрос (HTTP {response.status_code}).", None
        return "unknown", "Steam вернул непонятный ответ; результат создания предложения неясен.", None

    if response.status_code >= 400 or not isinstance(res_json, dict):
        return "failed", f"Steam отклонил запрос (HTTP {response.status_code}).", None
    if "tradeofferid" not in res_json:
        error_text = str(res_json.get("strError") or "").strip()[:240]
        if error_text:
            return "failed", f"Steam отклонил обмен: {error_text}", None
        # A successful HTTP response without an offer ID is not proof that the
        # offer was rejected. Keep the result quarantined and never retry automatically.
        return "unknown", "Steam не вернул ID предложения и не сообщил явный отказ; результат неясен.", None
