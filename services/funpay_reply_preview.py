"""Предпросмотр утверждённого ответа на последнее сообщение покупателя FunPay."""
from __future__ import annotations

import unicodedata

from buyer_consultant import BuyerKnowledge, preview_buyer_answer, suggest_buyer_answer


def _identifier(value: object) -> bool:
    return (
        isinstance(value, str) and 1 <= len(value) <= 15 and value.isascii()
        and value.isdigit() and not value.startswith("0")
    )


def _text(value: object, limit: int) -> bool:
    return (
        isinstance(value, str) and len(value) <= limit
        and not any(unicodedata.category(char) == "Cc" and char not in "\n\t" for char in value)
    )


def preview_funpay_reply(
    chat: dict, knowledge: BuyerKnowledge, product_id: str, language: str = "ru", *, provider=None,
) -> dict:
    """Вернуть черновик только для последнего покупательского сообщения.

    Снимок должен быть получен из проверенного читателя FunPay. Числовые ID
    сообщений возрастают в порядке времени. Сервис не отправляет сообщения.
    """
    if (
        not isinstance(knowledge, BuyerKnowledge) or language not in ("ru", "en")
        or not _text(product_id, 256) or not product_id.strip() or product_id != product_id.strip()
    ):
        raise ValueError("Некорректная база, товар или язык предпросмотра.")

    def result(state, message_id=None, answer=None):
        return {
            "состояние": state, "сообщение_id": message_id, "ответ": answer,
            "требуется_оператор": answer is None,
        }

    if (
        not isinstance(chat, dict) or set(chat) != {"чат_id", "сообщения"}
        or not _identifier(chat["чат_id"])
        or not isinstance(chat["сообщения"], (list, tuple)) or len(chat["сообщения"]) > 24
    ):
        return result("некорректная переписка")
    previous = 0
    last = None
    for message in chat["сообщения"]:
        if (
            not isinstance(message, dict)
            or set(message) != {"сообщение_id", "отправитель", "текст", "дата"}
            or not _identifier(message["сообщение_id"])
            or not _text(message["отправитель"], 128) or not message["отправитель"].strip()
            or not _text(message["текст"], 2000) or not _text(message["дата"], 64)
        ):
            return result("некорректная переписка")
        identity = int(message["сообщение_id"])
        if identity <= previous:
            return result("некорректная переписка")
        previous, last = identity, message
    if last is None or last["отправитель"] not in ("Покупатель", "ДЕМО: Покупатель"):
        return result("нет сообщения покупателя")
    message_id, question = last["сообщение_id"], last["текст"]
    if not question.strip() or len(question) > 1000:
        return result("нет утверждённого ответа", message_id)
    answer = (suggest_buyer_answer(knowledge, product_id, question, language, provider)
              if provider is not None else preview_buyer_answer(knowledge, product_id, question, language))
    if answer.handoff_required:
        state = "неоднозначный ответ" if answer.reason == "ambiguous" else "нет утверждённого ответа"
        return result(state, message_id)
    return result("готово", message_id, answer.answer)
