from dispatcher.idempotency import SQLiteLeaseStore, task_key
from dispatcher.local_preflight import claim_preflight


def issue(number=1, **overrides):
    return {"number": number, "title": "Добавить проверку документации", "state": "open",
            "labels": ["codex-ready"], "body": "Добавить проверку описания интерфейса и сохранить текущие команды.\n"
            "Файлы для изменения:\n- docs/README.md", **overrides}


def test_preflight_releases_lease_without_completing_task(tmp_path):
    store = SQLiteLeaseStore(tmp_path / "state.sqlite3")
    result = claim_preflight([issue()], "owner/repo", store, "worker-1")
    assert result["status"] == "preflight_complete"
    assert result["files"] == ["docs/README.md"]
    assert not result["codex_invoked"] and not result["repository_mutated"]
    key = task_key("owner/repo", 1)
    assert store.get(key)["status"] == "failed"
    assert store.claim(key=key, owner="worker-2").acquired
    assert "Добавить" not in str(result)


def test_preflight_skips_completed_and_active_leases(tmp_path):
    store = SQLiteLeaseStore(tmp_path / "state.sqlite3")
    key = task_key("owner/repo", 1)
    claim = store.claim(key=key, owner="worker")
    assert store.finish(key=key, owner="worker", fencing_token=claim.fencing_token, success=True)
    store.claim(key=task_key("owner/repo", 2), owner="other")
    result = claim_preflight([issue(1), issue(2), issue(3)], "owner/repo", store, "worker")
    assert result["issue"] == 3


def test_unsafe_paths_and_unapproved_issues_never_claimed(tmp_path):
    store = SQLiteLeaseStore(tmp_path / "state.sqlite3")
    issues = [issue(1, body="Добавить тест для проверки безопасности.\nФайлы для изменения:\n- ../secret"),
              issue(2, labels=[]), issue(3, body="Добавить тест для проверки безопасности.\n"
                                         "Файлы для изменения:\n- scripts/update.ps1")]
    assert claim_preflight(issues, "owner/repo", store, "worker")["status"] == "no_available_task"
    assert all(store.get(task_key("owner/repo", n)) is None for n in (1, 2, 3))
