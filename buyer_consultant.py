"""Проверенные ответы покупателям. По умолчанию работает локально без сети."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
import json
from pathlib import Path
from types import MappingProxyType
import unicodedata


def _text(value: object, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("Некорректный текст базы ответов")
    if any(unicodedata.category(char) == "Cc" and char not in "\n\t" for char in value):
        raise ValueError("Недопустимые символы базы ответов")
    return value.strip()


def _question(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split()).rstrip("?").strip()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторный ключ базы ответов")
        result[key] = value
    return result


@dataclass(frozen=True)
class BuyerAnswer:
    answer: str | None
    handoff_required: bool
    reason: str


@dataclass(frozen=True)
class _Entry:
    id: str
    product_id: str
    questions: Mapping[str, tuple[str, ...]]
    answers: Mapping[str, str]


class BuyerKnowledge:
    def __init__(self, document: object, product_ids: Iterable[str]):
        if isinstance(product_ids, (str, bytes)):
            raise ValueError("Нужен список ID товаров")
        allowed = set(product_ids)
        if (not isinstance(document, dict) or set(document) != {"version", "entries"}
                or type(document["version"]) is not int or document["version"] != 1
                or not isinstance(document["entries"], list) or len(document["entries"]) > 2000):
            raise ValueError("Формат базы ответов не поддерживается")
        entries = []
        seen = set()
        for item in document["entries"]:
            if not isinstance(item, dict) or set(item) != {"id", "product_id", "approved", "questions", "answers"}:
                raise ValueError("Некорректная запись базы ответов")
            identity = _text(item["id"], 128)
            product = _text(item["product_id"], 256)
            if identity != item["id"] or product != item["product_id"] or identity in seen or product not in allowed:
                raise ValueError("ID ответа или товара не подтверждён")
            if item["approved"] is not True:
                raise ValueError("Ответ не утверждён")
            questions, answers = item["questions"], item["answers"]
            if (not isinstance(questions, dict) or not isinstance(answers, dict)
                    or not questions or set(questions) != set(answers) or not set(questions) <= {"ru", "en"}):
                raise ValueError("Языки вопросов и ответов должны совпадать")
            normalized = {}
            for language, aliases in questions.items():
                if not isinstance(aliases, list) or not 1 <= len(aliases) <= 32:
                    raise ValueError("Некорректные варианты вопроса")
                normalized[language] = tuple(_question(_text(alias, 1000)) for alias in aliases)
                if any(not alias for alias in normalized[language]):
                    raise ValueError("Пустой вариант вопроса")
            entries.append(_Entry(identity, product, MappingProxyType(normalized), MappingProxyType({
                language: _text(answer, 1000) for language, answer in answers.items()
            })))
            seen.add(identity)
        self.entries = tuple(entries)
        # Preserve the operator's original spelling for a staged export.
        self._document = json.dumps(document, ensure_ascii=False)

    def document(self) -> dict:
        return json.loads(self._document)

    @classmethod
    def from_file(cls, path: str | Path, product_ids: Iterable[str]) -> BuyerKnowledge:
        try:
            with Path(path).open("rb") as stream:
                raw = stream.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError("База ответов слишком велика")
            document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
            raise ValueError("База ответов недоступна или повреждена") from None
        return cls(document, product_ids)


def preview_buyer_answer(knowledge: BuyerKnowledge, product_id: str, question: str,
                         language: str = "ru", selector: Callable[[str, tuple[str, ...]], str | None] | None = None) -> BuyerAnswer:
    """Вернуть только утверждённый текст. Неизвестный или неоднозначный вопрос передаётся оператору."""
    if not isinstance(knowledge, BuyerKnowledge) or language not in {"ru", "en"}:
        raise ValueError("Некорректная база или язык")
    normalized = _question(_text(question, 1000))
    matches = tuple(entry for entry in knowledge.entries if entry.product_id == product_id
                    and normalized in entry.questions.get(language, ()))
    if len(matches) != 1:
        return BuyerAnswer(None, True, "ambiguous" if matches else "unknown")
    entry = matches[0]
    if selector is not None:
        try:
            selected = selector(normalized, (entry.id,))
        except Exception:
            return BuyerAnswer(None, True, "selector_failed")
        if selected != entry.id:
            return BuyerAnswer(None, True, "selector_rejected")
    return BuyerAnswer(entry.answers[language], False, "approved")


def suggest_buyer_answer(knowledge: BuyerKnowledge, product_id: str, question: str,
                         language: str, provider) -> BuyerAnswer:
    """Локальная модель выбирает утверждённый ответ. Неизвестные ответы передаются оператору."""
    if not isinstance(knowledge, BuyerKnowledge) or language not in {"ru", "en"}:
        raise ValueError("Некорректная база или язык")
    question = _text(question, 1000)
    entries = tuple(entry for entry in knowledge.entries
                    if entry.product_id == product_id and language in entry.questions)
    if provider is None or not 1 <= len(entries) <= 64:
        return BuyerAnswer(None, True, "unavailable")
    choices = tuple((entry.id, " | ".join(entry.questions[language])[:2048]) for entry in entries)
    try:
        selected = provider.select("buyer", question, choices)
    except Exception:
        return BuyerAnswer(None, True, "selector_failed")
    matches = [entry for entry in entries if entry.id == selected]
    if len(matches) != 1:
        return BuyerAnswer(None, True, "unknown")
    return BuyerAnswer(matches[0].answers[language], False, "approved")


def recommend_catalog_product(products, question: str, provider):
    """Выбрать один товар из ограниченного каталога. Все характеристики берутся из записи товара."""
    from product_model import Product

    question = _text(question, 1000)
    if provider is None or not isinstance(products, (tuple, list)) or not 1 <= len(products) <= 64:
        return None
    if any(not isinstance(item, Product) for item in products) or len({p.product_id for p in products}) != len(products):
        return None
    products = tuple(item for item in products if item.catalog_active is not False)
    if not products:
        return None
    def label(product):
        parts = [product.name[:400], product.category[:200], product.delivery_method[:150]]
        details = product.buyer_details
        if details is not None:
            for field in ("description_ru", "description_en", "region_ru", "region_en"):
                value = getattr(details, field)
                if value:
                    parts.append(f"{field}: {value[:250]}")
        return " | ".join(parts)[:2048]

    choices = tuple((p.product_id, label(p)) for p in products)
    try:
        selected = provider.select("catalog", question, choices)
    except Exception:
        return None
    return next((p for p in products if p.product_id == selected), None)
