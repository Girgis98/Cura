from __future__ import annotations

import pytest
from app.models.enums import EvidenceLabel
from app.rag.citations import (
    CitationValidationError,
    assign_source_ids,
    validate_citations,
)
from app.rag.evidence import (
    LIMITED_EVIDENCE_NOTICE,
    add_limited_evidence_notice,
    evidence_label,
    soften_tentative_answer,
)
from app.rag.fusion import deduplicate_candidates, reciprocal_rank_fusion
from app.rag.retrieval import hybrid_retrieve_with_diagnostics, merge_hybrid_results
from app.rag.types import GroundedAnswer, RetrievedChunk
from app.rag.workflow import (
    MAX_PROMPT_EVIDENCE_SOURCES,
    MIN_PROMPT_EVIDENCE_SOURCES,
    _prompt_evidence_limit,
    _select_evidence_candidates,
)


def _chunk(
    chunk_id: str,
    *,
    document_id: str = "document-1",
    title: str = "Synthetic Guide",
    content: str | None = None,
    checksum: str | None = None,
    section: str | None = "Overview",
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=document_id,
        document_title=title,
        document_version=1,
        content=content or f"Evidence for {chunk_id}.",
        content_checksum=checksum or f"checksum-{chunk_id}",
        page_number=1,
        page_end=1,
        section_title=section,
    )


def test_rrf_rewards_chunks_supported_by_dense_and_lexical_retrieval() -> None:
    dense = [_chunk("A"), _chunk("B"), _chunk("C")]
    lexical = [_chunk("B"), _chunk("A"), _chunk("D")]

    fused = reciprocal_rank_fusion(dense, lexical, k=60)

    assert [chunk.chunk_id for chunk in fused[:2]] == ["A", "B"]
    first, second = fused[:2]
    assert first.dense_rank == 1
    assert first.lexical_rank == 2
    assert second.dense_rank == 2
    assert second.lexical_rank == 1
    assert fused[-1].chunk_id in {"C", "D"}


def test_multi_query_merge_sums_rrf_support_and_deduplicates_chunks() -> None:
    first_query = reciprocal_rank_fusion(
        [_chunk("shared"), _chunk("first-only", section="First")],
        [_chunk("shared"), _chunk("first-only", section="First")],
    )
    second_query = reciprocal_rank_fusion(
        [_chunk("shared"), _chunk("second-only", section="Second")],
        [_chunk("shared"), _chunk("second-only", section="Second")],
    )

    merged = merge_hybrid_results([first_query, second_query], limit=3)

    assert [candidate.chunk_id for candidate in merged] == [
        "shared",
        "first-only",
        "second-only",
    ]
    assert merged[0].rrf_score > merged[1].rrf_score


def test_hybrid_diagnostics_preserve_dense_lexical_and_fused_candidate_lists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dense = [_chunk("dense-only", section="Dense"), _chunk("shared", section="Shared")]
    lexical = [_chunk("shared", section="Shared"), _chunk("lexical-only", section="Lexical")]
    monkeypatch.setattr("app.rag.retrieval.dense_retrieve", lambda *args, **kwargs: dense)
    monkeypatch.setattr("app.rag.retrieval.lexical_retrieve", lambda *args, **kwargs: lexical)

    diagnostics = hybrid_retrieve_with_diagnostics(
        None,  # type: ignore[arg-type]
        "metformin",
        query_embedding=[1.0],
        embedding_index_id="index-1",
        result_limit=3,
    )

    assert [candidate.chunk_id for candidate in diagnostics.dense] == ["dense-only", "shared"]
    assert [candidate.chunk_id for candidate in diagnostics.lexical] == ["shared", "lexical-only"]
    assert len(diagnostics.fused) == 3
    assert diagnostics.fused[0].chunk_id == "shared"
    assert diagnostics.fused[0].dense_rank == 2
    assert diagnostics.fused[0].lexical_rank == 1
    assert all(candidate.rrf_score is not None for candidate in diagnostics.fused)


