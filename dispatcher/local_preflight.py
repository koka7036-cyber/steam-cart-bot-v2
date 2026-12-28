"""Локальная проверка очереди с арендой. Код задач не исполняется."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import uuid

from dispatcher.dispatcher import declared_paths, validate_issue
from dispatcher.github_readonly import GitHubReadError, fetch_open_issues
from dispatcher.idempotency import SQLiteLeaseStore, artifact_idempotency_key, task_key


def claim_preflight(issues: list[dict], repository: str, store: SQLiteLeaseStore, owner: str) -> dict:
    """Проверить одну доступную задачу и освободить аренду для будущей работы."""
    eligible = []
    for issue in issues:
        decision = validate_issue(issue)
        if decision.eligible:
            eligible.append((decision, issue))
    eligible.sort(key=lambda pair: (-pair[0].priority, pair[0].issue_number))
    for decision, issue in eligible:
        key = task_key(repository, decision.issue_number)
        claim = store.claim(key=key, owner=owner, lease_seconds=120)
        if not claim.acquired:
            continue
        run_id = uuid.uuid4().hex
        try:
            manifest = {
                "status": "preflight_complete", "issue": decision.issue_number,
                "files": list(declared_paths(issue["body"])),
                "fingerprint": artifact_idempotency_key(repository, decision.issue_number, issue["body"]),
                "run_id": run_id, "codex_invoked": False, "repository_mutated": False,
            }
            if not store.record_run(run_id=run_id, key=key, owner=owner, status="completed",
                                    summary="Пробная проверка без выполнения задачи. " + manifest["fingerprint"]):
                raise RuntimeError("Не удалось записать пробный запуск.")
            return manifest
        finally:
            # Статус completed зарезервирован для выполненной задачи. После
            # пробной проверки задача должна оставаться доступной работнику.
            if not store.finish(key=key, owner=owner, fencing_token=claim.fencing_token,
                                success=False, error="Пробная проверка завершена; задача не выполнялась."):
                raise RuntimeError("Аренда пробной проверки утрачена.")
    return {"status": "no_available_task", "codex_invoked": False, "repository_mutated": False}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Пробная проверка локальной очереди без выполнения задач.")
    parser.add_argument("--repository", required=True, help="Репозиторий в формате владелец/имя")
    parser.add_argument("--state-dir", type=Path, default=Path(__file__).resolve().parents[1] / "var" / "dispatcher-state",
                        help="Приватная папка состояния в var проекта")
    args = parser.parse_args(argv)
    try:
        issues = fetch_open_issues(args.repository)
        root = Path(__file__).resolve().parents[1] / "var"
        directory = args.state_dir.absolute()
        if directory.resolve() != directory or root not in directory.parents:
            raise ValueError("Папка состояния должна находиться внутри var проекта.")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        for name in ("dispatcher.sqlite3", "dispatcher.sqlite3-wal", "dispatcher.sqlite3-shm"):
            if (directory / name).is_symlink():
                raise ValueError("Ссылки в журнале диспетчера запрещены.")
        try:
            with (directory / "README.md").open("x", encoding="utf-8") as notes:
                notes.write("# Состояние диспетчера\n\nЗдесь хранится SQLite-журнал пробных проверок. "
                            "Токены и тексты задач не сохраняются.\n")
        except FileExistsError:
            pass
        store = SQLiteLeaseStore(directory / "dispatcher.sqlite3")
        result = claim_preflight(issues, args.repository, store, uuid.uuid4().hex)
    except (GitHubReadError, OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        print(json.dumps({"status": "error", "reason": type(exc).__name__}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
