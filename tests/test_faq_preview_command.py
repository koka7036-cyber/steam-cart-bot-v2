from decimal import Decimal
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402
from product_model import Product


def _message(text="/faq_preview cards-1 Сколько стоит?"):
    return SimpleNamespace(
        chat=SimpleNamespace(id=42, type="private"),
        from_user=SimpleNamespace(id=42),
        text=text,
        message_id=1,
    )


def _product():
    return Product(
        "cards-1", "cards", "Steam Cards", "local", "source-1",
        Decimal("17"), Decimal("25"), "RUB", 99, "manual", "low",
    )


def _prepare(monkeypatch):
    outputs = []
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: None)
    monkeypatch.setattr(bot.bot, "send_message", lambda _chat, text, **_kwargs: outputs.append(str(text)))
    return outputs


def test_faq_preview_is_admin_only_and_never_mutates_catalog_or_sends_to_customer(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (_product(),))
    forbidden = lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("FAQ preview must remain read-only"))
    monkeypatch.setattr(bot, "save_catalog", forbidden)
    monkeypatch.setattr(bot, "save_json", forbidden)
    monkeypatch.setattr(bot, "send_trade_offer", forbidden)

    bot.faq_preview_cmd(_message())

    assert "Черновик FAQ — не отправлен покупателю" in outputs[-1]
    assert "25 RUB" in outputs[-1]
    assert "локального каталога" in outputs[-1]
    assert "17" not in outputs[-1]


def test_faq_preview_requires_private_admin_before_loading_catalog(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (_ for _ in ()).throw(AssertionError("must not load")))
    message = _message()
    message.chat = SimpleNamespace(id=99, type="group")
    message.from_user = SimpleNamespace(id=99)

    bot.faq_preview_cmd(message)

    assert outputs == []


def test_faq_preview_routes_unverified_stock_to_operator(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (_product(),))

    bot.faq_preview_cmd(_message("/faq_preview cards-1 Есть в наличии?"))

    assert "операторская проверка" in outputs[-1]
    assert "Остаток площадки не подтверждается" in outputs[-1]
    assert "25 RUB" not in outputs[-1]
    assert "не отправлено" in outputs[-1]


def test_faq_preview_fails_closed_on_corrupt_catalog(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (_ for _ in ()).throw(ValueError("synthetic corrupt catalog")))

    bot.faq_preview_cmd(_message())

    assert "заблокирован" in outputs[-1]
    assert "synthetic corrupt catalog" not in outputs[-1]


def test_faq_preview_rejects_unknown_product_and_bad_arguments_without_external_effects(monkeypatch):
    outputs = _prepare(monkeypatch)
    calls = []
    monkeypatch.setattr(bot, "load_catalog", lambda _path: calls.append(_path) or (_product(),))

    bot.faq_preview_cmd(_message("/faq_preview missing Что за товар?"))
    assert "ID не найден" in outputs[-1]
    assert len(calls) == 1

    bot.faq_preview_cmd(_message("/faq_preview"))
    assert "Формат:" in outputs[-1]
    assert len(calls) == 1


def test_faq_preview_html_escapes_catalog_values(monkeypatch):
    outputs = _prepare(monkeypatch)
    product = Product("<id>", "cards", "<Steam Cards>", "local", "source", 17, 25, "RUB", 1, "manual", "low")
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (product,))

    bot.faq_preview_cmd(_message("/faq_preview <id> Что за товар?"))

    assert "&lt;id&gt;" in outputs[-1]
    assert "&lt;Steam Cards&gt;" in outputs[-1]
    assert "<Steam Cards>" not in outputs[-1]


def test_faq_preview_rejects_oversized_question_without_echoing_it(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (_product(),))

    bot.faq_preview_cmd(_message("/faq_preview cards-1 " + ("цена " + "x" * 1000)))

    assert len(outputs) == 1
    assert "операторская проверка" in outputs[0]
    assert "Вопрос слишком длинный" in outputs[0]
    assert "x" * 50 not in outputs[0]
    assert len(outputs[0]) < 500


def test_faq_preview_fails_closed_on_unexpected_preview_error(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (_product(),))

    def fail_preview(*_args, **_kwargs):
        raise RuntimeError("synthetic private failure detail")

    monkeypatch.setattr(bot, "preview_product_faq", fail_preview)
    bot.faq_preview_cmd(_message())

    assert len(outputs) == 1
    assert "FAQ preview заблокирован" in outputs[0]
    assert "synthetic private failure detail" not in outputs[0]
