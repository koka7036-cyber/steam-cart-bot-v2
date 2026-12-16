from decimal import Decimal

import pytest

from product_faq import preview_product_faq
from product_model import Product


@pytest.fixture
def product():
    return Product(
        "cards-1", "cards", "Steam Card Set", "private-source", "secret-source-id",
        Decimal("17"), Decimal("25"), "RUB", 99, "manual operator delivery", "low",
    )


def test_price_preview_uses_only_catalog_sale_price_and_currency(product):
    result = preview_product_faq(product, "Сколько стоит товар?")

    assert result.answer == "В локальном каталоге указана цена: 25 RUB."
    assert result.reason == "catalog_field"
    assert not result.handoff_required
    assert "17" not in result.answer
    assert "private-source" not in result.answer


def test_delivery_preview_uses_only_saved_delivery_method(product):
    result = preview_product_faq(product, "Как получить товар?")

    assert result.answer == "В локальном каталоге указан способ выдачи: manual operator delivery."
    assert not result.handoff_required


def test_identity_preview_uses_saved_name_and_category(product):
    result = preview_product_faq(product, "Что за товар?")

    assert result.answer == "В локальном каталоге указано: Steam Card Set (категория: cards)."
    assert "private-source" not in result.answer


@pytest.mark.parametrize(("question", "expected"), (
    ("How much does it cost?", "The local catalog lists the price as 25 RUB."),
    ("How do I receive the item?", "The local catalog lists the delivery method as: manual operator delivery."),
    ("What is the product name?", "The local catalog lists: Steam Card Set (category: cards)."),
    ("Сколько стоит товар?", "The local catalog lists the price as 25 RUB."),
))
def test_english_catalog_drafts_preserve_saved_facts(product, question, expected):
    result = preview_product_faq(product, question, "en")
    assert result.answer == expected
    assert not result.handoff_required


@pytest.mark.parametrize("question", ("Is it in stock?", "What is the price with warranty?", "How much does it cost and is it available?"))
def test_english_drafts_still_require_operator_for_unverified_facts(product, question):
    result = preview_product_faq(product, question, "en")
    assert result.answer is None and result.handoff_required


def test_unsupported_catalog_answer_language_is_rejected(product):
    with pytest.raises(ValueError, match="language"):
        preview_product_faq(product, "Цена?", "de")


@pytest.mark.parametrize("question", ("Есть в наличии?", "Какой остаток?", "Доступен ли товар?"))
def test_stock_questions_require_operator_because_catalog_quantity_is_not_marketplace_stock(product, question):
    result = preview_product_faq(product, question)

    assert result.answer is None
    assert result.handoff_required
    assert result.reason == "marketplace_stock_not_verified"


@pytest.mark.parametrize(
    "question",
    ("Есть скидка?", "Как получить скидку?", "Сколько стоит и как получить?", ""),
)
def test_unknown_or_multi_intent_questions_require_operator(product, question):
    if not question:
        with pytest.raises(ValueError, match="non-empty"):
            preview_product_faq(product, question)
        return

    result = preview_product_faq(product, question)

    assert result.answer is None
    assert result.handoff_required
    assert result.reason == "no_unique_catalog_answer"


@pytest.mark.parametrize(
    "question",
    (
        "Сколько стоит и есть ли гарантия?",
        "Как получить товар и работает ли в России?",
        "Что за товар и какой срок действия?",
        "What is the price and is there a warranty?",
    ),
)
def test_supported_intent_with_an_unsupported_compound_clause_requires_operator(product, question):
    result = preview_product_faq(product, question)

    assert result.answer is None
    assert result.handoff_required
    assert result.reason == "no_unique_catalog_answer"


@pytest.mark.parametrize(
    "question",
    (
        "Сколько стоит гарантия?",
        "What is the price with warranty?",
        "Как получить товар с гарантией?",
    ),
)
def test_supported_intent_does_not_hide_implicit_unverified_warranty_topic(product, question):
    result = preview_product_faq(product, question)

    assert result.answer is None
    assert result.handoff_required
    assert result.reason == "no_unique_catalog_answer"


@pytest.mark.parametrize(
    "question",
    (
        "Сколько стоит со скидкой?",
        "What is the price with commission?",
        "Сколько стоит в евро?",
        "Как получить товар в России?",
        "Сколько длится выдача?",
        "Как получить товар после активации?",
        "Совместим ли товар с Xbox и сколько стоит?",
    ),
)
def test_supported_intent_with_unverified_terms_requires_operator(product, question):
    result = preview_product_faq(product, question)

    assert result.answer is None
    assert result.handoff_required
    assert result.reason == "no_unique_catalog_answer"


@pytest.mark.parametrize("question", ("Помоги оценить дизайн", "Расскажи о сценарии игры"))
def test_word_fragments_inside_other_words_do_not_trigger_catalog_answers(product, question):
    result = preview_product_faq(product, question)

    assert result.answer is None
    assert result.handoff_required
    assert result.reason == "no_unique_catalog_answer"

@pytest.mark.parametrize(
    "question",
    (
        "Это цифровой ключ?",
        "Какой формат товара?",
        "Что входит в набор?",
        "Это полное издание или DLC?",
        "Is this a digital key?",
        "What is included in the bundle?",
    ),
)
def test_product_identity_does_not_claim_unverified_format_or_contents(product, question):
    result = preview_product_faq(product, question)

    assert result.answer is None
    assert result.handoff_required
    assert result.reason == "no_unique_catalog_answer"

@pytest.mark.parametrize(
    "question",
    (
        "Сколько стоит цифровой ключ?",
        "Что за товар, это DLC?",
        "What is the price for this edition?",
        "What is included and how much does it cost?",
    ),
)
def test_supported_intent_does_not_hide_unverified_format_or_contents(product, question):
    result = preview_product_faq(product, question)

    assert result.answer is None
    assert result.handoff_required
    assert result.reason == "no_unique_catalog_answer"

@pytest.mark.parametrize("term", ("key", "DLC"))
def test_unverified_short_format_terms_require_operator(product, term):
    result = preview_product_faq(product, f"What is the price of the {term}?")

    assert result.answer is None
    assert result.handoff_required
    assert result.reason == "no_unique_catalog_answer"


@pytest.mark.parametrize("term", ("keyboard", "keynote"))
def test_unverified_short_format_filter_does_not_match_larger_words(product, term):
    result = preview_product_faq(product, f"What is the price of the {term}?")

    assert result.answer == "В локальном каталоге указана цена: 25 RUB."
    assert not result.handoff_required


def test_oversized_faq_question_requires_operator_without_processing_text(product):
    result = preview_product_faq(product, "цена " + ("A" * 1000))

    assert result.answer is None
    assert result.handoff_required
    assert result.reason == "question_too_long"

@pytest.mark.parametrize(
    "question",
    (
        "Почему товар лучше?",
        "Can you recommend an alternative?",
        "Цена зависит от чего?",
        "Что думаешь о продавце?",
        "?" * 20,
    ),
)
def test_unknown_or_ambiguous_questions_never_get_a_catalog_answer(product, question):
    result = preview_product_faq(product, question)

    assert result.answer is None
    assert result.handoff_required
    assert result.reason == "no_unique_catalog_answer"
