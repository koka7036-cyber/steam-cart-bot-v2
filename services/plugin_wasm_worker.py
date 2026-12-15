"""Изолированный обработчик WebAssembly без импортов и WASI."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import sys

MAX_MODULE = 1024 * 1024
MAX_EVENT = 8192
MAX_RESULT = 16384
MEMORY_LIMIT = 16 * 1024 * 1024
FUEL = 1_000_000


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторяющийся ключ")
        result[key] = value
    return result


def _invalid_constant(_):
    raise ValueError("Некорректное число")


def execute(module_bytes: bytes, event: bytes) -> dict:
    import wasmtime as wasm

    if not module_bytes.startswith(b"\x00asm") or len(module_bytes) > MAX_MODULE or len(event) > MAX_EVENT:
        raise ValueError("Некорректный модуль или событие")
    config = wasm.Config()
    config.consume_fuel = True
    config.wasm_threads = False
    config.wasm_memory64 = False
    config.wasm_multi_memory = False
    config.shared_memory = False
    engine = wasm.Engine(config)
    module = wasm.Module(engine, module_bytes)
    if module.imports:
        raise ValueError("Импорты запрещены")
    store = wasm.Store(engine)
    store.set_limits(memory_size=MEMORY_LIMIT, table_elements=1024, instances=1, tables=1, memories=1)
    store.set_fuel(FUEL)
    instance = wasm.Instance(store, module, [])
    exports = instance.exports(store)
    memory, alloc, handle = exports.get("memory"), exports.get("alloc"), exports.get("handle")
    if not isinstance(memory, wasm.Memory) or not isinstance(alloc, wasm.Func) or not isinstance(handle, wasm.Func):
        raise ValueError("Отсутствуют экспорты ABI")
    if ([str(t) for t in alloc.type(store).params] != ["i32"]
            or [str(t) for t in alloc.type(store).results] != ["i32"]
            or [str(t) for t in handle.type(store).params] != ["i32", "i32"]
            or [str(t) for t in handle.type(store).results] != ["i64"]):
        raise ValueError("Некорректная сигнатура ABI")
    pointer = alloc(store, len(event))
    if pointer < 0 or pointer + len(event) > memory.data_len(store):
        raise ValueError("Некорректный указатель входа")
    memory.write(store, event, pointer)
    packed = handle(store, pointer, len(event)) & ((1 << 64) - 1)
    start, size = packed >> 32, packed & 0xFFFFFFFF
    if not 1 <= size <= MAX_RESULT or start + size > memory.data_len(store):
        raise ValueError("Некорректный результат ABI")
    result = json.loads(bytes(memory.read(store, start, start + size)), object_pairs_hook=_unique,
                        parse_constant=_invalid_constant)
    if not isinstance(result, dict):
        raise ValueError("Результат должен быть объектом JSON")
    return result


def worker_main(directory: str) -> int:
    folder = Path(directory)
    try:
        with (folder / "request.json").open("rb") as stream:
            data = stream.read(2 * MAX_MODULE + 1)
        if len(data) > 2 * MAX_MODULE:
            raise ValueError()
        request = json.loads(data, object_pairs_hook=_unique)
        module = base64.b64decode(request["module"], validate=True)
        event = base64.b64decode(request["event"], validate=True)
        response = {"ok": True, "result": execute(module, event)}
    except Exception:
        response = {"ok": False, "error": "Модуль отклонён или превысил ограничения выполнения."}
    try:
        with (folder / "response.json").open("x", encoding="utf-8") as stream:
            json.dump(response, stream, ensure_ascii=False, allow_nan=False)
        return 0
    except (OSError, ValueError):
        return 1


if __name__ == "__main__":
    raise SystemExit(worker_main(sys.argv[1]) if len(sys.argv) == 2 else 1)
