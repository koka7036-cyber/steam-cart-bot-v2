"""Локальные планы обновления ASF без сетевых и файловых операций."""
import pytest

from services.asf_plugin_update_plan import plugin_update_candidates, preview_plugin_update


def check(plan, name):
    return next(row for row in plan["проверки"] if row["проверка"] == name)


def test_catalog_is_copied_and_case_insensitive():
    candidates = plugin_update_candidates("ASFEnhance")
    assert len(candidates) == 1
    assert candidates[0]["версия"] == "3.0.0.6"
    assert candidates[0]["источник"].startswith("https://github.com/")
    candidates[0]["версия"] = "9.0"
    assert plugin_update_candidates("asfenhance")[0]["версия"] == "3.0.0.6"
    assert plugin_update_candidates("UnknownPlugin") == []


def test_known_candidate_reports_only_exact_load_evidence():
    plan = preview_plugin_update("ASFEnhance", "3.0.0.5", "3.0.0.6", "7.0.1.0")
    assert plan["состояние"] == "предпросмотр с ограничениями"
    assert plan["разрешено_исполнение"] is False
    assert check(plan, "Совместимость")["состояние"] == "подтверждено"
    assert "Команды" in check(plan, "Совместимость")["описание"]
    assert check(plan, "Зависимости")["состояние"] == "нет данных"
    assert check(plan, "Лицензия")["состояние"] == "подтверждено"
    assert "blob/3.0.0.6/LICENSE" in check(plan, "Лицензия")["описание"]
    assert check(plan, "Резервная копия")["состояние"] == "нет данных"
    assert len(plan["план_отката"]) >= 3

    unknown_asf = preview_plugin_update("ASFEnhance", "3.0.0.5", "3.0.0.6", None)
    assert check(unknown_asf, "Совместимость")["состояние"] == "нет данных"
    other_asf = preview_plugin_update("ASFEnhance", "3.0.0.5", "3.0.0.6", "7.0.0.12")
    assert check(other_asf, "Совместимость")["состояние"] == "нет данных"


def test_failed_load_and_unverified_publisher_digest_are_blocked():
    plan = preview_plugin_update("ASFFreeGames", "1.8.0.0", "1.9.0.0", "7.0.0.12",
                                 installed_sha256="a" * 64)
    assert check(plan, "Совместимость")["состояние"] == "блокирует"
    assert check(plan, "Хеш архива")["состояние"] == "нет данных"
    assert check(plan, "Резервная копия")["состояние"] == "нет данных"
    assert plan["разрешено_исполнение"] is False


def test_unknown_version_and_non_upgrade_never_enable_execution():
    unknown = preview_plugin_update("FreePackages", "1.0.0.0", "9.0.0.0", None)
    assert unknown["состояние"] == "кандидат не найден"
    assert check(unknown, "Источник")["состояние"] == "блокирует"
    same = preview_plugin_update("FreePackages", "1.7.2.4", "1.7.2.4", "7.0.0.12")
    older = preview_plugin_update("FreePackages", "2.0.0.0", "1.7.2.4", "7.0.0.12")
    assert same["состояние"] == older["состояние"] == "обновление не требуется"
    assert check(same, "Версия")["состояние"] == "блокирует"
    assert not any(p["разрешено_исполнение"] for p in (unknown, same, older))


@pytest.mark.parametrize("name,installed,candidate,asf,sha", [
    ("../plugin", "1.0", "1.1", "7.0", None),
    ("Plugin", "1.0", "https://example.com", "7.0", None),
    ("Plugin", "1.0", "1.1", "not-a-version", None),
    ("Plugin", "1.0", "1.1", "7.0", "not-a-hash"),
    ("Plugin", "1.0", "1.1", "7.0", "a" * 65),
])
def test_invalid_metadata_is_rejected(name, installed, candidate, asf, sha):
    with pytest.raises(ValueError):
        preview_plugin_update(name, installed, candidate, asf, installed_sha256=sha)


def test_release_lookup_is_allowlisted_bounded_and_does_not_download():
    import json
    from services.asf_plugin_update_plan import fetch_plugin_release

    calls = []

    class Response:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def iter_content(self, chunk_size):
            assert chunk_size == 8192
            yield json.dumps({"draft": False, "prerelease": False, "tag_name": "3.0.0.6",
                              "assets": [{"name": "ASFEnhance.zip", "digest": "sha256:" + "a" * 64},
                                         {"name": "untrusted.exe", "digest": "sha256:" + "b" * 64}]}).encode()

    class Session:
        trust_env = True

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def get(self, url, **kwargs):
            calls.append((url, kwargs, self.trust_env))
            return Response()

    result = fetch_plugin_release("ASFEnhance", session_factory=Session)
    assert result["состояние"] == "найден"
    assert result["архивы"] == [{"имя": "ASFEnhance.zip", "sha256_издателя": "a" * 64}]
    assert calls[0][0] == "https://api.github.com/repos/chr233/ASFEnhance/releases/latest"
    assert calls[0][1]["allow_redirects"] is False and calls[0][2] is False
    with pytest.raises(ValueError):
        fetch_plugin_release("UnknownPlugin", session_factory=Session)
    assert len(calls) == 1

    Response.status_code = 302
    assert fetch_plugin_release("ASFEnhance", session_factory=Session)["состояние"] == "недоступно"


def test_release_lookup_rejects_bad_metadata_and_demo_is_synthetic():
    from services.asf_plugin_update_plan import demo_plugin_release, fetch_plugin_release

    class Response:
        status_code = 200
        body = b"x" * 262145

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def iter_content(self, **_):
            yield self.body

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def get(self, *_args, **_kwargs):
            return Response()

    assert fetch_plugin_release("FreePackages", session_factory=Session)["состояние"] == "недоступно"
    Response.body = b'{"draft":false,"prerelease":true,"tag_name":"1.0","assets":[]}'
    assert fetch_plugin_release("FreePackages", session_factory=Session)["состояние"] == "недоступно"
    assert demo_plugin_release("FreePackages")["режим"] == "demo"
