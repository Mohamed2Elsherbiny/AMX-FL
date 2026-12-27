"""Evidence-aware retriever with multi-source aggregation and provenance."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence

from amxfl.core.contracts import EvidenceItem, utcnow
from amxfl.core.errors import ConfigurationError
from amxfl.knowledge.models import RetrievalQuery, RetrievalResult
from amxfl.knowledge.sources import KnowledgeSource
from amxfl.knowledge.strategies import RetrievalStrategy, TokenOverlapStrategy


class Retriever(ABC):
    """Retrieval contract used by orchestration to populate agent context."""

    version: str = "1.0.0"

    @abstractmethod
    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult:
        """Retrieve ranked, attributed evidence for a query."""


class EvidenceRetriever(Retriever):
    """Aggregate candidate documents from sources and rank with a strategy."""

    version = "1.0.0"

    def __init__(
        self,
        *,
        sources: Sequence[KnowledgeSource],
        strategy: RetrievalStrategy | None = None,
    ) -> None:
        if not sources:
            raise ConfigurationError("EvidenceRetriever requires at least one source")
        source_ids = [source.source_id for source in sources]
        if len(set(source_ids)) != len(source_ids):
            raise ConfigurationError("Knowledge source ids must be unique")
        self._sources = tuple(sources)
        self.strategy = strategy or TokenOverlapStrategy()

    @property
    def sources(self) -> tuple[KnowledgeSource, ...]:
        return self._sources

    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult:
        ranked: list[tuple[float, str, str, KnowledgeSource, object]] = []
        for source in self._sources:
            documents = await source.search(query)
            for document in documents:
                score = float(self.strategy.score(query, document))
                score = min(1.0, max(0.0, score))
                if score < query.min_relevance:
                    continue
                ranked.append(
                    (
                        score,
                        source.source_id,
                        document.document_id,
                        source,
                        document,
                    )
                )
        ranked.sort(key=lambda item: (-item[0], item[1], item[2]))
        selected = ranked[: query.top_k]
        retrieved_at = utcnow()
        evidence: list[EvidenceItem] = []
        for rank, (score, _source_id, _doc_id, source, document) in enumerate(
            selected, start=1
        ):
            evidence.append(
                EvidenceItem(
                    evidence_id=f"{source.source_id}:{document.document_id}",
                    content=document.content,
                    source_id=source.source_id,
                    source_type=source.source_type,
                    relevance_score=score,
                    metadata={
                        **document.metadata,
                        "document_id": document.document_id,
                        "title": document.metadata.get("title"),
                        "rank": rank,
                        "retrieval_strategy": self.strategy.name,
                        "retrieval_strategy_version": self.strategy.version,
                        "retrieval_version": self.version,
                    },
                    retrieved_at=retrieved_at,
                )
            )
        return RetrievalResult(
            query=query,
            evidence=tuple(evidence),
            retrieval_version=self.version,
            strategy_name=self.strategy.name,
            strategy_version=self.strategy.version,
            sources_queried=tuple(source.source_id for source in self._sources),
            total_candidates=len(ranked),
            returned_count=len(evidence),
            retrieved_at=retrieved_at,
        )
