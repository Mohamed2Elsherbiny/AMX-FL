"""Configurable deterministic retrieval scoring strategies."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod

from amxfl.knowledge.models import KnowledgeDocument, RetrievalQuery

DEFAULT_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "what",
        "which",
        "with",
    }
)


class RetrievalStrategy(ABC):
    """Scores a candidate document against a query in [0, 1]."""

    name: str
    version: str

    @abstractmethod
    def score(self, query: RetrievalQuery, document: KnowledgeDocument) -> float:
        """Return a relevance score between 0 and 1."""


class TokenOverlapStrategy(RetrievalStrategy):
    """Query-coverage lexical overlap with configurable preprocessing."""

    name = "token_overlap"
    version = "1.0.0"

    def __init__(
        self,
        *,
        stopwords: frozenset[str] = DEFAULT_STOPWORDS,
        min_token_length: int = 2,
    ) -> None:
        if min_token_length < 1:
            raise ValueError("min_token_length must be >= 1")
        self._stopwords = stopwords
        self._min_token_length = min_token_length

    def _tokens(self, text: str) -> set[str]:
        tokens = re.findall(r"[a-z0-9]+", text.lower())
        return {
            token
            for token in tokens
            if len(token) >= self._min_token_length and token not in self._stopwords
        }

    def score(self, query: RetrievalQuery, document: KnowledgeDocument) -> float:
        query_tokens = self._tokens(query.text)
        if not query_tokens:
            return 0.0
        document_tokens = self._tokens(
            document.content + " " + str(document.metadata.get("title", ""))
        )
        if not document_tokens:
            return 0.0
        overlap = query_tokens & document_tokens
        return len(overlap) / len(query_tokens)
