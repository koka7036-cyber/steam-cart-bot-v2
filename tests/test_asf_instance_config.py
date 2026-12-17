import hashlib
import json
from contextlib import nullcontext

import pytest

from services.asf_instance_config import загрузить_реестр_экземпляров_asf
from services.asf_lifecycle import AsfSnapshot, ProcessIdentity


class FakeHost:
    def __init__(self, executable, work_dir, digest):
        self.executable = executable
        self.work_dir = work_dir
        self.digest = digest
        self.started = False

    def inspect(self):
        raise AssertionError("Загрузка конфигурации не должна опрашивать или запускать ASF")

    def start(self, _binary_id):
        self.started = True

    def stop(self, _expected):
        raise AssertionError("Загрузка конфигурации не должна останавливать ASF")


def _entry(root, instance_id, name):
    binary_dir = root / instance_id / "install"
    work_dir = root / instance_id / "profile"
    binary_dir.mkdir(parents=True)
    work_dir.mkdir(parents=True)
    binary = binary_dir / "ArchiSteamFarm.exe"
    binary.write_bytes(f"synthetic ASF {instance_id}".encode())
    return {
        "id": instance_id,
        "название": name,
        "исполняемый_файл": str(binary),
        "рабочий_каталог": str(work_dir),
        "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
    }


def _write_config(path, entries):
    path.write_text(json.dumps({"экземпляры": entries}, ensure_ascii=False), encoding="utf-8")
    return path


def test_loads_multiple_pinned_instances_without_starting_or_inspecting_them(tmp_path):
    first = _entry(tmp_path, "primary", "Основной ASF")
    second = _entry(tmp_path, "reserve", "Резервный ASF")
    config = _write_config(tmp_path / "asf.json", [first, second])
    created = []

    def host_factory(executable, work_dir, digest):
        host = FakeHost(executable, work_dir, digest)
        created.append(host)
        return host

    registry = загрузить_реестр_экземпляров_asf(
        config,
        project_dir=tmp_path,
        data_dir=tmp_path,
        host_factory=host_factory,
        maintenance_factory=lambda *_args: None,
    )

    assert registry.список_экземпляров() == (
        {"ид": "primary", "название": "Основной ASF"},
        {"ид": "reserve", "название": "Резервный ASF"},
    )
    assert len(created) == 2
    assert all(not host.started for host in created)


def test_shared_binary_requires_matching_hash_and_distinct_work_directories(tmp_path):
    first = _entry(tmp_path, "primary", "Основной ASF")
    second = _entry(tmp_path, "reserve", "Резервный ASF")
    second.update(исполняемый_файл=first["исполняемый_файл"], sha256=first["sha256"])
    config = _write_config(tmp_path / "asf.json", [first, second])
    hosts = []

    def factory(*args):
        host = FakeHost(*args)
        hosts.append(host)
        return host

    registry = загрузить_реестр_экземпляров_asf(
        config, project_dir=tmp_path, data_dir=tmp_path, host_factory=factory,
        maintenance_factory=lambda *_args: None,
    )
    assert len(registry.список_экземпляров()) == 2
    assert hosts[0].executable == hosts[1].executable
    assert hosts[0].work_dir != hosts[1].work_dir


