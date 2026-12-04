"""Small local audit log for catalog metadata changes."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


AUDIT_RETENTION_LIMIT = 5000
_AUDIT_MAX_BYTES = 40 * 1024 * 1024
_AUDIT_LOCK = threading.Lock()


def _read_audit_lines(path: Path) -> list[str]:
    try:
        with path.open("rb") as stream:
            contents = stream.read(_AUDIT_MAX_BYTES + 1)
    except FileNotFoundError:
        return []
    if len(contents) > _AUDIT_MAX_BYTES:
        raise ValueError("catalog audit exceeds the supported size")
    try:
        text = contents.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("catalog audit is unavailable or corrupted") from exc
    if not text:
        return []
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def _parse_audit_line(line: str) -> object:
    def reject_duplicate_json_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate catalog audit JSON key")
            result[key] = value
        return result

    try:
        return json.loads(line, object_pairs_hook=reject_duplicate_json_keys)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError("catalog audit is corrupted") from exc


def append_catalog_event(path: str | Path, event: str, product_id: str, actor_id: object = None, details: dict[str, Any] | None = None) -> None:
    """Serialize in-process audit read-modify-replace operations."""
    with _AUDIT_LOCK:
        _append_catalog_event_unlocked(path, event, product_id, actor_id, details)


def _append_catalog_event_unlocked(path: str | Path, event: str, product_id: str, actor_id: object = None, details: dict[str, Any] | None = None) -> None:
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
    existing_lines = _read_audit_lines(target)
    if any(not line.strip() for line in existing_lines):
        raise ValueError("catalog audit contains an empty line")
    for line in existing_lines:
        parsed = _parse_audit_line(line)
        if not isinstance(parsed, dict) or not parsed.get("event") or not parsed.get("product_id"):
            raise ValueError("catalog audit contains an invalid event")
    retained = existing_lines[-(AUDIT_RETENTION_LIMIT - 1):]
    serialized = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
    if len(serialized) > 2000:
        raise ValueError("catalog audit details are too large")
    output = "\n".join((*retained, serialized)) + "\n"
    if len(output.encode("utf-8")) > _AUDIT_MAX_BYTES:
        raise ValueError("catalog audit exceeds the supported size")
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(output.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(5):
            try:
                os.replace(temporary, target)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.01 * (2 ** attempt))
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
        lines = _read_audit_lines(Path(path))
    except FileNotFoundError:
        return ()
    except OSError as exc:
        raise ValueError("catalog audit is unavailable") from exc
    events: list[dict[str, Any]] = []
    for line in lines:
        item = _parse_audit_line(line)
        if not isinstance(item, dict) or not item.get("event") or not item.get("product_id"):
            raise ValueError("catalog audit contains an invalid event")
        events.append(item)
    return tuple(events[-limit:])
