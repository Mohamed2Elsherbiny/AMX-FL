from __future__ import annotations

import pytest

from amxfl.core.errors import ConfigurationError
from amxfl.knowledge import (
    EvidenceRetriever,
    InMemoryKnowledgeSource,
    KnowledgeDocument,
    RetrievalQuery,
    evaluate_retrieval,
)


def _source(source_id: str = "textbook") -> InMemoryKnowledgeSource:
    return InMemoryKnowledgeSource(
        source_id=source_id,
        documents=(
            KnowledgeDocument(
                document_id="doc_equations",
                content=(
                    "To solve 2x + 3 = 11, subtract 3 from both sides "
                    "then divide by 2."
                ),
                source_id=source_id,
                metadata={"title": "Linear equations", "topic": "algebra"},
            ),
            KnowledgeDocument(
                document_id="doc_notes",
                content="To solve equations, subtract constants and divide coefficients.",
                source_id=source_id,
                metadata={"title": "Equation notes", "topic": "algebra"},
            ),
            KnowledgeDocument(
                document_id="doc_water",
                content="The water cycle includes evaporation and condensation.",
                source_id=source_id,
                metadata={"title": "Water cycle", "topic": "science"},
            ),
        ),
    )


@pytest.mark.asyncio
async def test_retriever_ranks_filters_and_attributes_provenance() -> None:
    source = _source()
    retriever = EvidenceRetriever(sources=(source,))
    query = RetrievalQuery(
        text="How do I solve the equation 2x + 3 = 11?",
        top_k=2,
        min_relevance=0.1,
    )
    result = await retriever.retrieve(query)

    assert result.query == query
    assert result.strategy_name == "token_overlap"
    assert result.strategy_version == "1.0.0"
    assert result.retrieval_version == "1.0.0"
    assert result.sources_queried == ("textbook",)
    assert result.total_candidates == 2
    assert result.returned_count == 2
    assert [item.evidence_id for item in result.evidence] == [
        "textbook:doc_equations",
        "textbook:doc_notes",
    ]
    top = result.evidence[0]
    assert top.source_id == "textbook"
    assert top.source_type == "learning_material"
    assert 0.0 <= top.relevance_score <= 1.0
    assert top.relevance_score > result.evidence[1].relevance_score
    assert top.metadata["document_id"] == "doc_equations"
    assert top.metadata["rank"] == 1
    assert top.metadata["retrieval_strategy"] == "token_overlap"
    assert top.metadata["retrieval_strategy_version"] == "1.0.0"
    assert top.metadata["retrieval_version"] == "1.0.0"


@pytest.mark.asyncio
async def test_retriever_respects_top_k_metadata_filters_and_empty_results() -> None:
    source = _source()
    retriever = EvidenceRetriever(sources=(source,))
    algebra_query = RetrievalQuery(
        text="2x 11 equation",
        top_k=1,
        min_relevance=0.1,
        filters={"topic": "algebra"},
    )
    algebra = await retriever.retrieve(algebra_query)
    assert [item.evidence_id for item in algebra.evidence] == [
        "textbook:doc_equations"
    ]
    assert algebra.returned_count == 1

    missing_query = RetrievalQuery(
        text="solve equation",
        filters={"topic": "history"},
    )
    missing = await retriever.retrieve(missing_query)
    assert missing.evidence == ()
    assert missing.returned_count == 0
    assert missing.total_candidates == 0


@pytest.mark.asyncio
async def test_retriever_aggregates_multiple_sources_deterministically() -> None:
    first = _source("source_a")
    second = InMemoryKnowledgeSource(
        source_id="source_b",
        source_type="instructor_note",
        documents=(
            KnowledgeDocument(
                document_id="doc_shared",
                content="To solve 2x + 3 = 11 isolate x by inverse operations.",
                source_id="source_b",
                source_type="instructor_note",
                metadata={"topic": "algebra"},
            ),
        ),
    )
    retriever = EvidenceRetriever(sources=(second, first))
    result = await retriever.retrieve(
        RetrievalQuery(text="solve 2x 11 equation", top_k=10, min_relevance=0.1)
    )
    ids = [item.evidence_id for item in result.evidence]
    assert "source_b:doc_shared" in ids
    assert "source_a:doc_equations" in ids
    assert ids == sorted(
        ids,
        key=lambda evidence_id: (
            -next(
                item.relevance_score
                for item in result.evidence
                if item.evidence_id == evidence_id
            ),
            evidence_id.split(":")[0],
            evidence_id.split(":")[1],
        ),
    )
    assert result.sources_queried == ("source_b", "source_a")
    source_b_item = next(
        item for item in result.evidence if item.evidence_id == "source_b:doc_shared"
    )
    assert source_b_item.source_type == "instructor_note"


def test_retrieval_evaluation_metrics_are_deterministic() -> None:
    from amxfl.knowledge.models import RetrievalResult
    from amxfl.core.contracts import EvidenceItem

    query = RetrievalQuery(query_id="rq_fixed", text="solve equation")
    result = RetrievalResult(
        query=query,
        strategy_name="token_overlap",
        strategy_version="1.0.0",
        evidence=(
            EvidenceItem(
                evidence_id="textbook:doc_other",
                content="unrelated",
                source_id="textbook",
                source_type="learning_material",
                relevance_score=0.9,
            ),
            EvidenceItem(
                evidence_id="textbook:doc_equations",
                content="relevant",
                source_id="textbook",
                source_type="learning_material",
                relevance_score=0.8,
            ),
        ),
        returned_count=2,
    )
    evaluation = evaluate_retrieval(
        result, ["textbook:doc_equations", "textbook:doc_equations", "extra:missing"]
    )
    assert evaluation.query_id == "rq_fixed"
    assert evaluation.relevant_ids == ("extra:missing", "textbook:doc_equations")
    assert evaluation.retrieved_ids == (
        "textbook:doc_other",
        "textbook:doc_equations",
    )
    assert evaluation.precision == 0.5
    assert evaluation.recall == 0.5
    assert evaluation.hit_rate == 1.0
    assert evaluation.reciprocal_rank == 0.5

    empty = evaluate_retrieval(
        RetrievalResult(
            query=query,
            strategy_name="token_overlap",
            strategy_version="1.0.0",
        ),
        [],
    )
    assert empty.precision == 0.0
    assert empty.recall == 0.0
    assert empty.hit_rate == 0.0
    assert empty.reciprocal_rank == 0.0


def test_knowledge_configuration_validation_fails_fast() -> None:
    with pytest.raises(ConfigurationError):
        EvidenceRetriever(sources=())
    source = _source()
    with pytest.raises(ConfigurationError):
        EvidenceRetriever(sources=(source, source))
    with pytest.raises(ConfigurationError):
        InMemoryKnowledgeSource(
            source_id="",
            documents=(),
        )
    with pytest.raises(ConfigurationError):
        InMemoryKnowledgeSource(
            source_id="textbook",
            documents=(
                KnowledgeDocument(
                    document_id="doc",
                    content="content",
                    source_id="other",
                ),
            ),
        )
    with pytest.raises(ConfigurationError):
        InMemoryKnowledgeSource(
            source_id="textbook",
            documents=(
                KnowledgeDocument(
                    document_id="doc",
                    content="content",
                    source_id="textbook",
                    source_type="other",
                ),
            ),
        )