def test_shared_binary_profiles_keep_lifecycle_operations_isolated(tmp_path):
    first = _entry(tmp_path, "primary", "Основной ASF")
    second = _entry(tmp_path, "reserve", "Резервный ASF")
    second.update(исполняемый_файл=first["исполняемый_файл"], sha256=first["sha256"])
    config = _write_config(tmp_path / "asf.json", [first, second])
    hosts = []

    class ManagedFakeHost:
        def __init__(self, executable, work_dir, digest):
            self.executable = executable
            self.work_dir = work_dir
            self.digest = digest
            self.pid = 2000 + len(hosts) + 1
            self.process = None
            self.calls = []

        def inspect(self):
            return AsfSnapshot(self.digest, self.process)

        def start(self, binary_id):
            assert binary_id == self.digest
            self.calls.append(("start", binary_id))
            self.process = ProcessIdentity(self.pid, 1)

        def stop(self, expected):
            assert expected == self.process
            self.calls.append(("stop", expected))
            self.process = None

    def factory(*args):
        host = ManagedFakeHost(*args)
        hosts.append(host)
        return host

    registry = загрузить_реестр_экземпляров_asf(
        config,
        project_dir=tmp_path,
        data_dir=tmp_path,
        host_factory=factory,
        maintenance_factory=lambda *_args: nullcontext(True),
    )

    assert hosts[0].executable == hosts[1].executable
    assert hosts[0].work_dir != hosts[1].work_dir
    first_confirmation = registry({"экземпляр": "primary", "действие": "start"})
    second_confirmation = registry({"экземпляр": "reserve", "действие": "start"})
    with pytest.raises(ValueError, match="новое подтверждение"):
        registry({
            "экземпляр": "reserve",
            "подтверждение": first_confirmation["подтверждение"],
        })

    assert registry({
        "экземпляр": "primary",
        "подтверждение": first_confirmation["подтверждение"],
    })["состояние"] == "запущен"
    assert hosts[0].process is not None
    assert hosts[1].process is None
    assert hosts[1].calls == []

    assert registry({
        "экземпляр": "reserve",
        "подтверждение": second_confirmation["подтверждение"],
    })["состояние"] == "запущен"
    assert hosts[0].process is not None
    assert hosts[1].process is not None

    stop_confirmation = registry({"экземпляр": "primary", "действие": "stop"})
    assert registry({
        "экземпляр": "primary",
        "подтверждение": stop_confirmation["подтверждение"],
    })["состояние"] == "остановлен"
    assert hosts[0].process is None
    assert hosts[1].process is not None
    assert hosts[0].calls == [("start", first["sha256"]), ("stop", ProcessIdentity(2001, 1))]
    assert hosts[1].calls == [("start", first["sha256"])]


@pytest.mark.parametrize("mutation, message", [
    (lambda entries: entries[1].update(id=entries[0]["id"]), "(?i)идентификатор.*повторяется"),
    (lambda entries: entries[1].update(рабочий_каталог=entries[0]["рабочий_каталог"]), "каталог.*повторяется"),
    (lambda entries: entries[1].update(исполняемый_файл=entries[0]["исполняемый_файл"]), "разные SHA-256"),
    (lambda entries: entries[0].update(password="secret-sentinel"), "неизвестные.*поля"),
])
def test_rejects_ambiguous_or_secret_bearing_instance_config(tmp_path, mutation, message):
    entries = [
        _entry(tmp_path, "primary", "Основной ASF"),
        _entry(tmp_path, "reserve", "Резервный ASF"),
    ]
    mutation(entries)
    config = _write_config(tmp_path / "asf.json", entries)
    created = []

    with pytest.raises(ValueError, match=message):
        загрузить_реестр_экземпляров_asf(
            config,
            project_dir=tmp_path,
            data_dir=tmp_path,
            host_factory=lambda *args: created.append(args),
            maintenance_factory=lambda *_args: None,
        )

    assert created == []


def test_rejects_duplicate_json_fields_and_unknown_top_level_fields(tmp_path):
    config = tmp_path / "asf.json"
    config.write_text('{"экземпляры": [], "экземпляры": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="повторяющиеся поля"):
        загрузить_реестр_экземпляров_asf(
            config, project_dir=tmp_path, data_dir=tmp_path,
            host_factory=lambda *args: None, maintenance_factory=lambda *_args: None,
        )

    config.write_text('{"экземпляры": [], "пароль": "secret-sentinel"}', encoding="utf-8")
    with pytest.raises(ValueError, match="неизвестные.*разделы"):
        загрузить_реестр_экземпляров_asf(
            config, project_dir=tmp_path, data_dir=tmp_path,
            host_factory=lambda *args: None, maintenance_factory=lambda *_args: None,
        )


def test_rejects_config_symlink(tmp_path):
    actual = _write_config(tmp_path / "actual.json", [])
    alias = tmp_path / "alias.json"
    try:
        alias.symlink_to(actual)
    except (OSError, NotImplementedError):
        pytest.skip("Создание символических ссылок недоступно в среде теста")

    with pytest.raises(ValueError, match="обычным файлом"):
        загрузить_реестр_экземпляров_asf(
            alias, project_dir=tmp_path, data_dir=tmp_path,
            host_factory=lambda *args: None, maintenance_factory=lambda *_args: None,
        )
