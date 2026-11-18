from order_parser import detect_order_sets_and_quantity


def test_set1_and_set5_labels_are_recognized():
    assert detect_order_sets_and_quantity("SET1") == (1, 1)
    assert detect_order_sets_and_quantity("SET5") == (5, 1)
    assert detect_order_sets_and_quantity("SET 1") == (1, 1)
    assert detect_order_sets_and_quantity("SET 5") == (5, 1)


def test_set_label_quantity_is_preserved():
    assert detect_order_sets_and_quantity("SET1 x 2") == (1, 2)
    assert detect_order_sets_and_quantity("SET5 x 10") == (5, 10)


def test_legacy_russian_and_xp_formats_still_work():
    assert detect_order_sets_and_quantity("1 сет карточек Steam") == (1, 1)
    assert detect_order_sets_and_quantity("5 сетов карточек Steam") == (5, 1)
    assert detect_order_sets_and_quantity("25 карт Steam") == (5, 1)
    assert detect_order_sets_and_quantity("100 XP") == (1, 1)
    assert detect_order_sets_and_quantity("500 XP") == (5, 1)


def test_set_prefix_does_not_match_other_numbers():
    assert detect_order_sets_and_quantity("SET10") == (None, 1)
    assert detect_order_sets_and_quantity("SET50") == (None, 1)


from order_parser import is_paid_order_notification


def test_unambiguous_payment_confirmation_is_accepted():
    assert is_paid_order_notification("Заказ успешно оплачен")
    assert is_paid_order_notification("Покупатель Иван оплатил заказ")
    assert is_paid_order_notification("Buyer Alex paid for order")


def test_payment_pending_notification_is_not_treated_as_paid():
    assert not is_paid_order_notification("Ожидается оплата заказа #123456")
    assert not is_paid_order_notification("Покупатель ожидает подтверждения оплаты")


def test_request_to_transfer_or_deliver_product_is_not_payment_confirmation():
    assert not is_paid_order_notification("Переведите товар покупателю")
    assert not is_paid_order_notification("Пожалуйста, передайте товар")
    assert not is_paid_order_notification("Товар нужно отправить покупателю")


def test_ambiguous_payment_message_is_not_treated_as_paid():
    assert not is_paid_order_notification("Уточните, прошла ли оплата по заказу #123456")


def test_payment_related_words_without_confirmation_are_not_treated_as_paid():
    assert not is_paid_order_notification(
        "Оплата не прошла; товар будет передан после поступления средств"
    )
    assert not is_paid_order_notification("Оплата будет выполнена позже")


def test_payment_confirmation_with_transfer_instruction_still_matches():
    assert is_paid_order_notification("Оплата получена, переведите товар покупателю")


def test_order_creation_and_failed_payment_are_not_treated_as_paid():
    assert not is_paid_order_notification("Покупатель Иван создал заказ")
    assert not is_paid_order_notification("Оплата не прошла")


def test_negated_payment_wording_is_never_payment_confirmation():
    unpaid_texts = (
        "Buyer Alex has not paid for order #ABCD1234",
        "Buyer Alex hasn't paid for order #ABCD1234",
        "Buyer Alex did not pay for order #ABCD1234",
        "Payment was not received for order #ABCD1234",
        "Order #ABCD1234 is unpaid",
        "Покупатель Иван не полностью оплатил заказ #ABCD1234",
        "Покупатель Иван ещё не оплатил заказ #ABCD1234",
        "Заказ #ABCD1234 не был оплачен",
        "Оплата ещё не получена",
    )
    for text in unpaid_texts:
        assert not is_paid_order_notification(text), text


def test_negation_hardening_keeps_real_payment_confirmations():
    assert is_paid_order_notification("Buyer Alex has paid for order #ABCD1234")
    assert is_paid_order_notification("Payment was successful for order #ABCD1234")
    assert is_paid_order_notification("Покупатель Иван оплатил заказ #ABCD1234")
    assert is_paid_order_notification("Оплата получена, не задерживайте передачу товара")


def test_quantity_is_capped_to_supported_limit():
    assert detect_order_sets_and_quantity("SET1 quantity: 999") == (1, 100)
