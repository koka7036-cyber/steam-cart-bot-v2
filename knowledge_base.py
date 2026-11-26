"""Deterministic knowledge-base query with explicit provenance and no assumptions."""
from __future__ import annotations
from dataclasses import dataclass

@dataclass(frozen=True)
class KnowledgeEntry:
    topic: str
    content: str
    source: str

@dataclass(frozen=True)
class KnowledgeAnswer:
    found: bool
    answer: str
    source: str

class KnowledgeBase:
    def __init__(self, entries: tuple[KnowledgeEntry, ...]) -> None:
        if not isinstance(entries, tuple) or not all(isinstance(e, KnowledgeEntry) for e in entries): raise ValueError("invalid entries")
        if len({e.topic for e in entries}) != len(entries): raise ValueError("duplicate topic")
        self._entries = {e.topic: e for e in entries}
    def query(self, topic: str) -> KnowledgeAnswer:
        if not isinstance(topic, str) or not topic.strip(): raise ValueError("topic is required")
        entry = self._entries.get(topic.strip())
        if entry is None: return KnowledgeAnswer(False, "Данных недостаточно; обратиться к оператору.", "")
        return KnowledgeAnswer(True, entry.content, entry.source)
