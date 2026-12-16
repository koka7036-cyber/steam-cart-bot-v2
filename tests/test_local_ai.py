import json

import pytest

from buyer_consultant import BuyerKnowledge, suggest_buyer_answer
from local_ai import LocalOllamaProvider, local_provider_from_environment


def test_provider_is_opt_in_and_rejects_cloud(monkeypatch):
    monkeypatch.delenv("STEAM_CART_LOCAL_AI_MODEL", raising=False)
    assert local_provider_from_environment() is None
    monkeypatch.setenv("STEAM_CART_LOCAL_AI_MODEL", "model:cloud")
    with pytest.raises(ValueError):
        local_provider_from_environment()


def test_ollama_structured_selection_and_remote_model_rejection(monkeypatch):
    provider = LocalOllamaProvider("local-model:latest")
    calls = []
    def post(path, payload):
        calls.append((path, payload))
        return {} if path == "/api/show" else {"done": True, "response": '{"id":"a"}'}
    monkeypatch.setattr(provider, "_post", post)
    assert provider.select("buyer", "вопрос", (("a", "вариант"),)) == "a"
    assert [path for path, _ in calls] == ["/api/show", "/api/generate"]
    assert calls[1][1]["stream"] is False
    assert calls[1][1]["format"]["properties"]["id"]["enum"] == ["a", ""]
    monkeypatch.setattr(provider, "_post", lambda *_: {"remote_host": "cloud"})
    with pytest.raises(ValueError):
        provider.select("buyer", "вопрос", (("a", "вариант"),))


def test_semantic_buyer_selection_is_scoped_and_never_generates_facts():
    knowledge = BuyerKnowledge({"version": 1, "entries": [{
        "id": "delivery", "product_id": "p1", "approved": True,
        "questions": {"ru": ["Как получить товар?"]}, "answers": {"ru": "Утверждённый ответ"},
    }]}, ["p1", "p2"])
    class Provider:
        def select(self, task, question, choices):
            assert task == "buyer" and choices == (("delivery", "как получить товар"),)
            return "delivery"
    assert suggest_buyer_answer(knowledge, "p1", "Как доставят?", "ru", Provider()).answer == "Утверждённый ответ"
    assert suggest_buyer_answer(knowledge, "p2", "Как доставят?", "ru", Provider()).handoff_required
    assert suggest_buyer_answer(knowledge, "p1", "Как доставят?", "ru", None).handoff_required
