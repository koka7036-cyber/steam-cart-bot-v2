"""Проверка путей локальных хранилищ подготовки лотов."""
from pathlib import Path
import stat

_FILES = {"pricing-schedule.sqlite3", "pricing-worker-health.sqlite3", "pricing-proposal-history.sqlite3", "pricing-rules.sqlite3", "listing-observations.sqlite3", "listing-draft-journal.sqlite3", "listing-rules.sqlite3", "supplier-catalog-staging.sqlite3", "supplier-listing-drafts.sqlite3", "buyer-faq-staging.sqlite3", "digital-review-staging.sqlite3", "supplier-mappings.sqlite3", "gengine-sources.sqlite3", "littlefox-sources.sqlite3", "funpay-reviewed-bindings.sqlite3", "playerok-reviewed-quantities.sqlite3", "playerok-listing-quantities.sqlite3"}
_FILES.update({"seller-studio.sqlite3", "seller-accounts.sqlite3", "seller-observations.sqlite3"})
_FILES.update({"seller-builtin-plugins.sqlite3", "seller-supplier-catalog.sqlite3", "seller-financial-ledger.sqlite3"})


def _plain(path: Path, directory: bool = False) -> None:
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))):
        raise ValueError("Недопустимый путь хранилища лотов")


def listing_storage_path(project: Path, filename: str, *, create: bool) -> Path:
    if filename not in _FILES:
        raise ValueError("Неизвестное хранилище лотов")
    root = project.resolve(strict=True)
    workspace = root / ".steam-cart-workspace"
    workspace_ok = False
    if workspace.exists():
        _plain(workspace)
        workspace_ok = workspace.read_text(encoding="utf-8") in {
            "steam-cart-workspace-v1", "steam-cart-workspace-sandbox-v1",
        }
    if not workspace_ok and not any((root / marker).is_file() for marker in ("listing_snapshots.py", "bot.py")):
        raise ValueError("Каталог проекта не подтверждён")
    folder = root / "var"
    if create:
        folder.mkdir(exist_ok=True)
    _plain(folder, directory=True)
    path = folder / filename
    if path.exists() or path.is_symlink():
        _plain(path)
    return path
