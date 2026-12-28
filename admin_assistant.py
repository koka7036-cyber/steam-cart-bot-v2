"""Read-only диагностика администратора по состоянию и ограниченным журналам."""
from __future__ import annotations

from dataclasses import dataclass, replace
import re
from collections.abc import Callable

from system_status import СнимокСостояния, Состояние


@dataclass(frozen=True)
class СоветАдминистратору:
    тема: str
    приоритет: int
    наблюдение: str
    действие: str


@dataclass(frozen=True)
class ОтчётАдминистратора:
    советы: tuple[СоветАдминистратору, ...]
    журналы_доступны: bool
    факты: tuple[tuple[str, str], ...] = ()


_ПРАВИЛА = (
    ("авторизация", re.compile(r"\b(?:401|403|unauthorized|forbidden)\b|авторизаци|недействительн.*сесси", re.I),
     "Проверить состояние авторизации в соответствующей интеграции. Секреты в отчёт не включать."),
    ("лимит запросов", re.compile(r"\b429\b|rate.?limit|too many requests|лимит запросов", re.I),
     "Проверить частоту запросов и предусмотренную задержку повторов."),
    ("таймаут", re.compile(r"time.?out|timed out|таймаут|время ожидания", re.I),
     "Проверить доступность службы и время ожидания. Повторять критические операции только после сверки."),
    ("хранилище", re.compile(r"sqlite.*(?:error|exception|locked|corrupt|malformed|ошиб)|database is locked|database.*(?:corrupt|malformed)|диск.*(?:ошиб|заполн)", re.I),
     "Проверить свободное место и целостность копии базы. Рабочую базу автоматически не изменять."),
    ("сетевая связь", re.compile(r"connection (?:refused|reset|error)|name resolution|сетев.*ошиб", re.I),
     "Проверить сетевую доступность и локальную конфигурацию подключения."),
)
_ОШИБКА = re.compile(r"\b(?:error|exception|traceback|failed)\b|ошибк|сбой", re.I)