def test_candidate_deduplication_removes_exact_near_and_section_duplicates() -> None:
    candidates = [
        _chunk("A", content="A short evidence passage.", checksum="same"),
        _chunk("A-copy", content="Different ID but exact content.", checksum="same"),
        _chunk("B", content="A short evidence passage!", checksum="near"),
        _chunk("C", content="Independent evidence from another source.", checksum="other"),
        _chunk("D", content="Further distinct evidence one.", checksum="d"),
        _chunk("E", content="Further distinct evidence two.", checksum="e"),
    ]

    selected = deduplicate_candidates(candidates, near_duplicate_threshold=90, max_per_section=2)

    assert [chunk.chunk_id for chunk in selected] == ["A", "C"]


def test_prompt_context_clamps_legacy_small_budgets_to_three_sources() -> None:
    profile = type("Profile", (), {"settings_json": {"max_evidence_sources": 1}})()

    assert _prompt_evidence_limit(profile) == MIN_PROMPT_EVIDENCE_SOURCES
    assert _prompt_evidence_limit(type("Profile", (), {"settings_json": {}})()) == (
        MAX_PROMPT_EVIDENCE_SOURCES
    )


def test_prompt_context_passes_through_only_real_candidates_when_fewer_than_three_exist() -> None:
    two_candidates = [_chunk("A"), _chunk("B")]

    selected = _select_evidence_candidates(two_candidates, two_candidates, limit=3)

    assert [chunk.chunk_id for chunk in selected] == ["A", "B"]


def test_citation_ids_are_prompt_local_and_validation_rejects_hallucinations() -> None:
    candidates = assign_source_ids([_chunk("first"), _chunk("second", document_id="document-2")])
    answer = GroundedAnswer(answer="A factual answer.", citations=["S2", "S2", "S1"])

    citations = validate_citations(answer, candidates)

    assert [citation.source_id for citation in citations] == ["S2", "S1"]
    assert citations[0].chunk_id == "second"
    assert citations[0].excerpt == "Evidence for second."
    with pytest.raises(CitationValidationError):
        validate_citations(GroundedAnswer(answer="Claim", citations=["S9"]), candidates)
    with pytest.raises(CitationValidationError):
        validate_citations(GroundedAnswer(answer="Claim"), candidates)
    assert (
        validate_citations(
            GroundedAnswer(answer="I do not have enough evidence.", insufficient_evidence=True),
            candidates,
        )
        == []
    )


def test_evidence_labels_express_support_strength_without_fake_percentages() -> None:
    dual_support = reciprocal_rank_fusion([_chunk("A"), _chunk("B")], [_chunk("A")])
    distinct_support = [_chunk("A"), _chunk("B", document_id="document-2")]

    assert (
        evidence_label(dual_support, citations_valid=True, answerable=True) is EvidenceLabel.STRONG
    )
    assert (
        evidence_label(distinct_support, citations_valid=True, answerable=True)
        is EvidenceLabel.STRONG
    )
    assert (
        evidence_label([_chunk("A")], citations_valid=True, answerable=True)
        is EvidenceLabel.LIMITED
    )
    assert (
        evidence_label(distinct_support, citations_valid=False, answerable=True)
        is EvidenceLabel.INSUFFICIENT
    )


def test_tentative_cited_answer_becomes_limited_instead_of_hard_abstention() -> None:
    answer = soften_tentative_answer(
        GroundedAnswer(
            answer="The available guidance suggests this may help.",
            citations=["S1"],
            insufficient_evidence=True,
        ),
        citation_source_ids=["S1"],
    )

    assert answer is not None
    assert answer.insufficient_evidence is False
    assert "[S1]" in answer.answer
    assert LIMITED_EVIDENCE_NOTICE in answer.answer


def test_explicit_abstention_is_not_softened_even_if_model_adds_a_citation() -> None:
    answer = soften_tentative_answer(
        GroundedAnswer(
            answer="I do not have sufficient information to answer that safely.",
            citations=["S1"],
            insufficient_evidence=True,
        ),
        citation_source_ids=["S1"],
    )

    assert answer is None


def test_limited_evidence_notice_is_idempotent() -> None:
    answer = "A limited answer."

    with_notice = add_limited_evidence_notice(answer)

    assert add_limited_evidence_notice(with_notice) == with_notice
