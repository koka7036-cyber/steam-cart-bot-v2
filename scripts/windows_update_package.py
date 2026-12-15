"""Создание и проверка автономных пакетов Windows-панели."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import sys
import tempfile
import zipfile

if __package__:
    from scripts import update_signatures
else:
    import update_signatures

MAX_FILES = 50_000
MAX_BYTES = 2 * 1024**3
MAX_MANIFEST = 16 * 1024**2
VERSION = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?\Z", re.I)


def safe_path(name: str) -> str:
    if not isinstance(name, str) or not name or len(name) > 1024:
        raise ValueError("Некорректный путь в пакете")
    parts = name.split("/")
    if any(not p or p in {".", ".."} or p[-1] in " ." or len(p) > 255
           or RESERVED.fullmatch(p) or any(ord(c) < 32 or c in '\\:<>"|?*' for c in p)
           for p in parts):
        raise ValueError("Небезопасный путь в пакете")
    return str(PurePosixPath(*parts))


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _link(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def pack(source: Path, output: Path, version: str, edition: str, *, signing_key=None) -> str:
    if not VERSION.fullmatch(version) or edition not in {"standard", "playerok"}:
        raise ValueError("Некорректная версия или редакция")
    if not source.is_dir() or _link(source) or not (source / "SteamCartManager.exe").is_file():
        raise ValueError("Не найдена сборка SteamCartManager")
    if output.exists() or output.resolve().is_relative_to(source.resolve()):
        raise ValueError("Выходной файл уже существует или находится внутри сборки")
    files = {}
    names = set()
    total = 0
    for root, dirs, names_in_dir in os.walk(source, followlinks=False):
        for name in dirs + names_in_dir:
            path = Path(root) / name
            if _link(path):
                raise ValueError("Ссылки в сборке запрещены")
        for name in sorted(names_in_dir):
            path = Path(root) / name
            relative = safe_path(path.relative_to(source).as_posix())
            if relative.casefold() in names or not path.is_file():
                raise ValueError("Повторяющийся или некорректный файл")
            names.add(relative.casefold())
            size = path.stat().st_size
            total += size
            if len(names) > MAX_FILES or total > MAX_BYTES:
                raise ValueError("Сборка превышает допустимый размер")
            files[relative] = {"size": size, "sha256": digest(path)}
    manifest = json.dumps({"format": 1, "version": version, "edition": edition, "files": files},
                          ensure_ascii=True, sort_keys=True).encode("utf-8")
    if len(manifest) > MAX_MANIFEST:
        raise ValueError("Слишком большой манифест")
    # Не оставляем частичный пакет под окончательным именем.
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=output.parent, suffix=".tmp")
    os.close(fd)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", manifest)
            if signing_key is not None:
                archive.writestr("manifest.sig", update_signatures.sign_manifest(manifest, signing_key))
            for name in sorted(files):
                archive.write(source / name, "app/" + name)
        os.link(temporary, output)  # Не перезаписываем существующий файл при гонке.
    finally:
        os.unlink(temporary)
    return digest(output)


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторяющийся ключ манифеста")
        result[key] = value
    return result


def stage(package: Path, expected_sha256: str, destination: Path, edition: str, *, require_signature=False) -> str:
    """Проверяет пакет и публикует новый каталог только после полной проверки."""
    with package.open("rb") as stream:
        if not SHA256.fullmatch(expected_sha256) or hashlib.file_digest(stream, "sha256").hexdigest() != expected_sha256:
            raise ValueError("SHA-256 пакета не совпадает с доверенным значением")
        stream.seek(0)
        return _stage_verified(stream, destination, edition, require_signature=require_signature)


def _stage_verified(stream, destination: Path, edition: str, *, require_signature=False) -> str:
    if destination.exists() or destination.is_symlink():
        raise ValueError("Каталог назначения уже существует")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(stream) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_FILES + 2:
            raise ValueError("Слишком много файлов в пакете")
        by_name = {}
        folded = set()
        total = 0
        for entry in entries:
            name = safe_path(entry.filename)
            mode = entry.external_attr >> 16
            if (entry.orig_filename != entry.filename or name.casefold() in folded or entry.is_dir() or stat.S_ISLNK(mode)
                    or entry.flag_bits & 1):
                raise ValueError("Повторяющаяся или небезопасная запись пакета")
            folded.add(name.casefold())
            by_name[name] = entry
            total += entry.file_size
        if total > MAX_BYTES or "manifest.json" not in by_name:
            raise ValueError("Пакет слишком большой или не содержит манифест")
        if by_name["manifest.json"].file_size > MAX_MANIFEST:
            raise ValueError("Слишком большой манифест")
        manifest_bytes = archive.read("manifest.json")
        if "manifest.sig" in by_name:
            if by_name["manifest.sig"].file_size != 96:
                raise ValueError("Некорректная подпись обновления")
            update_signatures.verify_manifest(manifest_bytes, archive.read("manifest.sig"))
        elif require_signature:
            raise ValueError("Пакет обновления не подписан издателем")
        manifest = json.loads(manifest_bytes, object_pairs_hook=_unique_pairs)
        if (not isinstance(manifest, dict) or set(manifest) != {"format", "version", "edition", "files"}
                or type(manifest["format"]) is not int or manifest["format"] != 1 or not isinstance(manifest["version"], str)
                or not VERSION.fullmatch(manifest["version"]) or manifest["edition"] != edition
                or edition not in {"standard", "playerok"} or not isinstance(manifest["files"], dict)):
            raise ValueError("Манифест пакета не поддерживается")
        files = manifest["files"]
        expected = {"manifest.json", *("app/" + n for n in files)}
        if "manifest.sig" in by_name:
            expected.add("manifest.sig")
        if "SteamCartManager.exe" not in files or set(by_name) != expected:
            raise ValueError("Состав пакета не совпадает с манифестом")
        for name, metadata in files.items():
            safe_path(name)
            if (not isinstance(metadata, dict) or set(metadata) != {"size", "sha256"}
                    or type(metadata["size"]) is not int or metadata["size"] < 0
                    or not isinstance(metadata["sha256"], str) or not SHA256.fullmatch(metadata["sha256"])
                    or by_name["app/" + name].file_size != metadata["size"]):
                raise ValueError("Некорректное описание файла")
        temporary = Path(tempfile.mkdtemp(prefix=".prepare-", dir=destination.parent))
        try:
            for name, metadata in files.items():
                target = temporary / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(by_name["app/" + name]) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                if digest(target) != metadata["sha256"]:
                    raise ValueError("Контрольная сумма файла не совпадает")
            temporary.rename(destination)
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)
    return manifest["version"]


def main() -> None:
    # Windows может использовать системную кодировку для перенаправленного вывода.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("pack")
    create.add_argument("--source", type=Path, required=True)
    create.add_argument("--output", type=Path, required=True)
    create.add_argument("--version", required=True)
    create.add_argument("--edition", choices=("standard", "playerok"), required=True)
    create.add_argument("--signing-key-env", help="имя переменной с закрытым ключом Ed25519 в Base64")
    prepare = commands.add_parser("stage")
    prepare.add_argument("--package", type=Path, required=True)
    prepare.add_argument("--sha256", required=True)
    prepare.add_argument("--destination", type=Path, required=True)
    prepare.add_argument("--edition", choices=("standard", "playerok"), required=True)
    prepare.add_argument("--require-signature", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "pack":
            key = None
            if args.signing_key_env:
                from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
                try:
                    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(os.environ[args.signing_key_env], validate=True))
                except (KeyError, ValueError) as error:
                    raise ValueError("Ключ подписи отсутствует или некорректен") from error
                if update_signatures.public_bytes(key) not in update_signatures.TRUSTED_UPDATE_KEYS:
                    raise ValueError("Ключ подписи отсутствует в доверенном списке")
            print("SHA-256:", pack(args.source, args.output, args.version, args.edition, signing_key=key))
        else:
            print("Подготовлена версия:", stage(args.package, args.sha256, args.destination, args.edition,
                                               require_signature=args.require_signature))
    except (ValueError, OSError, zipfile.BadZipFile, UnicodeError) as error:
        parser.exit(1, f"Ошибка пакета: {error}\n")


if __name__ == "__main__":
    main()