def сформировать_отчёт_администратора(
    snapshot: СнимокСостояния, logs: dict | None, *,
    финансовые_записи: tuple[dict, ...] | list[dict] | None = None,
    журнал_расходов: dict | None = None,
    каталог: tuple | list | None = None,
    сортировщик: Callable[[tuple[СоветАдминистратору, ...]], tuple[int, ...]] | None = None,
) -> ОтчётАдминистратора:
    """Классифицировать признаки без вывода строк журналов или выполнения действий."""
    if not isinstance(snapshot, СнимокСостояния):
        raise ValueError("Нужен подтверждённый снимок состояния")
    advice = []
    facts = []
    states = [item.состояние for item in snapshot.компоненты]
    if states:
        facts.append(("службы", f"Служб в снимке — {len(states)}, с ошибкой — {states.count(Состояние.ОШИБКА)}, "
                      f"без подтверждённого состояния — {states.count(Состояние.НЕИЗВЕСТНО)}."))
        severity = {Состояние.ОК: 0, Состояние.ПРЕДУПРЕЖДЕНИЕ: 1,
                    Состояние.НЕИЗВЕСТНО: 2, Состояние.ОШИБКА: 3}
        for label in ("FunPay", "Playerok", "Steam", "ASF", "Telegram"):
            matches = [item.состояние for item in snapshot.компоненты if label.casefold() in item.имя.casefold()]
            if not matches:
                continue
            worst = max(matches, key=lambda state: severity.get(state, 2))
            observation = f"{label} · состояние — {worst.value}."
            facts.append(("службы", observation))
            if worst != Состояние.ОК:
                priority = {Состояние.ОШИБКА: 100, Состояние.НЕИЗВЕСТНО: 70,
                            Состояние.ПРЕДУПРЕЖДЕНИЕ: 60}.get(worst, 70)
                advice.append(СоветАдминистратору("состояние служб", priority, observation,
                    f"Проверить состояние {label} в разделе интеграции."))
    # В рабочих снимках сводка ядра относится к Playerok, FunPay передаётся отдельно.
    for platform, queue in (("Playerok", snapshot.сводка_очереди), ("FunPay", snapshot.сводка_очереди_funpay)):
        if queue is None:
            continue
        text = (f"{platform} · готово — {queue.готово}, отложено — {queue.отложено}, "
                f"в работе — {queue.обрабатывается}, на проверке — {queue.ручная_проверка}.")
        if queue.аренда_истекла is not None:
            text += f" Аренд истекло — {queue.аренда_истекла}, срок неизвестен — {queue.аренда_неизвестна}."
        elif queue.обрабатывается:
            text += " Сроки аренды не измерены."
        facts.append(("очередь", text))
        if queue.ручная_проверка:
            advice.append(СоветАдминистратору("очередь", 90,
                f"{platform} · на ручной проверке задач — {queue.ручная_проверка}.",
                f"Открыть очередь {platform} и проверить причины ручного рассмотрения."))
        if queue.аренда_истекла:
            advice.append(СоветАдминистратору("очередь", 95,
                f"{platform} · истекло аренд — {queue.аренда_истекла}.",
                f"Проверить обработчики {platform} и результат операций перед восстановлением."))
        if queue.аренда_неизвестна:
            advice.append(СоветАдминистратору("очередь", 85,
                f"{platform} · срок аренды неизвестен — {queue.аренда_неизвестна}.",
                f"Проверить журнал аренды {platform} вручную."))
    for state, priority, observation in (
        (Состояние.ОШИБКА, 100, "Компонентов с ошибкой"),
        (Состояние.НЕИЗВЕСТНО, 70, "Компонентов без подтверждённого состояния"),
        (Состояние.ПРЕДУПРЕЖДЕНИЕ, 60, "Компонентов с предупреждением"),
    ):
        count = states.count(state)
        if count:
            advice.append(СоветАдминистратору("состояние служб", priority, f"{observation} — {count}.",
                                             "Открыть список сервисов и проверить указанные состояния."))
    if not states:
        advice.append(СоветАдминистратору("состояние служб", 70, "Снимок компонентов пуст.",
                                         "Проверить источник состояния служб."))
    if финансовые_записи is not None:
        from financial_analytics import построить_финансовый_отчёт
        if not isinstance(финансовые_записи, (tuple, list)) or len(финансовые_записи) > 10000:
            raise ValueError("Некорректные финансовые записи")
        confirmed = [row for row in финансовые_записи if isinstance(row, dict) and row.get("confirmed") is True]
        currencies = [row.get("currency") for row in confirmed]
        if confirmed and (any(not isinstance(c, str) or not re.fullmatch(r"[A-Z]{3}", c) for c in currencies)
                          or len(set(currencies)) != 1):
            advice.append(СоветАдминистратору("финансы", 75, "Валюта записей не подтверждена или различается.",
                                             "Проверить валюты перед сравнением прибыли."))
            финансовые_записи = ()
        financial = построить_финансовый_отчёт(финансовые_записи)
        if (financial.заказы and not financial.причина_неполноты and financial.прибыль is not None
                and currencies and len(set(currencies)) == 1 and isinstance(currencies[0], str)
                and re.fullmatch(r"[A-Z]{3}", currencies[0]) and abs(financial.прибыль.adjusted()) <= 12):
            amount = financial.чистая_прибыль if financial.чистая_прибыль is not None else financial.прибыль
            label = "чистая прибыль по заказам" if financial.чистая_прибыль is not None else "прибыль после себестоимости и комиссий"
            if abs(amount.adjusted()) <= 12:
                facts.append(("финансы", f"Подтверждённых заказов — {financial.заказы}, "
                              f"{label} — {amount:.2f} {currencies[0]}."))
        effective_profit = financial.чистая_прибыль if financial.чистая_прибыль is not None else financial.прибыль
        if журнал_расходов is not None:
            from financial_expenses import attach_store_expenses
            currency = (currencies[0] if currencies and all(isinstance(code, str) for code in currencies)
                        and len(set(currencies)) == 1 else None)
            expense_snapshot = attach_store_expenses({
                "статус": "готово" if financial.чистая_прибыль is not None and not financial.причина_неполноты else "нет_данных",
                "валюта": currency,
                "чистая_прибыль": str(financial.чистая_прибыль) if financial.чистая_прибыль is not None else None,
            }, журнал_расходов, "all")["расходы_магазина"]
            if expense_snapshot["статус"] == "готово" and len(expense_snapshot["сумма"]) <= 40:
                facts.append(("финансы", f"Общие расходы магазина — {expense_snapshot['сумма']} {expense_snapshot['валюта']}."))
                store_net = expense_snapshot["чистая_прибыль_магазина"]
                if store_net is not None and len(store_net) <= 40:
                    facts.append(("финансы", f"Чистая прибыль магазина — {store_net} {expense_snapshot['валюта']}."))
                    if store_net.startswith("-"):
                        advice.append(СоветАдминистратору("финансы", 85, "Чистая прибыль магазина отрицательна.",
                                                         "Проверить общие расходы и рентабельность заказов."))
        if financial.заказы and financial.причина_неполноты:
            advice.append(СоветАдминистратору("финансы", 75, "Финансовые записи неполны.",
                                             "Проверить себестоимость и комиссии перед оценкой прибыли."))
        elif financial.заказы and effective_profit is not None and effective_profit < 0:
            advice.append(СоветАдминистратору("цены и прибыль", 85, "По подтверждённым записям есть убыток.",
                                             "Проверить себестоимость, комиссии, возвраты, расходы и минимальную цену в предпросмотре."))
    if каталог is not None:
        from product_model import Product
        if not isinstance(каталог, (tuple, list)) or any(not isinstance(item, Product) for item in каталог):
            raise ValueError("Некорректный каталог")
        if not каталог:
            advice.append(СоветАдминистратору("ассортимент", 50, "Локальный каталог пуст.",
                                             "Проверить заполнение каталога товаров."))
        facts.append(("каталог", f"Товаров в локальном каталоге — {len(каталог)}."))
        below_cost = sum(1 for item in каталог if item.purchase_price > 0 and item.sale_price < item.purchase_price)
        unknown_cost = sum(1 for item in каталог if item.purchase_price == 0)
        facts.append(("цены", f"Цена ниже закупочной у {below_cost} товаров. "
                      f"Нулевая закупочная цена у {unknown_cost} товаров. Комиссии в сравнении не учтены."))
        if below_cost:
            advice.append(СоветАдминистратору("цены и прибыль", 75, f"Цена ниже закупочной у {below_cost} товаров.",
                                             "Проверить цены и комиссии в предпросмотре ценообразования."))
    if logs is not None and (not isinstance(logs, dict) or not isinstance(logs.get("журналы"), list)):
        raise ValueError("Формат журналов не подтверждён")
    available = bool(logs and logs["журналы"])
    counts = [0] * len(_ПРАВИЛА)
    unknown = 0
    for log in (logs["журналы"][:8] if available else ()):
        if not isinstance(log, dict) or not isinstance(log.get("строки"), list):
            available = False
            continue
        if log.get("ошибка"):
            available = False
        for line in log["строки"][-200:]:
            if not isinstance(line, str):
                available = False
                continue
            line = line[:4096]
            match = next((i for i, (_, pattern, _) in enumerate(_ПРАВИЛА) if pattern.search(line)), None)
            if match is not None:
                counts[match] += 1
            elif _ОШИБКА.search(line):
                unknown += 1
    for (topic, _, action), count in zip(_ПРАВИЛА, counts):
        if count:
            advice.append(СоветАдминистратору(topic, 80, f"Строк с соответствующими признаками — {count}.", action))
    if unknown:
        advice.append(СоветАдминистратору("другие ошибки", 75, f"Нераспознанных строк ошибок — {unknown}.",
                                         "Проверить журнал вручную в разделе «Журналы»."))
    if available:
        facts.append(("журналы", f"Распознанных признаков ошибок — {sum(counts)}, "
                      f"прочих строк ошибок — {unknown}. Проверены последние строки доступных журналов."))
    ordered = tuple(sorted(advice, key=lambda x: -x.приоритет))
    if сортировщик is not None:
        # Провайдер получает только готовые безопасные советы и может менять их порядок.
        try:
            indexes = tuple(сортировщик(ordered))
            if (len(indexes) == len(ordered) and all(type(i) is int for i in indexes)
                    and set(indexes) == set(range(len(ordered)))):
                ordered = tuple(ordered[i] for i in indexes)
        except Exception:
            pass
    return ОтчётАдминистратора(ordered, available, tuple(facts))


