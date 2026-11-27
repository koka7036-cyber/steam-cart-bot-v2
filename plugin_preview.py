"""Read-only inspection of plugin manifests; never imports plugin code."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from plugin_registry import МанифестМодуля, ОшибкаМодуля, РеестрМодулей, УровеньДоверия


def load_plugin_manifests(path: str | Path) -> tuple[dict[str, Any], ...]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("plugin manifest file is unavailable or corrupted") from exc
    if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
        raise ValueError("plugin manifest file must contain a list of objects")
    return tuple(raw)


def _manifest(raw: dict[str, Any]) -> МанифестМодуля:
    data = dict(raw)
    risk = data.get("уровень_риска", УровеньДоверия.ТРЕБУЕТ_ПРОВЕРКИ)
    data["уровень_риска"] = risk if isinstance(risk, УровеньДоверия) else УровеньДоверия(str(risk))
    for field in ("права", "зависимости", "журнал_изменений"):
        value = data.get(field, ())
        data[field] = tuple(value) if isinstance(value, list) else value
    return МанифестМодуля(**data)


def build_plugin_preview(raw_manifests: tuple[dict[str, Any], ...] | list[dict[str, Any]]) -> str:
    lines = ["🧩 <b>Подключаемые модули</b>"]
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
            lines.append(f"• <b>{html.escape(name)}</b>: {html.escape(status)} — {html.escape(detail)}")
    lines.append("ℹ️ Read-only: код модулей не импортировался и не выполнялся; опасные права не выдавались.")
    return "\n".join(lines)