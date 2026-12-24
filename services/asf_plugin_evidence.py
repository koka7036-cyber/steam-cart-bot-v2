"""Оценка загрузки ASF-плагинов по опубликованным протоколам проверок проекта."""

from __future__ import annotations

from services.asf_read_only_client import safe_asf_plugin_field, valid_asf_instance_version


# Только точные версии и условия отдельных проверок. Успешная загрузка не
# подтверждает работу команд, совместимость набора или безопасность включения.
_ПРОВЕРКИ = {
    ("asfenhance", "3.0.0.6", "7.0.1.0"): (
        "загрузка подтверждена",
        "В изолированной среде плагин загрузился без IPC. Команды и совместная работа не проверялись.",
        ".NET 11.0.0, Windows x64, без IPC",
        "docs/EVIDENCE/2026-12-12-asfenhance-306-asf7010-smoke.md",
    ),
    ("asffreegames", "1.9.0.0", "7.0.0.12"): (
        "загрузка не удалась",
        "При инициализации отсутствовал интерфейс IBotCommand2. Плагин не следует включать на этой сборке.",
        ".NET 11.0.1, Windows x64",
        "docs/EVIDENCE/2026-12-12-asffreegames-19-asf7012-smoke.md",
    ),
    ("asffreegames", "1.9.0.0", "7.0.1.0"): (
        "загрузка не удалась",
        "При загрузке выявлена недоступность интерфейса IBotCommand2. Совместимость с этой сборкой не подтверждена.",
        ".NET 11.0.0",
        "docs/EVIDENCE/2026-12-10-asffreegames-19-asf7010-smoke.md",
    ),
    ("freepackages", "1.7.2.4", "7.0.0.12"): (
        "загрузка подтверждена",
        "В изолированной среде плагин загрузился. Активация пакетов и совместная работа не проверялись.",
        ".NET 11.0.0, ASF generic, без аккаунтов",
        "docs/EVIDENCE/2026-12-12-freepackages-1724-asf70012-smoke.md",
    ),
}


def оценить_плагины_asf(плагины: list[dict], версия_asf: str | None) -> list[dict]:
    """Сопоставить метаданные с точными парами версий из протоколов.

    Вход совместим с результатом AsfReadOnlyClient.get_plugins(). Оценка
    относится только к зафиксированному испытанию загрузки. Среда текущего
    экземпляра не проверяется. Файлы, сеть и процессы не используются.
    """
    if версия_asf is not None and not valid_asf_instance_version(версия_asf):
        raise ValueError("Версия ASF не подтверждена.")
    if not isinstance(плагины, list) or len(плагины) > 256:
        raise ValueError("Список плагинов не подтверждён.")

    result = []
    seen = set()
    for plugin in плагины:
        if not isinstance(plugin, dict):
            raise ValueError("Метаданные плагина не подтверждены.")
        name = safe_asf_plugin_field(plugin.get("название"))
        version = safe_asf_plugin_field(plugin.get("версия"), version=True)
        if name is None or version is None or name.casefold() in seen:
            raise ValueError("Метаданные плагина не подтверждены или неоднозначны.")
        seen.add(name.casefold())
        evidence = _ПРОВЕРКИ.get((name.casefold(), version, версия_asf))
        if evidence is None:
            evidence = (
                "нет данных",
                "Для этой пары версий нет изолированной проверки загрузки. Совместимость не подтверждена.",
                None,
                None,
            )
        assessment, details, environment, source = evidence
        result.append({
            "название": name,
            "версия": version,
            "оценка": assessment,
            "подробности": details,
            "среда": environment,
            "источник": source,
        })
    return result
