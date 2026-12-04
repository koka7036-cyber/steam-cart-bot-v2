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


from order_parser import is_funpay_completion_notification, is_paid_order_notification


def test_only_explicit_payment_confirmation_is_accepted():
    assert is_paid_order_notification("Покупатель Иван оплатил заказ")
    assert is_paid_order_notification("Buyer Alex paid for order")
    assert not is_paid_order_notification("Покупатель Иван создал заказ")
    assert not is_paid_order_notification("Оплата не прошла")
    assert not is_paid_order_notification("Переведите товар покупателю: 5 сетов Steam")


def test_quantity_over_supported_limit_is_preserved_for_manual_review():
    assert detect_order_sets_and_quantity("SET1 quantity: 999") == (1, 999)
    assert detect_order_sets_and_quantity("SET5 quantity: 1000") == (5, 1000)


def test_zero_or_unbounded_quantity_is_not_guessed_as_one():
    assert detect_order_sets_and_quantity("SET1 quantity: 0") == (1, None)
    assert detect_order_sets_and_quantity("SET1 quantity: 1000000000") == (1, None)
    assert detect_order_sets_and_quantity("SET1 quantity: 1,000") == (1, None)
    assert detect_order_sets_and_quantity("SET1 quantity: 1 000") == (1, None)


def test_funpay_completion_requires_authenticated_order_confirmation():
    assert is_funpay_completion_notification(
        "FunPay оповещение Покупатель Koka20111 подтвердил успешное выполнение заказа #GYUT3FDY"
    )
    assert not is_funpay_completion_notification(
        "Покупатель Koka20111 подтвердил создание заказа #GYUT3FDY"
    )
    assert not is_funpay_completion_notification(
        "Продавец вернул деньги покупателю по заказу #GYUT3FDY"
    )