def уточнить_отчёт_локальной_моделью(report: ОтчётАдминистратора, provider) -> ОтчётАдминистратора:
    """Модель отмечает один из советов высшего приоритета, сохраняя остальные."""
    if not report.советы or provider is None:
        return report
    highest = max(item.приоритет for item in report.советы)
    candidates = tuple((str(i), f"{item.тема}. {item.наблюдение} {item.действие}")
                       for i, item in enumerate(report.советы) if item.приоритет == highest)
    try:
        selected = provider.select("admin", "Какой совет проверить первым?", candidates)
        if selected not in {key for key, _ in candidates}:
            return report
        index = int(selected)
        items = list(report.советы)
        items.insert(0, items.pop(index))
        return replace(report, советы=tuple(items))
    except Exception:
        return report


_ТЕМЫ_ВОПРОСА = {
    "службы": (r"funpay|playerok|steam|\basf\b|telegram|интеграц|служб|сервис|подключени|integration|service",
               {"состояние служб"}),
    "журналы": (r"журнал|лог(?:и|ов|ах|а|е)?\b|ошиб|сбо[йяи]|таймаут|\blogs?\b|errors?|timeout",
                {"авторизация", "лимит запросов", "таймаут", "хранилище", "сетевая связь", "другие ошибки"}),
    "очередь": (r"очеред|задач|queue|tasks?\b", {"очередь"}),
    "финансы": (r"финанс|прибыл|выруч|комисси|profit|revenue|finance", {"финансы", "цены и прибыль"}),
    "цены": (r"цен[аыуеой]|ценообраз|pricing|prices?\b", {"цены и прибыль"}),
    "каталог": (r"каталог|ассортимент|товар|catalog|assortment|products?\b", {"ассортимент"}),
}


