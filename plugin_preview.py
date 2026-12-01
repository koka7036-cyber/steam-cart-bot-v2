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
    risk = data.get("уровень_риска", УровеньДоверия.ТРЕБУЕТ_ПРОВЕРКИ)
    data["уровень_риска"] = risk if isinstance(risk, УровеньДоверия) else УровеньДоверия(str(risk))
    for field in ("права", "зависимости", "журнал_изменений"):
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
        try:
            manifest = _manifest(raw)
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
