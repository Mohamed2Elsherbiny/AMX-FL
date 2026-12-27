"""Domain-neutral knowledge-service wrapper for the AMX-FL 3.0 context plane.

This module wraps the existing 2.0 retrieval contracts (``amxfl.knowledge``) in a
versioned v3 service result that carries typed evidence, explicit provenance, and a
version manifest. It imports no RAR/domain agents or environment adapters.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from amxfl.core.contracts import EvidenceItem, Provenance, StrictModel, new_id
from amxfl.core.errors import ConfigurationError
from amxfl.knowledge import (
    EvidenceRetriever,
    InMemoryKnowledgeSource,
    KnowledgeDocument,
    KnowledgeSource,
    RetrievalQuery,
    RetrievalResult,
    RetrievalStrategy,
    TokenOverlapStrategy,
)
from amxfl.observability.tracing import canonical_hash

KNOWLEDGE_SERVICE_VERSION = "1.0.0"
KNOWLEDGE_SCHEMA_VERSION = "1.0.0"


def compute_evidence_hash(
    *,
    content: str,
    source_id: str,
    source_type: str,
    metadata: Mapping[str, Any],
) -> str:
    """Content hash for an evidence item, independent of retrieval timestamps.

    Uses the same canonical field set as the P3 policy context bridge so evidence
    references can be compared across the context and policy planes.
    """
    return canonical_hash(
        {
            "content": content,
            "source_id": source_id,
            "source_type": source_type,
            "metadata": dict(metadata),
        }
    )


class KnowledgeVersionManifest(StrictModel):
    """Versions and source identities that produced a knowledge retrieval result."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    service_version: str = KNOWLEDGE_SERVICE_VERSION
    retriever_version: str = Field(min_length=1)
    strategy_name: str = Field(min_length=1)
    strategy_version: str = Field(min_length=1)
    source_ids: tuple[str, ...] = ()
    source_types: dict[str, str] = Field(default_factory=dict)


class KnowledgeEvidence(StrictModel):
    """Typed evidence record with provenance and a content hash."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    evidence_id: str = Field(min_length=1)
    content: str = Field(min_length=1)
    content_hash: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    source_type: str = Field(min_length=1)
    relevance_score: float = Field(ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    provenance: Provenance
    retrieved_at: datetime

    def to_evidence_item(self) -> EvidenceItem:
        """Return the compatible 2.0 evidence contract with identical provenance."""
        return EvidenceItem(
            evidence_id=self.evidence_id,
            content=self.content,
            source_id=self.source_id,
            source_type=self.source_type,
            relevance_score=self.relevance_score,
            metadata=dict(self.metadata),
            retrieved_at=self.retrieved_at,
        )


class KnowledgeRetrieval(StrictModel):
    """Versioned, provenance-bearing result returned by :class:`KnowledgeService`."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    result_id: str = Field(default_factory=lambda: new_id("kres"))
    query: RetrievalQuery
    evidence: tuple[KnowledgeEvidence, ...] = ()
    manifest: KnowledgeVersionManifest
    total_candidates: int = Field(ge=0)
    returned_count: int = Field(ge=0)
    retrieved_at: datetime
    retrieval_hash: str = Field(min_length=1)

    def to_evidence_items(self) -> tuple[EvidenceItem, ...]:
        """Convert evidence to the 2.0 ``EvidenceItem`` contract for validation/policy."""
        return tuple(item.to_evidence_item() for item in self.evidence)


