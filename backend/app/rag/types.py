from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from langchain_core.documents import Document as LangChainDocument


@dataclass(frozen=True, slots=True)
class RetrievalScope:
    """Server-authorized boundaries for a knowledge-base retrieval.

    A ``None`` field deliberately means that dimension is not restricted, so
    ``RetrievalScope()`` preserves the original default knowledge-base
    behavior.  An explicitly empty set is different: it is a fail-closed
    allow-list and produces no candidates.  Callers should derive these values
    from authenticated tenant/role policy rather than accepting them directly
    from an untrusted chat request.
    """

    collections: frozenset[str] | None = None
    knowledge_base_ids: frozenset[str] | None = None
    languages: frozenset[str] | None = None
    access_policies: frozenset[str] | None = None
    document_versions: frozenset[int] | None = None

    _MAX_VALUES_PER_DIMENSION: ClassVar[int] = 100
    _MAX_COLLECTION_OR_POLICY_LENGTH: ClassVar[int] = 120
    _MAX_LANGUAGE_LENGTH: ClassVar[int] = 32

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "collections",
            self._normalise_strings(
                self.collections,
                field_name="collections",
                max_length=self._MAX_COLLECTION_OR_POLICY_LENGTH,
            ),
        )
        object.__setattr__(
            self,
            "knowledge_base_ids",
            self._normalise_strings(
                self.knowledge_base_ids,
                field_name="knowledge_base_ids",
                max_length=36,
            ),
        )
        object.__setattr__(
            self,
            "languages",
            self._normalise_strings(
                self.languages,
                field_name="languages",
                max_length=self._MAX_LANGUAGE_LENGTH,
            ),
        )
        object.__setattr__(
            self,
            "access_policies",
            self._normalise_strings(
                self.access_policies,
                field_name="access_policies",
                max_length=self._MAX_COLLECTION_OR_POLICY_LENGTH,
            ),
        )
        object.__setattr__(
            self,
            "document_versions",
            self._normalise_versions(self.document_versions),
        )

    @classmethod
    def _normalise_strings(
        cls,
        values: frozenset[str] | None,
        *,
        field_name: str,
        max_length: int,
    ) -> frozenset[str] | None:
        if values is None:
            return None
        if len(values) > cls._MAX_VALUES_PER_DIMENSION:
            raise ValueError(
                f"{field_name} may contain at most {cls._MAX_VALUES_PER_DIMENSION} values"
            )

        normalised: set[str] = set()
        for value in values:
            if not isinstance(value, str):
                raise TypeError(f"{field_name} values must be strings")
            cleaned = value.strip()
            if not cleaned:
                raise ValueError(f"{field_name} values must not be blank")
            if len(cleaned) > max_length:
                raise ValueError(f"{field_name} values must be at most {max_length} characters")
            normalised.add(cleaned)
        return frozenset(normalised)

    @classmethod
    def _normalise_versions(cls, values: frozenset[int] | None) -> frozenset[int] | None:
        if values is None:
            return None
        if len(values) > cls._MAX_VALUES_PER_DIMENSION:
            raise ValueError(
                f"document_versions may contain at most {cls._MAX_VALUES_PER_DIMENSION} values"
            )
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value < 1 for value in values
        ):
            raise ValueError("document_versions values must be positive integers")
        return frozenset(values)

    @property
    def denies_all(self) -> bool:
        """Whether an explicit empty allow-list must return no evidence."""

        return any(
            values is not None and not values
            for values in (
                self.collections,
                self.knowledge_base_ids,
                self.languages,
                self.access_policies,
                self.document_versions,
            )
        )


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    document_id: str
    document_title: str
    document_version: int
    content: str
    content_checksum: str
    page_number: int | None
    page_end: int | None
    section_title: str | None
    dense_rank: int | None = None
    lexical_rank: int | None = None
    reranker_rank: int | None = None
    dense_score: float | None = None
    lexical_score: float | None = None
    reranker_score: float | None = None
    rrf_score: float = 0.0

    def to_langchain_document(self) -> LangChainDocument:
        """Expose retrieved evidence through LangChain without losing provenance."""

        return LangChainDocument(
            id=self.chunk_id,
            page_content=self.content,
            metadata={
                "chunk_id": self.chunk_id,
                "document_id": self.document_id,
                "document_title": self.document_title,
                "document_version": self.document_version,
                "page_number": self.page_number,
                "page_end": self.page_end,
                "section_title": self.section_title,
            },
        )


@dataclass(frozen=True)
class CitationCandidate:
    source_id: str
    chunk: RetrievedChunk


@dataclass(frozen=True)
class ValidCitation:
    source_id: str
    chunk_id: str
    document_id: str
    document_title: str
    document_version: int
    page_number: int | None
    page_end: int | None
    section_title: str | None
    excerpt: str


@dataclass(frozen=True)
class GroundedAnswer:
    answer: str
    citations: list[str] = field(default_factory=list)
    insufficient_evidence: bool = False
    escalation_recommended: bool = False
    escalation_reason: str | None = None
    safety_category: str | None = None
