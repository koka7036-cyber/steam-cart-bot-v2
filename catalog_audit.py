"""Small local audit log for catalog metadata changes."""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any


AUDIT_RETENTION_LIMIT = 5000


def append_catalog_event(path: str | Path, event: str, product_id: str, actor_id: object = None, details: dict[str, Any] | None = None) -> None:
    """Append one secret-free event, keeping a bounded local history."""
    record = {
        "timestamp": round(time.time(), 3),
        "event": str(event),
        "product_id": str(product_id),
        "actor_id": str(actor_id) if actor_id is not None else None,
        "details": details if isinstance(details, dict) else {},
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        existing_lines = target.read_text(encoding="utf-8").splitlines() if target.exists() else []
        if any(not line.strip() for line in existing_lines):
            raise ValueError("catalog audit contains an empty line")
        for line in existing_lines:
            parsed = json.loads(line)
            if not isinstance(parsed, dict) or not parsed.get("event") or not parsed.get("product_id"):
                raise ValueError("catalog audit contains an invalid event")
        retained = existing_lines[-(AUDIT_RETENTION_LIMIT - 1):]
        serialized = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        if len(serialized) > 2000:
            raise ValueError("catalog audit details are too large")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            if retained:
                stream.write("\n".join(retained) + "\n")
            stream.write(serialized + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def load_catalog_events(path: str | Path, limit: int = 20) -> tuple[dict[str, Any], ...]:
    """Read recent events; malformed history fails closed instead of being guessed."""
    if limit <= 0:
        return ()
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return ()
    except OSError as exc:
        raise ValueError("catalog audit is unavailable") from exc
    events: list[dict[str, Any]] = []
    for line in lines:
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError("catalog audit is corrupted") from exc
        if not isinstance(item, dict) or not item.get("event") or not item.get("product_id"):
            raise ValueError("catalog audit contains an invalid event")
        events.append(item)
    return tuple(events[-limit:])
