from __future__ import annotations

import re

from app.rag.types import CitationCandidate, GroundedAnswer, RetrievedChunk, ValidCitation


class CitationValidationError(ValueError):
    """Raised when a model response cites evidence it did not receive."""


_INLINE_SOURCE = re.compile(r"\[(S[1-9][0-9]*)\]")


def assign_source_ids(chunks: list[RetrievedChunk]) -> list[CitationCandidate]:
    """Assign stable prompt-local IDs. The model never sees filenames or pages as IDs."""

    return [
        CitationCandidate(source_id=f"S{position}", chunk=chunk)
        for position, chunk in enumerate(chunks, start=1)
    ]


def validate_citations(
    answer: GroundedAnswer,
    candidates: list[CitationCandidate],
    *,
    require_citations: bool = True,
) -> list[ValidCitation]:
    """Validate source IDs and return immutable citation presentation snapshots."""

    allowed = {candidate.source_id: candidate.chunk for candidate in candidates}
    requested = list(dict.fromkeys(answer.citations))
    unknown = [source_id for source_id in requested if source_id not in allowed]
    if unknown:
        raise CitationValidationError("Response referenced an unavailable source")
    if (
        require_citations
        and answer.answer.strip()
        and not answer.insufficient_evidence
        and not requested
    ):
        raise CitationValidationError("A grounded answer requires at least one citation")
    citations: list[ValidCitation] = []
    for source_id in requested:
        chunk = allowed[source_id]
        excerpt = " ".join(chunk.content.split())[:900]
        citations.append(
            ValidCitation(
                source_id=source_id,
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                document_title=chunk.document_title,
                document_version=chunk.document_version,
                page_number=chunk.page_number,
                page_end=chunk.page_end,
                section_title=chunk.section_title,
                excerpt=excerpt,
            )
        )
    return citations


def validate_inline_citation_coverage(
    answer: GroundedAnswer,
    candidates: list[CitationCandidate],
) -> list[str]:
    """Require displayed answer claims to use the prompt-local source IDs.

    The structured citations array remains the persistence contract, while the
    inline markers let the server release only source-bound complete sentences
    during SSE.  Both representations must agree for a factual response.
    """

    if answer.insufficient_evidence:
        return []
    inline = list(dict.fromkeys(_INLINE_SOURCE.findall(answer.answer)))
    allowed = {candidate.source_id for candidate in candidates}
    if not inline or any(source_id not in allowed for source_id in inline):
        raise CitationValidationError("Response did not contain valid inline citations")
    requested = list(dict.fromkeys(answer.citations))
    if set(requested) != set(inline):
        raise CitationValidationError("Response citation fields do not agree")
    return inline
