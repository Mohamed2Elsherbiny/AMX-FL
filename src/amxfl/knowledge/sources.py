"""Knowledge source abstractions and a deterministic in-memory source."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable

from amxfl.core.errors import ConfigurationError
from amxfl.knowledge.models import KnowledgeDocument, RetrievalQuery


class KnowledgeSource(ABC):
    """A source of candidate documents for retrieval.

    Sources may be backed by local files, a database, an LMS, or an external
    service. The retriever owns scoring/ranking and provenance normalization.
    """

    @property
    @abstractmethod
    def source_id(self) -> str:
        ...

    @property
    @abstractmethod
    def source_type(self) -> str:
        ...

    @abstractmethod
    async def search(self, query: RetrievalQuery) -> tuple[KnowledgeDocument, ...]:
        """Return candidate documents matching query filters."""


class InMemoryKnowledgeSource(KnowledgeSource):
    """Static document collection with exact metadata filtering."""

    def __init__(
        self,
        *,
        source_id: str,
        source_type: str = "learning_material",
        documents: Iterable[KnowledgeDocument] = (),
    ) -> None:
        if not source_id.strip():
            raise ConfigurationError("source_id must not be empty")
        if not source_type.strip():
            raise ConfigurationError("source_type must not be empty")
        self._source_id = source_id
        self._source_type = source_type
        docs = tuple(documents)
        for document in docs:
            if document.source_id != source_id:
                raise ConfigurationError(
                    f"Document {document.document_id!r} has source_id "
                    f"{document.source_id!r}, expected {source_id!r}"
                )
            if document.source_type != source_type:
                raise ConfigurationError(
                    f"Document {document.document_id!r} has source_type "
                    f"{document.source_type!r}, expected {source_type!r}"
                )
        self._documents = docs

    @property
    def source_id(self) -> str:
        return self._source_id

    @property
    def source_type(self) -> str:
        return self._source_type

    async def search(self, query: RetrievalQuery) -> tuple[KnowledgeDocument, ...]:
        if not query.filters:
            return self._documents
        matches: list[KnowledgeDocument] = []
        for document in self._documents:
            if all(
                str(document.metadata.get(key)) == value
                for key, value in query.filters.items()
            ):
                matches.append(document)
        return tuple(matches)
