"""Подготовка выбранного предложения из локального снимка G-Engine."""
from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
import re

from services.gengine_catalog_preview import decode_gengine_snapshot
from services.supplier_catalog_staging import StagingConflict, _revision, prepare_supplier_product


def prepare_gengine_staging(staging, snapshot, currency, external_id, mapping):
    """Проверить предложение и сопоставление без записи или обращения к поставщику."""
    if (not isinstance(external_id, str)
            or not re.fullmatch(r"[1-9][0-9]{0,18}:[1-9][0-9]{0,18}:[1-9][0-9]{0,18}", external_id, re.ASCII)):
        raise ValueError("Некорректный идентификатор предложения")
    offers = decode_gengine_snapshot(snapshot, currency)
    matches = [offer for offer in offers if
               f"{offer.товар_id}:{offer.номинал_id}:{offer.предложение_id}" == external_id]
    if len(matches) != 1:
        raise StagingConflict("Предложение отсутствует или неоднозначно")
    item = replace(matches[0].как_товар_поставщика(), поставщик="G-Engine (локальный снимок)")
    result = prepare_supplier_product(item, mapping)
    product = result["product"]
    if any(p.product_id == product["product_id"] or
           (p.source, p.source_product_id) == (product["source"], product["source_product_id"])
           for p in staging.read_products()):
        raise StagingConflict("Товар уже есть в рабочем каталоге")
    staging._check_staged(product)
    revision = _revision({"snapshot": sha256(snapshot.encode("utf-8")).hexdigest(), "prepared": result})
    return {**result, "revision": revision}


def save_gengine_staging(staging, snapshot, currency, external_id, mapping, revision, *, confirm):
    """Сохранить только в подготовленный каталог после повторной проверки."""
    if confirm is not True:
        raise ValueError("Требуется подтверждение подготовки")
    result = prepare_gengine_staging(staging, snapshot, currency, external_id, mapping)
    if not isinstance(revision, str) or revision != result["revision"]:
        raise StagingConflict("Снимок или сопоставление изменились. Повторите проверку")
    product = result["product"]
    staging._persist([product], {product["product_id"]: result["supplier_metadata"]})
    return result
