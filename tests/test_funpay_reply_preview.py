"""Проверки предпросмотра FunPay без сетевых обращений."""
from copy import deepcopy

import pytest

from buyer_consultant import BuyerKnowledge
from services.funpay_reply_preview import preview_funpay_reply


def knowledge(duplicate=False):
    entry = {
        "id": "faq1", "product_id": "p1", "approved": True,
        "questions": {"ru": ["Как получить товар?"], "en": ["How do I receive the item?"]},
        "answers": {"ru": "Утверждённая инструкция.", "en": "Approved instructions."},
    }
    entries = [entry]
    if duplicate:
        entries.append({**entry, "id": "faq2"})
    return BuyerKnowledge({"version": 1, "entries": entries}, ["p1", "p2"])


def message(identity="1", sender="Покупатель", text="Как получить товар?"):
    return {"сообщение_id": identity, "отправитель": sender, "текст": text, "дата": ""}


def chat(*messages):
    return {"чат_id": "123456789", "сообщения": list(messages)}


def test_only_approved_product_and_language_answer_is_returned():
    kb = knowledge()
    snapshot = chat(message("9", "Продавец", "Здравствуйте"), message("10"))
    original = deepcopy(snapshot)
    assert preview_funpay_reply(snapshot, kb, "p1") == {
        "состояние": "готово", "сообщение_id": "10", "ответ": "Утверждённая инструкция.",
        "требуется_оператор": False,
    }
    assert snapshot == original
    assert preview_funpay_reply(snapshot, kb, "p2")["требуется_оператор"]
    assert preview_funpay_reply(snapshot, kb, "p1", "en")["требуется_оператор"]
    english = chat(message("1", text="How do I receive the item?"))
    assert preview_funpay_reply(english, kb, "p1", "en")["ответ"] == "Approved instructions."


@pytest.mark.parametrize("sender", ["Продавец", "Системное событие", "Неизвестный отправитель",
                                     "ДЕМО: Магазин", "Другой"])
def test_does_not_replay_older_buyer_after_other_sender(sender):
    result = preview_funpay_reply(chat(message("1"), message("2", sender)), knowledge(), "p1")
    assert result == {
        "состояние": "нет сообщения покупателя", "сообщение_id": None,
        "ответ": None, "требуется_оператор": True,
    }


def test_demo_buyer_and_unknown_or_ambiguous_faq():
    assert preview_funpay_reply(chat(message(sender="ДЕМО: Покупатель")), knowledge(), "p1")["состояние"] == "готово"
    unknown = preview_funpay_reply(chat(message(text="Другой вопрос")), knowledge(), "p1")
    assert unknown["состояние"] == "нет утверждённого ответа" and unknown["сообщение_id"] == "1"
    ambiguous = preview_funpay_reply(chat(message()), knowledge(True), "p1")
    assert ambiguous["состояние"] == "неоднозначный ответ" and ambiguous["ответ"] is None
    assert preview_funpay_reply(chat(), knowledge(), "p1")["состояние"] == "нет сообщения покупателя"


@pytest.mark.parametrize("snapshot", [
    None, {}, {"чат_id": "0", "сообщения": []}, {"чат_id": "1", "сообщения": "invalid"},
    chat(message("1"), message("1")), chat(message("10"), message("9")),
    chat(message("01")), chat(message("abc")), chat(message("１")),
    chat(message(text="x" * 2001)), chat(message(sender="")),
    chat({**message(), "extra": "value"}), chat(message(text="\x00")), chat(message(text="\r")), chat(message(text="\x7f")), chat(message(text="\x85")),
])
def test_invalid_snapshot_fails_closed(snapshot):
    result = preview_funpay_reply(snapshot, knowledge(), "p1")
    assert result["состояние"] == "некорректная переписка"
    assert result["ответ"] is None and result["требуется_оператор"]


def test_long_question_does_not_reach_faq():
    result = preview_funpay_reply(chat(message(text="x" * 1001)), knowledge(), "p1")
    assert result["состояние"] == "нет утверждённого ответа" and result["ответ"] is None


@pytest.mark.parametrize("product,language", [("", "ru"), (" p1", "ru"), ("p1", "de"), (None, "ru")])
def test_invalid_request_rejected(product, language):
    with pytest.raises(ValueError):
        preview_funpay_reply(chat(message()), knowledge(), product, language)


def test_invalid_knowledge_rejected():
    with pytest.raises(ValueError):
        preview_funpay_reply(chat(message()), None, "p1")

def test_model_selects_only_approved_answer_after_chat_validation():
    class Model:
        calls = []

        def select(self, task, question, choices):
            self.calls.append((task, question, choices))
            return choices[0][0]

    model = Model()
    kb = knowledge()
    snapshot = chat(message(text="Где получить покупку?"))
    assert preview_funpay_reply(snapshot, kb, "p1")["ответ"] is None
    result = preview_funpay_reply(snapshot, kb, "p1", provider=model)
    assert result["ответ"] == "Утверждённая инструкция."
    assert model.calls[0][:2] == ("buyer", "Где получить покупку?")
    assert len(model.calls[0][2]) == 1
    assert preview_funpay_reply(chat(message(sender="Продавец")), kb, "p1", provider=model)["ответ"] is None
    assert len(model.calls) == 1
    assert preview_funpay_reply(snapshot, kb, "p2", provider=model)["ответ"] is None
    assert len(model.calls) == 1


def test_model_failure_never_returns_unverified_text():
    class FailedModel:
        def select(self, *args):
            raise TimeoutError()

    result = preview_funpay_reply(chat(message()), knowledge(), "p1", provider=FailedModel())
    assert result["ответ"] is None and result["требуется_оператор"]
