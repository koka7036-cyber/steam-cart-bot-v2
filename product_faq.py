"""Deterministic FAQ previews grounded only in saved catalog fields."""
from __future__ import annotations

from dataclasses import dataclass
import re

from product_model import Product


@dataclass(frozen=True)
class ProductFaqPreview:
    answer: str | None
    handoff_required: bool
    reason: str


_INTENTS = {
    "price": ("цен", "стоим", "сколько стоит", "price", "how much does it cost"),
    "delivery": (
        "выдач", "достав", "получить товар", "получить заказ",
        "получение товара", "получение заказа", "delivery", "how do i receive the item", "how do i receive the order",
    ),
    "identity": ("что за товар", "какой товар", "название", "category", "product name"),
}
# Только полные простые вопросы. Уточнения и составные вопросы передаются оператору.
_DETAIL_QUESTIONS = {
    "description": frozenset((
        "описание товара", "какое описание товара", "расскажи о товаре",
        "what is the product description", "what is the description of the product",
        "describe the product",
    )),
    "activation": frozenset((
        "как активировать", "как активировать товар", "как активировать ключ",
        "как проходит активация", "инструкция по активации",
        "how do i activate it", "how do i activate the product",
        "how do i activate the key", "what are the activation instructions",
    )),
    "warranty": frozenset((
        "какая гарантия", "какая гарантия на товар", "есть ли гарантия",
        "есть ли гарантия на товар", "условия гарантии",
        "what is the warranty", "what is the warranty on the product",
        "is there a warranty", "what are the warranty terms",
    )),
    "region": frozenset((
        "какие региональные ограничения", "какие региональные ограничения у товара",
        "для какого региона товар", "какие регионы поддерживаются",
        "what are the region restrictions", "what are the regional restrictions",
        "which regions are supported",
    )),
}
_DETAIL_LABELS = {
    "description": ("Описание товара", "Product description"),
    "activation": ("Инструкция по активации", "Activation instructions"),
    "warranty": ("Условия гарантии", "Warranty terms"),
    "region": ("Региональные ограничения", "Region restrictions"),
}


def _preview_details(product: Product, normalized: str, language: str) -> ProductFaqPreview | None:
    question = normalized.removesuffix("?").strip()
    for topic, questions in _DETAIL_QUESTIONS.items():
        if question not in questions:
            continue
        details = product.buyer_details
        value = getattr(details, f"{topic}_{language}") if details is not None else None
        if value is None:
            return ProductFaqPreview(None, True, "no_unique_catalog_answer")
        label = _DETAIL_LABELS[topic][language == "en"]
        return ProductFaqPreview(f"{label}: {value}", False, "catalog_buyer_details")
    return None


_UNVERIFIED_STOCK_TERMS = ("налич", "остат", "доступ", "в наличии", "stock")
_UNVERIFIED_TOPIC_TERMS = (
    "гарант", "warranty", "guarantee", "описан", "description",
    "скид", "discount", "комисс", "commission", "доплат", "налог", "tax",
    "евр", "euro", "eur", "доллар", "dollar", "usd", "тенге", "kzt", "лари", "gel",
    "регион", "region", "росси", "russia", "стране", "country",
    "срок", "длит", "duration", "how long", "активац", "activation",
    "совместим", "compatib",
    "цифров", "digital", "ключ", "формат", "format", "состав", "входит",
    "edition", "издани", "bundle", "набор", "included",
)
_UNVERIFIED_EXACT_TERMS = ("key", "dlc")
_UNVERIFIED_CONTEXT_TERMS = (
    "зависит", "зависеть", "влияет", "услови", "почему", "основан",
    "depend", "based on", "why", "recommend", "alternative", "лучше",
    "продавц", "seller", "отзыв", "review",
)
MAX_FAQ_QUESTION_LENGTH = 1000
_COMPOUND_QUESTION_RE = re.compile(
    r"(?<!\w)(?:и|или|либо|но|также|плюс|and|or|but|also)(?!\w)"
)


def _contains_word_prefix(text: str, term: str) -> bool:
    """Match a phrase at a word boundary while allowing inflected suffixes."""
    return re.search(rf"(?<!\w){re.escape(term)}", text) is not None


def preview_product_faq(product: Product, question: str, language: str = "ru") -> ProductFaqPreview:
    """Return a source-grounded draft, or require operator review.

    Catalog quantity is intentionally not treated as confirmed marketplace stock.
    This function never sends a message or performs a business operation.
    """
    if not isinstance(product, Product):
        raise ValueError("product must be a validated catalog product")
    if language not in ("ru", "en"):
        raise ValueError("unsupported answer language")
    if not isinstance(question, str) or not question.strip():
        raise ValueError("question must be a non-empty string")
    if len(question) > MAX_FAQ_QUESTION_LENGTH:
        return ProductFaqPreview(None, True, "question_too_long")

    normalized = " ".join(question.casefold().split())
    detail_preview = _preview_details(product, normalized, language)
    if detail_preview is not None:
        return detail_preview
    if any(_contains_word_prefix(normalized, term) for term in _UNVERIFIED_STOCK_TERMS):
        return ProductFaqPreview(None, True, "marketplace_stock_not_verified")
    if any(_contains_word_prefix(normalized, term) for term in _UNVERIFIED_TOPIC_TERMS):
        return ProductFaqPreview(None, True, "no_unique_catalog_answer")
    if any(re.search(rf"(?<!\w){re.escape(term)}(?!\w)", normalized) for term in _UNVERIFIED_EXACT_TERMS):
        return ProductFaqPreview(None, True, "no_unique_catalog_answer")
    if any(_contains_word_prefix(normalized, term) for term in _UNVERIFIED_CONTEXT_TERMS):
        return ProductFaqPreview(None, True, "no_unique_catalog_answer")
    if normalized.count("?") > 1 or any(mark in normalized for mark in (",", ";")) or _COMPOUND_QUESTION_RE.search(normalized):
        return ProductFaqPreview(None, True, "no_unique_catalog_answer")

    specific_delivery_terms = (
        "выдач", "достав", "получить товар", "получить заказ",
        "получение товара", "получение заказа", "delivery",
    )
    if (
        _contains_word_prefix(normalized, "получ")
        and not any(_contains_word_prefix(normalized, term) for term in specific_delivery_terms)
    ):
        return ProductFaqPreview(None, True, "no_unique_catalog_answer")

    intents = [
        intent
        for intent, terms in _INTENTS.items()
        if any(_contains_word_prefix(normalized, term) for term in terms)
    ]
    if len(intents) != 1:
        return ProductFaqPreview(None, True, "no_unique_catalog_answer")

    intent = intents[0]
    if language == "en":
        if intent == "price":
            answer = f"The local catalog lists the price as {product.sale_price} {product.currency}."
        elif intent == "delivery":
            answer = f"The local catalog lists the delivery method as: {product.delivery_method}."
        else:
            answer = f"The local catalog lists: {product.name} (category: {product.category})."
        return ProductFaqPreview(answer, False, "catalog_field")
    if intent == "price":
        answer = f"В локальном каталоге указана цена: {product.sale_price} {product.currency}."
    elif intent == "delivery":
        answer = f"В локальном каталоге указан способ выдачи: {product.delivery_method}."
    else:
        answer = f"В локальном каталоге указано: {product.name} (категория: {product.category})."
    return ProductFaqPreview(answer, False, "catalog_field")
