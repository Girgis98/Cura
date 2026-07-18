from __future__ import annotations

import re
from dataclasses import replace

from app.models.enums import EvidenceLabel
from app.rag.types import GroundedAnswer, RetrievedChunk

LIMITED_EVIDENCE_NOTICE = (
    "This is the best-supported information I found, but the available evidence is limited. "
    "If you would like, I can connect you with a healthcare representative."
)

_ABSTENTION_MARKERS = (
    "insufficient evidence",
    "insufficient information",
    "not enough information",
    "do not have sufficient information",
    "cannot answer that safely",
)
_INLINE_SOURCE = re.compile(r"\[(S[1-9][0-9]*)\]")


def add_limited_evidence_notice(answer: str) -> str:
    """Add a patient-facing uncertainty/representative offer exactly once."""

    if LIMITED_EVIDENCE_NOTICE.casefold() in answer.casefold():
        return answer
    return f"{answer.rstrip()}\n\n{LIMITED_EVIDENCE_NOTICE}"


def soften_tentative_answer(
    answer: GroundedAnswer,
    *,
    citation_source_ids: list[str],
) -> GroundedAnswer | None:
    """Turn a cited model tentative answer into a limited, reviewable answer.

    An explicit abstention, an empty citation set, or an empty answer remains a
    hard abstention. This function never creates evidence; callers must validate
    ``citation_source_ids`` against the prompt candidates first.
    """

    if not answer.insufficient_evidence or not citation_source_ids or not answer.answer.strip():
        return None
    lowered = answer.answer.casefold()
    if any(marker in lowered for marker in _ABSTENTION_MARKERS):
        return None
    existing_ids = set(_INLINE_SOURCE.findall(answer.answer))
    missing_ids = [source_id for source_id in citation_source_ids if source_id not in existing_ids]
    answer_text = answer.answer.rstrip()
    if missing_ids:
        answer_text = f"{answer_text} {' '.join(f'[{source_id}]' for source_id in missing_ids)}"
    return replace(
        answer,
        answer=add_limited_evidence_notice(answer_text),
        insufficient_evidence=False,
        escalation_recommended=False,
        escalation_reason=None,
        safety_category=None,
    )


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
