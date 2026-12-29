"""Read-only inspection of plugin manifests; never imports plugin code."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from log_redaction import redact_text
from plugin_registry import МанифестМодуля, ОшибкаМодуля, РеестрМодулей, УровеньДоверия

_PLUGIN_MANIFEST_MAX_BYTES = 1024 * 1024
_PLUGIN_MANIFEST_MAX_ITEMS = 1000
_PLUGIN_PREVIEW_MAX_CHARS = 3500
_PLUGIN_PREVIEW_MARKER = "… остальные записи скрыты по ограничению размера."
_INSTALLED_PLUGIN_STATUS_MAX_CHARS = 1800


def _safe_preview_field(value: object, limit: int) -> str:
    text = redact_text(value).strip()
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return html.escape(text)


def _safe_catalog_field(value: object, limit: int) -> str:
    text = redact_text(value).strip()
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text


def _safe_catalog_list_field(value: object, limit: int = 180) -> str:
    if not isinstance(value, (tuple, list)):
        return "не удалось проверить"
    if not value:
        return "нет"
    items = [
        _safe_catalog_field(item, 80)
        for item in value[:20]
        if isinstance(item, str)
    ]
    if not items:
        return "не удалось проверить"
    return _safe_catalog_field(", ".join(items), limit)


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def load_plugin_manifests(path: str | Path) -> tuple[dict[str, Any], ...]:
    try:
        with Path(path).open("rb") as stream:
            contents = stream.read(_PLUGIN_MANIFEST_MAX_BYTES + 1)
    except FileNotFoundError:
        return ()
    except OSError as exc:
        raise ValueError("plugin manifest file is unavailable or corrupted") from exc
    if len(contents) > _PLUGIN_MANIFEST_MAX_BYTES:
        raise ValueError("plugin manifest file exceeds the supported size")
    try:
        raw = json.loads(
            contents.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys
        )
    except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("plugin manifest file is unavailable or corrupted") from exc
    if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
        raise ValueError("plugin manifest file must contain a list of objects")
    if len(raw) > _PLUGIN_MANIFEST_MAX_ITEMS:
        raise ValueError("plugin manifest file contains too many entries")
    return tuple(raw)


def _manifest(raw: dict[str, Any]) -> МанифестМодуля:
    data = dict(raw)
    if "настройки" in data:
        from plugin_manager import МенеджерМодулей
        data.setdefault("уровень_риска", УровеньДоверия.ТРЕБУЕТ_ПРОВЕРКИ.value)
        return МенеджерМодулей._manifest_from_json(json.dumps(data, ensure_ascii=True))
    risk = data.get("уровень_риска", УровеньДоверия.ТРЕБУЕТ_ПРОВЕРКИ)
    data["уровень_риска"] = risk if isinstance(risk, УровеньДоверия) else УровеньДоверия(str(risk))
    for field in ("права", "зависимости", "журнал_изменений", "события"):
        value = data.get(field, ())
        data[field] = tuple(value) if isinstance(value, list) else value
    return МанифестМодуля(**data)


def build_plugin_catalog(
    raw_manifests: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> dict[str, Any]:
    """Вернуть ограниченную read-only сводку без хэшей, источников и журнала."""
    registry = РеестрМодулей()
    entries: list[dict[str, str]] = []
    for raw in raw_manifests[:30]:
        name = raw.get("название", "неизвестный") if isinstance(raw, dict) else "неизвестный"
        version = raw.get("версия", "") if isinstance(raw, dict) else ""
        trust = "не удалось проверить"
        permissions = _safe_catalog_list_field(raw.get("права", ())) if isinstance(raw, dict) else trust
        dependencies = _safe_catalog_list_field(raw.get("зависимости", ())) if isinstance(raw, dict) else trust
        try:
            manifest = _manifest(raw)
            trust = _safe_catalog_field(manifest.уровень_риска.value.replace("_", " "), 64)
            permissions = _safe_catalog_list_field(manifest.права)
            dependencies = _safe_catalog_list_field(manifest.зависимости)
            registry.зарегистрировать(manifest)
            name = manifest.название
            version = manifest.версия
            status = "только манифест"
            details = (
                f"доверие: {manifest.уровень_риска.value}; "
                f"права: {', '.join(manifest.права) or 'нет'}; "
                f"зависимости: {', '.join(manifest.зависимости) or 'нет'}"
            )
        except (ОшибкаМодуля, TypeError, ValueError, KeyError) as exc:
            status = "отклонён"
            details = str(exc)
        entries.append(
            {
                "название": _safe_catalog_field(name, 96),
                "версия": _safe_catalog_field(version, 32),
                "статус": status,
                "детали": _safe_catalog_field(details, 300),
                "доверие": trust,
                "права": permissions,
                "зависимости": dependencies,
            }
        )
    return {
        "доступность": "доступна",
        "манифесты": entries,
        "скрыто": max(0, len(raw_manifests) - len(entries)),
    }


def build_plugin_preview(raw_manifests: tuple[dict[str, Any], ...] | list[dict[str, Any]]) -> str:
    lines = ["🧩 <b>Подключаемые модули</b>"]
    footer = "ℹ️ Read-only: код модулей не импортировался и не выполнялся; опасные права не выдавались."
    if not raw_manifests:
        lines.append("Манифесты модулей не зарегистрированы.")
    else:
        registry = РеестрМодулей()
        for raw in raw_manifests[:30]:
            try:
                manifest = _manifest(raw)
                registry.зарегистрировать(manifest)
                status = "разрешён только как манифест"
                detail = f"доверие: {manifest.уровень_риска.value}; права: {', '.join(manifest.права) or 'нет'}"
                name = manifest.название
            except (ОшибкаМодуля, TypeError, ValueError, KeyError) as exc:
                status = "отклонён"
                detail = str(exc)
                name = str(raw.get("название", "неизвестный")) if isinstance(raw, dict) else "неизвестный"
            safe_name = _safe_preview_field(name, 96)
            safe_detail = _safe_preview_field(detail, 240)
            line = f"• <b>{safe_name}</b>: {html.escape(status)} — {safe_detail}"
            if len("\n".join((*lines, line, _PLUGIN_PREVIEW_MARKER, footer))) > _PLUGIN_PREVIEW_MAX_CHARS:
                while len(lines) > 1 and len("\n".join((*lines, _PLUGIN_PREVIEW_MARKER, footer))) > _PLUGIN_PREVIEW_MAX_CHARS:
                    lines.pop()
                lines.append(_PLUGIN_PREVIEW_MARKER)
                break
            lines.append(line)
        if len(raw_manifests) > 30 and _PLUGIN_PREVIEW_MARKER not in lines:
            lines.append(_PLUGIN_PREVIEW_MARKER)
    lines.append(footer)
    return "\n".join(lines)


def build_installed_plugin_preview(state: object) -> str:
    """Render safe installed-package state for the authenticated admin command."""
    lines = ["📦 <b>Установленные пакеты</b>"]
    if not isinstance(state, dict):
        return "📦 <b>Установленные пакеты</b>\n⚠️ Состояние недоступно."
    availability = state.get("доступность")
    modules = state.get("модули")
    if availability == "не настроена":
        lines.append("Локальная база менеджера ещё не создана.")
    elif availability != "доступна" or not isinstance(modules, (list, tuple)):
        lines.append("⚠️ База модулей недоступна или проверка целостности не пройдена.")
    elif not modules:
        lines.append("Установленных пакетов нет.")
    else:
        for module in modules[:30]:
            if not isinstance(module, dict):
                continue
            name = _safe_preview_field(module.get("название", "неизвестный"), 80)
            version = _safe_preview_field(module.get("версия", "?"), 32)
            enabled = module.get("включён") is True
            status = "включён" if enabled else "отключён"
            integrity = "целостность проверена" if module.get("целостность") == "проверена" else "целостность неизвестна"
            line = f"• <b>{name}</b> {version}: {status}; {integrity}; код не запускается."
            lines.append(line)
        hidden = state.get("скрыто", 0)
        if type(hidden) is int and hidden > 0:
            lines.append(f"Ещё скрыто записей: {min(hidden, 1000)}.")
    lines.append("ℹ️ Только просмотр; изменение состояния и запуск кода недоступны.")
    text = "\n".join(lines)
    if len(text) <= _INSTALLED_PLUGIN_STATUS_MAX_CHARS:
        return text
    while len(lines) > 2 and len("\n".join(lines)) > _INSTALLED_PLUGIN_STATUS_MAX_CHARS - 60:
        lines.pop(-2)
    lines.insert(-1, "… список сокращён по ограничению размера.")
    return "\n".join(lines)


def build_installed_plugin_catalog(state: object) -> dict[str, Any]:
    """Return a bounded plain-data snapshot for the authenticated Web Dashboard."""
    if not isinstance(state, dict):
        return {"доступность": "неизвестна", "модули": [], "скрыто": 0}
    availability = state.get("доступность")
    raw_modules = state.get("модули")
    if availability not in ("доступна", "не настроена") or not isinstance(raw_modules, (list, tuple)):
        return {"доступность": "неизвестна", "модули": [], "скрыто": 0}
    modules = []
    for module in raw_modules[:30]:
        if not isinstance(module, dict):
            continue
        modules.append({
            "название": _safe_catalog_field(module.get("название", "неизвестный"), 80),
            "версия": _safe_catalog_field(module.get("версия", "?"), 32),
            "включён": module.get("включён") is True,
            "код_исполняется": False,
            "целостность": "проверена" if module.get("целостность") == "проверена" else "неизвестна",
        })
    return {
        "доступность": availability,
        "модули": modules,
        "скрыто": min(1000, max(0, state.get("скрыто", 0)))
        if type(state.get("скрыто", 0)) is int else 0,
    }
