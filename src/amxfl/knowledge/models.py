"""Typed retrieval/query/document/result contracts."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from amxfl.core.contracts import EvidenceItem, StrictModel, new_id, utcnow


class RetrievalQuery(StrictModel):
    """A query against one or more knowledge sources."""

    query_id: str = Field(default_factory=lambda: new_id("rq"))
    text: str = Field(min_length=1)
    session_id: str | None = None
    learner_id: str | None = None
    top_k: int = Field(default=5, ge=1, le=50)
    min_relevance: float = Field(default=0.0, ge=0.0, le=1.0)
    filters: dict[str, str] = Field(default_factory=dict)


class KnowledgeDocument(StrictModel):
    """A source document held by a knowledge source."""

    document_id: str = Field(min_length=1)
    content: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    source_type: str = Field(default="learning_material", min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class RetrievalResult(StrictModel):
    """Evidence returned by a retriever with full provenance metadata."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    query: RetrievalQuery
    evidence: tuple[EvidenceItem, ...] = ()
    retrieval_version: str = "1.0.0"
    strategy_name: str
    strategy_version: str
    sources_queried: tuple[str, ...] = ()
    total_candidates: int = Field(default=0, ge=0)
    returned_count: int = Field(default=0, ge=0)
    retrieved_at: datetime = Field(default_factory=utcnow)
