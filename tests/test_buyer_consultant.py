import json

import pytest

from buyer_consultant import BuyerKnowledge, preview_buyer_answer


def document():
    return {"version": 1, "entries": [{
        "id": "delivery", "product_id": "p1", "approved": True,
        "questions": {"ru": ["Как получить товар?"], "en": ["How do I receive the item?"]},
        "answers": {"ru": "Доставка описана оператором.", "en": "Delivery is described by the operator."},
    }]}


def test_inactive_catalog_product_cannot_be_suggested_even_by_untrusted_selector():
    from buyer_consultant import recommend_catalog_product
    from product_model import Product

    hidden = Product("off", "Игры", "Скрытый ключ", "local", "id1", 1, 2, "RUB",
                     30, "manual", "low", catalog_active=False)
    visible = Product("on", "Игры", "Обычный ключ", "local", "id2", 1, 2, "RUB",
                      0, "manual", "low", catalog_active=True)
    requests = []

    class Selector:
        def select(self, kind, question, choices):
            requests.append([key for key, _ in choices])
            return "off"

    assert recommend_catalog_product([hidden, visible], "Ключ", Selector()) is None
    assert recommend_catalog_product([hidden], "Ключ", Selector()) is None
    assert requests == [["on"]]


def test_approved_answers_are_product_and_language_scoped():
    kb = BuyerKnowledge(document(), ["p1", "p2"])
    result = preview_buyer_answer(kb, "p1", "  КАК   получить товар? ")
    assert result.answer == "Доставка описана оператором." and not result.handoff_required
    assert preview_buyer_answer(kb, "p1", "How do I receive the item?", "en").answer.startswith("Delivery")
    assert preview_buyer_answer(kb, "p2", "Как получить товар?").handoff_required
    assert preview_buyer_answer(kb, "p1", "Как получить товар и когда?").handoff_required


def test_ambiguous_and_untrusted_selector_fail_closed():
    doc = document()
    kb = BuyerKnowledge(doc, ["p1"])
    assert preview_buyer_answer(kb, "p1", "Как получить товар?", selector=lambda *_: "invented").handoff_required
    def failure(*_):
        raise RuntimeError("unavailable")
    assert preview_buyer_answer(kb, "p1", "Как получить товар?", selector=failure).handoff_required
    doc["entries"].append({**doc["entries"][0], "id": "duplicate"})
    kb = BuyerKnowledge(doc, ["p1"])
    result = preview_buyer_answer(kb, "p1", "Как получить товар?")
    assert result.answer is None and result.reason == "ambiguous"


@pytest.mark.parametrize("change", [
    lambda entry: entry.update(approved=False),
    lambda entry: entry.update(product_id="missing"),
    lambda entry: entry.update(answers={"ru": "Ответ"}),
    lambda entry: entry.update(questions={"ru": []}),
    lambda entry: entry.update(answers={"ru": "x" * 1001, "en": "ok"}),
])
def test_invalid_knowledge_rejected(change):
    doc = document()
    change(doc["entries"][0])
    with pytest.raises(ValueError):
        BuyerKnowledge(doc, ["p1"])


def test_file_limits_and_duplicate_keys(tmp_path):
    path = tmp_path / "faq.json"
    path.write_text(json.dumps(document(), ensure_ascii=False), encoding="utf-8")
    assert BuyerKnowledge.from_file(path, ["p1"]).entries
    path.write_text('{"version":1,"version":1,"entries":[]}', encoding="utf-8")
    with pytest.raises(ValueError):
        BuyerKnowledge.from_file(path, ["p1"])
    path.write_bytes(b" " * (1024 * 1024 + 1))
    with pytest.raises(ValueError):
        BuyerKnowledge.from_file(path, ["p1"])


def test_catalog_selection_uses_bounded_buyer_details():
    from buyer_consultant import recommend_catalog_product
    from product_model import BuyerDetails, Product

    product = Product("p", "Keys", "Game", "local", "src", 1, 2, "RUB", 0, "key", "low",
                      buyer_details=BuyerDetails(description_ru="Две игры" + "x" * 1900, region_en="EU"))
    class Selector:
        def select(self, kind, question, choices):
            assert kind == "catalog"
            assert len(choices[0][1]) <= 2048
            assert "Две игры" in choices[0][1] and "region_en: EU" in choices[0][1]
            return "p"

    assert recommend_catalog_product([product], "Две игры", Selector()) == product
