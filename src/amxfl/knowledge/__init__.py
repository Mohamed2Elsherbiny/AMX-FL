"""Knowledge services: retrieval contracts, sources, strategies, and evaluation."""
from amxfl.knowledge.evaluation import RetrievalEvaluation, evaluate_retrieval
from amxfl.knowledge.models import KnowledgeDocument, RetrievalQuery, RetrievalResult
from amxfl.knowledge.retrieval import EvidenceRetriever, Retriever
from amxfl.knowledge.sources import InMemoryKnowledgeSource, KnowledgeSource
from amxfl.knowledge.strategies import RetrievalStrategy, TokenOverlapStrategy

__all__ = [
    "EvidenceRetriever",
    "InMemoryKnowledgeSource",
    "KnowledgeDocument",
    "KnowledgeSource",
    "RetrievalEvaluation",
    "RetrievalQuery",
    "RetrievalResult",
    "RetrievalStrategy",
    "Retriever",
    "TokenOverlapStrategy",
    "evaluate_retrieval",
]
