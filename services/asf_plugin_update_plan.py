"""Локальный план обновления ASF-плагина. Файлы и IPC не используются."""
from __future__ import annotations

import re
import json

import requests

from services.asf_plugin_evidence import оценить_плагины_asf
from services.asf_read_only_client import safe_asf_plugin_field, valid_asf_instance_version


# Метаданные сохранённых протоколов. Хеш относится к архиву, а не к установленной DLL.
# Отсутствие сведений о зависимостях не означает их отсутствия.
_CANDIDATES = {
    ("asfenhance", "3.0.0.6"): {
        "название": "ASFEnhance", "версия": "3.0.0.6",
        "источник": "https://github.com/chr233/ASFEnhance/releases/tag/3.0.0.6",
        "лицензия": "AGPL-3.0",
        "лицензия_источник": "https://github.com/chr233/ASFEnhance/blob/3.0.0.6/LICENSE",
        "sha256": "60b211bf9e4690fa1be3b8559c64adfd6c5c16627c672d27093e8e028b866943",
        "digest_издателя": True,
        "протокол": "docs/EVIDENCE/2026-12-12-asfenhance-306-asf7010-smoke.md",
    },
    ("asffreegames", "1.9.0.0"): {
        "название": "ASFFreeGames", "версия": "1.9.0.0",
        "источник": "https://github.com/maxisoft/ASFFreeGames/releases/tag/v1.9.0",
        "лицензия": "AGPL-3.0",
        "лицензия_источник": "https://github.com/maxisoft/ASFFreeGames/blob/v1.9.0/LICENSE.txt",
        "sha256": "6cb9f9ea2860fa592d7fe4abb24bf0d9e4618459a1dea7f9c810f9126ab484b1",
        "digest_издателя": False,
        "протокол": "docs/EVIDENCE/2026-12-12-asffreegames-19-asf7012-smoke.md",
    },
    ("freepackages", "1.7.2.4"): {
        "название": "FreePackages", "версия": "1.7.2.4",
        "источник": "https://github.com/Citrinate/FreePackages/releases/tag/1.7.2.4",
        "лицензия": "Apache-2.0",
        "лицензия_источник": "https://github.com/Citrinate/FreePackages/blob/1.7.2.4/LICENSE",
        "sha256": "a92e1336aeab6208f2315e5afba7b7f76a2d5755ac7415fac43131c25f312059",
        "digest_издателя": True,
        "протокол": "docs/EVIDENCE/2026-12-12-freepackages-1724-asf70012-smoke.md",
    },
}


def _name(value):
    name = safe_asf_plugin_field(value)
    if name is None or name != value:
        raise ValueError("Некорректное имя ASF-плагина")
    return name


def _version(value):
    version = safe_asf_plugin_field(value, version=True)
    if version is None or version != value or not valid_asf_instance_version(version):
        raise ValueError("Некорректная версия ASF-плагина")
    return version


def _version_key(value):
    parts = tuple(map(int, value.split(".")))
    return parts + (0,) * (4 - len(parts))


def plugin_update_candidates(name):
    """Вернуть копии кандидатов из локальных протоколов для указанного плагина."""
    name = _name(name)
    return [dict(candidate) for (key, _), candidate in _CANDIDATES.items() if key == name.casefold()]


