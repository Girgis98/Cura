from __future__ import annotations

from app.models.enums import EvidenceLabel
from app.rag.types import RetrievedChunk


def evidence_label(
    candidates: list[RetrievedChunk],
    *,
    citations_valid: bool,
    answerable: bool,
) -> EvidenceLabel:
    """Use evidence strength labels instead of an invented model percentage."""

    if not answerable or not citations_valid or not candidates:
        return EvidenceLabel.INSUFFICIENT
    source_count = len({candidate.document_id for candidate in candidates})
    dual_retrieval_support = sum(
        candidate.dense_rank is not None and candidate.lexical_rank is not None
        for candidate in candidates
    )
    if len(candidates) >= 2 and (source_count >= 2 or dual_retrieval_support >= 1):
        return EvidenceLabel.STRONG
    return EvidenceLabel.LIMITED
