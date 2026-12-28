"""Проверка закреплённых снимков поставщиков в зашифрованных архивах."""
from contextlib import closing
from hashlib import sha256
import json
import sqlite3

from services.gengine_catalog_preview import MAX_SNAPSHOT_BYTES, _unique, _invalid_constant, decode_gengine_snapshot
from services.gengine_snapshot_library import GEngineSnapshotLibrary, validate_snapshot_name
from services.gengine_sources import GEngineSources, snapshot_revision
from services.littlefox_snapshots import LittleFoxSnapshotLibrary, LittleFoxSources, decode_littlefox_snapshot


_PROVIDERS = {
    "gengine-snapshots": ("gengine-sources.sqlite3", GEngineSnapshotLibrary, GEngineSources, decode_gengine_snapshot),
    "littlefox-snapshots": ("littlefox-sources.sqlite3", LittleFoxSnapshotLibrary, LittleFoxSources, decode_littlefox_snapshot),
}


def snapshot_member(relative):
    """Распознать только канонические имена файлов внутри двух папок."""
    if not isinstance(relative, str):
        return None
    parts = relative.split("/")
    if len(parts) != 3 or parts[0] != "var" or parts[1] not in _PROVIDERS:
        return None
    try:
        validate_snapshot_name(parts[2])
    except ValueError:
        return None
    return parts[1], parts[2]


def validate_snapshot_bytes(data):
    if not isinstance(data, bytes) or len(data) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Недопустимый размер снимка поставщика")
    raw = data.decode("utf-8")
    value = json.loads(raw, object_pairs_hook=_unique, parse_constant=_invalid_constant)
    if not isinstance(value, (dict, list)):
        raise ValueError("Некорректный снимок поставщика")
    return raw


def snapshot_paths(project):
    """Включить только подключённые снимки и проверить закреплённые версии."""
    paths = {}
    seen = set()
    for folder, (_, library_type, source_type, _) in _PROVIDERS.items():
        library = library_type(project)
        sources = source_type(library, project)
        for row in sources.status()["entries"]:
            name = row["name"]
            sources._offers(name, row["currency"], row["snapshot_revision"])
            member = f"var/{folder}/{name}"
            if member.casefold() in seen:
                raise ValueError("Имена снимков различаются только регистром")
            seen.add(member.casefold())
            paths[member.removeprefix("var/")] = library._folder() / name
    return paths


def read_snapshot(project, relative):
    member = snapshot_member("var/" + relative)
    if member is None:
        raise ValueError("Недопустимый путь снимка")
    folder, name = member
    library = _PROVIDERS[folder][1](project)
    return library.read(name).encode("utf-8")


def validate_snapshot_links(files):
    """Проверить содержимое снимков по настройкам из того же архива.

    Старые архивы без снимков остаются пригодными для восстановления.
    """
    if not any(snapshot_member(path) for path in files):
        return
    for folder, (database, _, _, decode) in _PROVIDERS.items():
        snapshots = {name: data for path, data in files.items()
                     if (member := snapshot_member(path)) and member[0] == folder
                     for name in (member[1],)}
        data = files.get("var/" + database)
        if data is None:
            if snapshots:
                raise ValueError("Для снимков отсутствуют настройки поставщика")
            continue
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(data)
            db.execute("PRAGMA trusted_schema = OFF")
            db.execute("PRAGMA query_only = ON")
            rows = GEngineSources(None)._read(db)
        if set(snapshots) != {row["name"] for row in rows}:
            raise ValueError("Состав снимков не совпадает с настройками поставщика")
        for row in rows:
            raw = validate_snapshot_bytes(snapshots[row["name"]])
            if sha256(raw.encode("utf-8")).hexdigest() != row["snapshot_revision"]:
                raise ValueError("Контрольная сумма снимка поставщика не совпадает")
            decode(raw, row["currency"])