def preview_plugin_update(name, installed_version, candidate_version, asf_version, *, installed_sha256=None,
                          installed_dll=None, backup_dll=None):
    """Проверить метаданные плана. Никогда не разрешает исполнение обновления.

    installed_sha256, если указан, является заявленным хешем установленной DLL.
    При передаче обоих локальных путей хеши DLL проверяются без изменения файлов.
    """
    name = _name(name)
    installed_version = _version(installed_version)
    candidate_version = _version(candidate_version)
    if asf_version is not None and not valid_asf_instance_version(asf_version):
        raise ValueError("Некорректная версия ASF")
    if installed_sha256 is not None and (
        not isinstance(installed_sha256, str) or re.fullmatch(r"[a-fA-F0-9]{64}", installed_sha256) is None
    ):
        raise ValueError("Некорректный SHA-256 установленной DLL")

    if (installed_dll is None) != (backup_dll is None) or (installed_dll is not None and installed_sha256 is None):
        raise ValueError("Для проверки копии нужны оба пути и ожидаемый SHA-256")

    candidate = _CANDIDATES.get((name.casefold(), candidate_version))
    checks = []

    def check(title, state, description):
        checks.append({"проверка": title, "состояние": state, "описание": description})

    if candidate is None:
        check("Источник", "блокирует", "Кандидат отсутствует в локальных протоколах.")
    else:
        check("Источник", "подтверждено", "Источник зафиксирован в протоколе " + candidate["протокол"])
    newer = _version_key(candidate_version) > _version_key(installed_version)
    check("Версия", "подтверждено" if newer else "блокирует",
          "Версия кандидата новее установленной." if newer else "Кандидат не новее установленной версии.")
    if candidate and candidate["лицензия"]:
        check("Лицензия", "подтверждено", "Лицензия версии: " + candidate["лицензия"] + ". Источник: " + candidate["лицензия_источник"])
    else:
        check("Лицензия", "нет данных", "Лицензия кандидата не подтверждена.")
    check("Зависимости", "нет данных", "Полный состав зависимостей и совместимость набора требуют проверки.")

    if candidate and asf_version:
        evidence = оценить_плагины_asf([{"название": candidate["название"], "версия": candidate_version}], asf_version)[0]
        if evidence["оценка"] == "загрузка подтверждена":
            check("Совместимость", "подтверждено", evidence["подробности"])
        elif evidence["оценка"] == "загрузка не удалась":
            check("Совместимость", "блокирует", evidence["подробности"])
        else:
            check("Совместимость", "нет данных", evidence["подробности"])
    else:
        check("Совместимость", "нет данных", "Нет точной пары версий плагина и ASF.")

    if candidate and candidate["digest_издателя"]:
        check("Хеш архива", "подтверждено", "Хеш опубликованного архива зафиксирован в протоколе. Локальный файл не проверен.")
    else:
        check("Хеш архива", "нет данных", "Хеш издателя отсутствует или кандидат неизвестен.")
    check("Резервная копия", "нет данных",
          "Заявленный хеш DLL требует проверки файла и копии." if installed_sha256
          else "Хеш установленной DLL и резервная копия не подтверждены.")
    if installed_dll is not None:
        from services.asf_plugin_rollback import verify_plugin_rollback
        checks.append(verify_plugin_rollback(name, installed_dll, backup_dll, installed_sha256))
    state = ("кандидат не найден" if candidate is None else
             "обновление не требуется" if not newer else "предпросмотр с ограничениями")
    return {
        "название": name, "установлено": installed_version, "кандидат": candidate_version,
        "версия_asf": asf_version, "состояние": state, "проверки": checks,
        "план_отката": [
            "До любых изменений остановить экземпляр ASF с отдельного разрешения и определить точную DLL.",
            "Сохранить текущую DLL и связанные файлы в отдельной папке проекта, вычислить и записать SHA-256 каждого файла.",
            "Проверить хеши копии и записать версии ASF, .NET и плагина. Хранить исходную копию до проверки запуска.",
            "При сбое восстановить только сохранённые файлы после остановки ASF и сверить их SHA-256.",
        ],
        "разрешено_исполнение": False,
    }


_RELEASES = {
    "asfenhance": ("chr233/ASFEnhance", {"ASFEnhance.zip", "ASFEnhanceWithIpc.zip"}),
    "asffreegames": ("maxisoft/ASFFreeGames", {"ASFFreeGames-generic.zip"}),
    "freepackages": ("Citrinate/FreePackages", {"FreePackages.zip"}),
}


def fetch_plugin_release(name, *, session_factory=requests.Session):
    """Прочитать метаданные стабильного релиза из разрешённого репозитория."""
    name = _name(name)
    entry = _RELEASES.get(name.casefold())
    if entry is None:
        raise ValueError("Источник плагина не подтверждён")
    repository, allowed_assets = entry
    unavailable = {"название": name, "состояние": "недоступно", "тег": None, "источник": None, "архивы": []}
    try:
        with session_factory() as session:
            session.trust_env = False
            with session.get("https://api.github.com/repos/" + repository + "/releases/latest",
                             headers={"Accept": "application/vnd.github+json", "User-Agent": "SteamCartManager"},
                             timeout=(3, 5), allow_redirects=False, stream=True) as response:
                if response.status_code != 200:
                    return unavailable
                body = bytearray()
                for chunk in response.iter_content(chunk_size=8192):
                    body.extend(chunk)
                    if len(body) > 262144:
                        return unavailable
        release = json.loads(body)
        if not isinstance(release, dict) or release.get("draft") is not False or release.get("prerelease") is not False:
            return unavailable
        tag = release.get("tag_name")
        if not isinstance(tag, str) or not re.fullmatch(r"v?[0-9]{1,6}(?:\.[0-9]{1,6}){1,3}", tag):
            return unavailable
        assets = release.get("assets")
        if not isinstance(assets, list) or len(assets) > 100:
            return unavailable
        found = []
        for asset in assets:
            if not isinstance(asset, dict) or asset.get("name") not in allowed_assets:
                continue
            asset_name = asset["name"]
            if any(row["имя"] == asset_name for row in found):
                return unavailable
            digest = asset.get("digest")
            digest = digest[7:].lower() if isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest) else None
            found.append({"имя": asset_name, "sha256_издателя": digest})
        return {"название": name, "состояние": "найден", "тег": tag,
                "источник": "https://github.com/" + repository + "/releases/tag/" + tag, "архивы": found}
    except (requests.RequestException, ValueError, TypeError, UnicodeError, RecursionError):
        return unavailable


def demo_plugin_release(name):
    """Синтетический релиз для демонстрации без сети."""
    if not plugin_update_candidates(name):
        raise ValueError("Источник плагина не подтверждён")
    return {"название": name, "режим": "demo", "состояние": "найден", "тег": "99.0.0",
            "источник": None, "архивы": []}