class KnowledgeService:
    """Deterministic v3 wrapper over the 2.0 evidence retriever.

    The service owns no vector store and makes no provider/network calls. Callers
    supply one or more ``KnowledgeSource`` implementations (or an explicit
    ``EvidenceRetriever``) and receive a versioned :class:`KnowledgeRetrieval`.
    """

    service_version = KNOWLEDGE_SERVICE_VERSION
    contract_version = KNOWLEDGE_SCHEMA_VERSION

    def __init__(
        self,
        *,
        sources: Sequence[KnowledgeSource] = (),
        strategy: RetrievalStrategy | None = None,
        retriever: EvidenceRetriever | None = None,
    ) -> None:
        if retriever is not None:
            if sources or strategy is not None:
                raise ConfigurationError(
                    "KnowledgeService accepts either an explicit retriever or sources"
                )
            self.retriever = retriever
        else:
            if not sources:
                raise ConfigurationError("KnowledgeService requires at least one source")
            self.retriever = EvidenceRetriever(
                sources=tuple(sources),
                strategy=strategy or TokenOverlapStrategy(),
            )

    @classmethod
    def from_documents(
        cls,
        *,
        source_id: str = "learning_materials",
        source_type: str = "learning_material",
        documents: Sequence[KnowledgeDocument] = (),
        strategy: RetrievalStrategy | None = None,
    ) -> KnowledgeService:
        """Build a service over a single deterministic in-memory source."""
        source = InMemoryKnowledgeSource(
            source_id=source_id,
            source_type=source_type,
            documents=documents,
        )
        return cls(sources=(source,), strategy=strategy)

    @property
    def source_ids(self) -> tuple[str, ...]:
        return tuple(source.source_id for source in self.retriever.sources)

    async def retrieve(
        self, query: RetrievalQuery | Mapping[str, Any]
    ) -> KnowledgeRetrieval:
        """Run deterministic retrieval and wrap the result with version metadata."""
        parsed = (
            query
            if isinstance(query, RetrievalQuery)
            else RetrievalQuery.model_validate(dict(query))
        )
        result = await self.retriever.retrieve(parsed)
        return self._wrap(result)

    def _wrap(self, result: RetrievalResult) -> KnowledgeRetrieval:
        manifest = KnowledgeVersionManifest(
            service_version=self.service_version,
            retriever_version=result.retrieval_version,
            strategy_name=result.strategy_name,
            strategy_version=result.strategy_version,
            source_ids=result.sources_queried,
            source_types={
                source.source_id: source.source_type
                for source in self.retriever.sources
            },
        )
        evidence: list[KnowledgeEvidence] = []
        for item in result.evidence:
            evidence.append(
                KnowledgeEvidence(
                    evidence_id=item.evidence_id,
                    content=item.content,
                    content_hash=compute_evidence_hash(
                        content=item.content,
                        source_id=item.source_id,
                        source_type=item.source_type,
                        metadata=item.metadata,
                    ),
                    source_id=item.source_id,
                    source_type=item.source_type,
                    relevance_score=item.relevance_score,
                    metadata=dict(item.metadata),
                    provenance=Provenance(
                        kind="observed",
                        source=item.source_id,
                        method=(
                            f"retrieval:{result.strategy_name}@"
                            f"{result.strategy_version}"
                        ),
                        confidence=item.relevance_score,
                        at=item.retrieved_at,
                    ),
                    retrieved_at=item.retrieved_at,
                )
            )
        retrieval_hash = canonical_hash(
            {
                "query": result.query.model_dump(mode="json"),
                "evidence": [
                    {
                        "evidence_id": item.evidence_id,
                        "content_hash": item.content_hash,
                        "relevance_score": item.relevance_score,
                    }
                    for item in evidence
                ],
                "manifest": manifest.model_dump(mode="json"),
                "total_candidates": result.total_candidates,
                "returned_count": result.returned_count,
            }
        )
        return KnowledgeRetrieval(
            query=result.query,
            evidence=tuple(evidence),
            manifest=manifest,
            total_candidates=result.total_candidates,
            returned_count=result.returned_count,
            retrieved_at=result.retrieved_at,
            retrieval_hash=retrieval_hash,
        )


__all__ = [
    "KNOWLEDGE_SCHEMA_VERSION",
    "KNOWLEDGE_SERVICE_VERSION",
    "KnowledgeEvidence",
    "KnowledgeRetrieval",
    "KnowledgeService",
    "KnowledgeVersionManifest",
    "compute_evidence_hash",
]
