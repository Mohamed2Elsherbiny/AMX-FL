"""Deterministic retrieval evaluation against judged relevant evidence ids."""
from __future__ import annotations

from collections.abc import Iterable

from amxfl.core.contracts import StrictModel
from amxfl.knowledge.models import RetrievalResult


class RetrievalEvaluation(StrictModel):
    evaluation_version: str = "1.0.0"
    query_id: str
    retrieved_ids: tuple[str, ...]
    relevant_ids: tuple[str, ...]
    precision: float
    recall: float
    hit_rate: float
    reciprocal_rank: float


def evaluate_retrieval(
    result: RetrievalResult, relevant_ids: Iterable[str]
) -> RetrievalEvaluation:
    """Compute simple top-k retrieval metrics deterministically."""
    relevant = tuple(sorted(set(relevant_ids)))
    relevant_set = set(relevant)
    retrieved = tuple(item.evidence_id for item in result.evidence)
    hits = [evidence_id for evidence_id in retrieved if evidence_id in relevant_set]
    precision = len(hits) / len(retrieved) if retrieved else 0.0
    recall = len(hits) / len(relevant) if relevant else 0.0
    hit_rate = 1.0 if hits else 0.0
    reciprocal_rank = 0.0
    for rank, evidence_id in enumerate(retrieved, start=1):
        if evidence_id in relevant_set:
            reciprocal_rank = 1.0 / rank
            break
    return RetrievalEvaluation(
        query_id=result.query.query_id,
        retrieved_ids=retrieved,
        relevant_ids=relevant,
        precision=precision,
        recall=recall,
        hit_rate=hit_rate,
        reciprocal_rank=reciprocal_rank,
    )
