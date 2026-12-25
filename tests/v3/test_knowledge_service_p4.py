"""P4 tests for the domain-neutral v3 knowledge-service wrapper."""
from __future__ import annotations

import pytest

from amxfl.context.knowledge import (
    KNOWLEDGE_SERVICE_VERSION,
    KnowledgeService,
    compute_evidence_hash,
)
from amxfl.core.errors import ConfigurationError
from amxfl.knowledge import (
    EvidenceRetriever,
    InMemoryKnowledgeSource,
    KnowledgeDocument,
    RetrievalQuery,
    TokenOverlapStrategy,
)
from amxfl.policies.bridge import policy_input_from_context
from amxfl.state.views import ContextEntry, ScopedContext


def _documents() -> tuple[KnowledgeDocument, ...]:
    return (
        KnowledgeDocument(
            document_id="linear-1",
            content=(
                "To solve 2x + 3 = 11, subtract 3 from both sides and then divide "
                "both sides by 2. Check the result by substitution."
            ),
            source_id="materials",
            source_type="learning_material",
            metadata={"title": "Solving linear equations", "topic": "algebra"},
        ),
        KnowledgeDocument(
            document_id="fractions-1",
            content="To add fractions with common denominators, add the numerators.",
            source_id="materials",
            source_type="learning_material",
            metadata={"title": "Adding fractions", "topic": "fractions"},
        ),
        KnowledgeDocument(
            document_id="quadratic-1",
            content="Quadratic equations can be solved by factoring or the quadratic formula.",
            source_id="materials",
            source_type="learning_material",
            metadata={"title": "Quadratic equations", "topic": "algebra"},
        ),
    )


def _service() -> KnowledgeService:
    return KnowledgeService.from_documents(
        source_id="materials",
        documents=_documents(),
    )


async def test_knowledge_service_returns_versioned_provenance_and_hashes() -> None:
    service = _service()
    query = RetrievalQuery(
        query_id="rq-fixed",
        text="solve 2x + 3 = 11 linear equation",
        session_id="sess-k",
        learner_id="learner-k",
        top_k=2,
    )
    retrieval = await service.retrieve(query)

    assert retrieval.schema_version == "1.0.0"
    assert retrieval.query.query_id == "rq-fixed"
    assert retrieval.returned_count == len(retrieval.evidence) == 2
    assert retrieval.total_candidates >= len(retrieval.evidence)
    assert retrieval.manifest.service_version == KNOWLEDGE_SERVICE_VERSION
    assert retrieval.manifest.source_ids == ("materials",)
    assert retrieval.manifest.source_types == {"materials": "learning_material"}
    assert retrieval.manifest.strategy_name == "token_overlap"
    assert retrieval.manifest.retriever_version == "1.0.0"

    top = retrieval.evidence[0]
    assert top.source_id == "materials"
    assert top.source_type == "learning_material"
    assert top.provenance.kind == "observed"
    assert top.provenance.source == "materials"
    assert top.provenance.method == "retrieval:token_overlap@1.0.0"
    assert top.provenance.confidence == top.relevance_score
    assert top.content_hash == compute_evidence_hash(
        content=top.content,
        source_id=top.source_id,
        source_type=top.source_type,
        metadata=top.metadata,
    )
    assert len(retrieval.retrieval_hash) == 64

    evidence_items = retrieval.to_evidence_items()
    assert tuple(item.evidence_id for item in evidence_items) == tuple(
        item.evidence_id for item in retrieval.evidence
    )
    assert all(item.content for item in evidence_items)

    # Same fixed query is deterministic for evidence/hash (retrieved_at is metadata).
    again = await service.retrieve(query)
    assert [item.content_hash for item in again.evidence] == [
        item.content_hash for item in retrieval.evidence
    ]
    assert again.manifest == retrieval.manifest


async def test_knowledge_service_filters_and_min_relevance() -> None:
    service = _service()
    filtered = await service.retrieve(
        RetrievalQuery(
            query_id="rq-filter",
            text="solve equations",
            top_k=5,
            filters={"topic": "fractions"},
        )
    )
    assert len(filtered.evidence) <= 1
    if filtered.evidence:
        assert filtered.evidence[0].metadata["topic"] == "fractions"

    high = await service.retrieve(
        RetrievalQuery(
            query_id="rq-high",
            text="solve 2x + 3 = 11 linear equation",
            top_k=5,
            min_relevance=0.99,
        )
    )
    assert high.evidence == ()
    assert high.returned_count == 0


async def test_knowledge_service_accepts_mapping_query_and_feeds_policy_evidence_bridge() -> None:
    service = _service()
    retrieval = await service.retrieve(
        {"query_id": "rq-mapping", "text": "solve linear equations", "top_k": 2}
    )
    assert retrieval.returned_count >= 1
    assert retrieval.query.query_id == "rq-mapping"

    context = ScopedContext(
        run_id="run-knowledge",
        task_id="task-knowledge",
        state_scopes=("session",),
        entries=(
            ContextEntry(
                scope="session",
                key="learning_objective",
                value="Solve 2x + 3 = 11",
            ),
        ),
    )
    request = policy_input_from_context(
        run_id="run-knowledge",
        task_id="task-knowledge",
        policy_id="test.policy",
        policy_version="1.0.0",
        context=context,
        evidence=retrieval.to_evidence_items(),
        requested_actions=("rar.reflective_questioning",),
    )
    assert len(request.evidence) == retrieval.returned_count
    assert request.evidence[0].evidence_id == retrieval.evidence[0].evidence_id
    assert request.evidence[0].content_hash == retrieval.evidence[0].content_hash
    assert request.context == {
        "session": {"learning_objective": "Solve 2x + 3 = 11"}
    }


async def test_knowledge_service_accepts_explicit_retriever_and_rejects_empty_config() -> None:
    source = InMemoryKnowledgeSource(
        source_id="custom",
        source_type="notes",
        documents=(
            KnowledgeDocument(
                document_id="note-1",
                content="Reflective questioning prompts learners to explain reasoning.",
                source_id="custom",
                source_type="notes",
                metadata={"title": "Tutoring notes"},
            ),
        ),
    )
    retriever = EvidenceRetriever(sources=(source,), strategy=TokenOverlapStrategy())
    service = KnowledgeService(retriever=retriever)
    result = await service.retrieve(
        RetrievalQuery(query_id="rq-custom", text="reflective questioning reasoning")
    )
    assert result.returned_count == 1
    assert result.manifest.source_types == {"custom": "notes"}
    assert result.evidence[0].source_type == "notes"

    with pytest.raises(ConfigurationError):
        KnowledgeService()
    with pytest.raises(ConfigurationError):
        KnowledgeService(sources=(source,), retriever=retriever)
    with pytest.raises(ConfigurationError):
        KnowledgeService(sources=(), strategy=TokenOverlapStrategy())
