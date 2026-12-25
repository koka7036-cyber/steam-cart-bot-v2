"""Рекомендации по локальному плану лотов. Публикация не выполняется."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json

from listing_preview import _normalized
from listing_snapshots import ListingSnapshot, _MAX_AGE, reconcile_listing_preview


def _revision(rows):
    encoded = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256(encoded).hexdigest()


def _aware(value):
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _validate_snapshot(snapshot):
    if (not isinstance(snapshot, ListingSnapshot) or snapshot.platform not in ("FunPay", "Playerok")
            or type(snapshot.complete) is not bool or not _aware(snapshot.captured_at)
            or not isinstance(snapshot.listings, tuple) or len(snapshot.listings) > 10000):
        raise ValueError("Некорректный снимок лотов")
    ids = set()
    for item in snapshot.listings:
        if (not isinstance(item, dict) or not isinstance(item.get("id"), str)
                or not item["id"].strip() or item["id"] != item["id"].strip()
                or not isinstance(item.get("title"), str) or not item["title"].strip()
                or item["id"] in ids):
            raise ValueError("Некорректный или повторный ID лота")
        ids.add(item["id"])
        localized = item.get("localized")
        if localized is not None and (
            not isinstance(localized, dict) or set(localized) != {"ru", "en"}
            or any(not isinstance(fields, dict) or set(fields) != {"title", "description"}
                   or any(value is not None and not isinstance(value, str) for value in fields.values())
                   for fields in localized.values())
        ):
            raise ValueError("Некорректные языковые поля снимка")


def _titles(row):
    titles = [row["title"]]
    translations = row.get("translations")
    if translations is not None:
        if not isinstance(translations, dict) or set(translations) != {"ru", "en"}:
            raise ValueError("Некорректные переводы черновика")
        for fields in translations.values():
            if not isinstance(fields, dict) or not isinstance(fields.get("title"), str):
                raise ValueError("Некорректное название перевода")
            titles.append(fields["title"])
    return {_normalized(title) for title in titles if isinstance(title, str) and title.strip()}


def _listing_titles(item):
    titles = [item["title"]]
    titles.extend(fields.get("title") for fields in (item.get("localized") or {}).values())
    return {_normalized(title) for title in titles if isinstance(title, str) and title.strip()}


def plan_listing_publication(reconciled_preview, snapshots, *, now=None, observations=None):
    """Дополнить проверенный предпросмотр рекомендациями без сетевых операций.

    Снимки и наблюдения являются локальными свидетельствами с неподтверждённым
    происхождением. Даже рекомендация создания или обновления не разрешает
    публикацию. Для создания нужен свежий полный снимок без совпадений названия,
    для обновления — точная привязка и подтверждённые поля.
    """
    now = datetime.now(timezone.utc) if now is None else now
    if not _aware(now):
        raise ValueError("Требуется время с часовым поясом")
    if (not isinstance(reconciled_preview, dict) or reconciled_preview.get("dry_run") is not True
            or not isinstance(reconciled_preview.get("rows"), list)
            or not 1 <= len(reconciled_preview["rows"]) <= 100
            or any(not isinstance(row, dict) for row in reconciled_preview["rows"])
            or _revision(reconciled_preview["rows"]) != reconciled_preview.get("revision")):
        raise ValueError("Некорректная версия предпросмотра")
    if snapshots is not None and not isinstance(snapshots, (tuple, list)):
        raise ValueError("Некорректный список снимков")
    if observations is not None and not isinstance(observations, dict):
        raise ValueError("Некорректные наблюдения")
    by_platform = {}
    for snapshot in snapshots or ():
        _validate_snapshot(snapshot)
        if snapshot.platform in by_platform:
            raise ValueError("Повторная площадка снимка")
        by_platform[snapshot.platform] = snapshot
    for key, snapshot in (observations or {}).items():
        _validate_snapshot(snapshot)
        if (not isinstance(key, tuple) or len(key) != 2 or key[0] != snapshot.platform
                or snapshot.complete or len(snapshot.listings) > 1
                or (snapshot.listings and snapshot.listings[0]["id"] != key[1])):
            raise ValueError("Некорректное наблюдение привязки")

    rows = reconciled_preview["rows"]
    for row in rows:
        if (row.get("platform") not in ("FunPay", "Playerok")
                or not isinstance(row.get("product_id"), str) or not row["product_id"]
                or type(row.get("ready")) is not bool or not isinstance(row.get("issues"), list)
                or not isinstance(row.get("snapshot_check"), dict)
                or (row.get("binding") is not None and not isinstance(row["binding"], str))
                or (row["ready"] and (not isinstance(row.get("title"), str) or not row["title"].strip()
                    or not isinstance(row.get("price"), str) or not isinstance(row.get("currency"), str)
                    or not isinstance(row.get("category"), str) or not isinstance(row.get("description"), str)
                    or type(row.get("lots")) is not int or row["lots"] < 1))):
            raise ValueError("Некорректная строка предпросмотра")
    source = {**reconciled_preview, "rows": [{key: value for key, value in row.items()
                                            if key != "snapshot_check"} for row in rows]}
    try:
        checked = reconcile_listing_preview(source, snapshots, now=now, observations=observations)
    except (KeyError, TypeError, ArithmeticError) as exc:
        raise ValueError("Некорректные данные сверки") from exc

    title_counts, binding_counts = Counter(), Counter()
    for row in rows:
        if row["ready"]:
            for title in _titles(row):
                title_counts[(row["platform"], title)] += 1
            if row.get("binding"):
                binding_counts[(row["platform"], row["binding"])] += 1
    planned = []
    for row, verified in zip(rows, checked["rows"]):
        check = verified["snapshot_check"]
        action, reasons = "ручная проверка", []
        snapshot = by_platform.get(row["platform"])
        binding = row.get("binding")
        observed = (observations or {}).get((row["platform"], binding))
        selected = observed if observed and (snapshot is None or observed.captured_at >= snapshot.captured_at) else snapshot
        if not row["ready"] or row["issues"]:
            reasons.append("Локальный черновик не готов.")
        elif (any(title_counts[(row["platform"], title)] > 1 for title in _titles(row))
              or (binding and binding_counts[(row["platform"], binding)] > 1)):
            reasons.append("Название или привязка повторяется в пакете.")
        elif check != row["snapshot_check"]:
            reasons.append("Сведения сверки изменились. Повторите предпросмотр.")
        elif selected is None or not 0 <= (now - selected.captured_at).total_seconds() <= _MAX_AGE.total_seconds():
            reasons.append("Нет свежего снимка с подтверждённым временем.")
        elif not binding:
            names = _titles(row)
            candidates = any(names & _listing_titles(item) for item in selected.listings)
            # Наблюдения отдельных привязок могут указывать на дубликат даже вне полного снимка.
            candidates |= any(
                names & _listing_titles(item)
                for (platform, _), observation in (observations or {}).items()
                if platform == row["platform"] for item in observation.listings
            )
            if candidates:
                reasons.append("Название совпадает с возможным существующим лотом.")
            elif not selected.complete:
                reasons.append("Неполный снимок не подтверждает отсутствие лота.")
            else:
                action = "создание"
                reasons.append("В полном снимке не найдено совпадающих названий.")
        else:
            found = next((item for item in selected.listings if item["id"] == binding), None)
            if found is None:
                reasons.append("Точная привязка не подтверждена.")
            elif row["platform"] == "Playerok" and found.get("playerok_status") != "APPROVED":
                reasons.append("Активный статус Playerok не подтверждён.")
            elif check["unverified"] or check.get("playerok_attention"):
                reasons.append("Не все поля или состояние лота подтверждены.")
            elif check["differences"]:
                action = "обновление"
                reasons.append("По точной привязке обнаружены отличия.")
            else:
                action = "без изменений"
                reasons.append("Поля совпадают по точной привязке.")
        planned.append({**row, "publication_plan": {"action": action, "reasons": reasons}})
    return {**reconciled_preview, "rows": planned, "revision": _revision(planned), "dry_run": True,
            "источник_подтвержден": False}
