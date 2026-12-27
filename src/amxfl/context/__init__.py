"""Domain-neutral context and knowledge services for AMX-FL 3.0."""
from amxfl.context.knowledge import (
    KNOWLEDGE_SCHEMA_VERSION,
    KNOWLEDGE_SERVICE_VERSION,
    KnowledgeEvidence,
    KnowledgeRetrieval,
    KnowledgeService,
    KnowledgeVersionManifest,
    compute_evidence_hash,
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