def ответ_администратору(вопрос: str, report: ОтчётАдминистратора, provider=None) -> dict:
    """Ответить по проверенным агрегатам. Исходный вопрос модели не передаётся."""
    if (not isinstance(вопрос, str) or not 1 <= len(вопрос.strip()) <= 500
            or not вопрос.strip().isprintable()):
        raise ValueError("Укажите вопрос длиной до 500 символов")
    question = вопрос.casefold()
    topics = [topic for topic, (pattern, _) in _ТЕМЫ_ВОПРОСА.items() if re.search(pattern, question, re.I)]
    if not topics and re.search(r"состояни|сводк|отч[её]т|магазин|status|report|store", question):
        topics = list(_ТЕМЫ_ВОПРОСА)
    if not topics:
        return {"темы": [], "факты": [], "советы": [],
                "сообщение": "Уточните тему вопроса. Доступны службы, журналы, очередь, финансы, цены и каталог."}
    advice_topics = set().union(*(_ТЕМЫ_ВОПРОСА[topic][1] for topic in topics))
    platforms = tuple(label for label in ("FunPay", "Playerok", "Steam", "ASF", "Telegram")
                      if label.casefold() in question)
    queue_platforms = tuple(label for label in platforms if label in ("FunPay", "Playerok"))
    def scoped(text, labels):
        return any(text.startswith(label + " ·") for label in labels)
    def advice_matches(item):
        if item.тема not in advice_topics:
            return False
        if item.тема == "состояние служб" and platforms:
            return scoped(item.наблюдение, platforms)
        if item.тема == "очередь" and platforms:
            return scoped(item.наблюдение, queue_platforms)
        return True
    selected = replace(report, советы=tuple(item for item in report.советы if advice_matches(item)))
    if provider is not None:
        selected = уточнить_отчёт_локальной_моделью(selected, provider)
    facts = [{"тема": topic, "текст": text} for topic, text in report.факты if topic in topics
             and not (topic == "службы" and platforms and not scoped(text, platforms))
             and not (topic == "очередь" and platforms and not scoped(text, queue_platforms))]
    missing = [topic for topic in topics if not any(f["тема"] == topic for f in facts)]
    message = "Ответ составлен по локальным снимкам. Действия не выполнялись."
    if "журналы" in topics and platforms:
        message += " Признаки журналов подсчитаны по всем доступным службам."
    if missing:
        message += " Недостаточно подтверждённых данных по темам: " + ", ".join(missing) + "."
    return {"темы": topics, "факты": facts, "советы": [
        {"тема": item.тема, "наблюдение": item.наблюдение, "действие": item.действие}
        for item in selected.советы], "сообщение": message}
