from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass

import pytest
from app.providers.base import (
    GenerationEvent,
    GenerationEventType,
    ProviderError,
    ProviderErrorCode,
)
from app.rag.citations import (
    CitationValidationError,
    assign_source_ids,
    validate_inline_citation_coverage,
)
from app.rag.streaming import CitationBoundedSentenceGate, IncrementalAnswerExtractor
from app.rag.types import GroundedAnswer, RetrievedChunk
from app.rag.workflow import _collect_generation, _decompose_retrieval_queries


def _chunk(identifier: str) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=identifier,
        document_id="document-1",
        document_title="Approved guidance",
        document_version=1,
        content="Approved evidence.",
        content_checksum=identifier,
        page_number=1,
        page_end=1,
        section_title=None,
    )


def test_incremental_answer_extractor_decodes_json_string_across_provider_deltas() -> None:
    extractor = IncrementalAnswerExtractor()

    pieces = [
        extractor.feed('{"ans'),
        extractor.feed('wer":"Use the approved '),
        extractor.feed('guide [S1]. Unicode: \\u2713 [S2].","citations"'),
    ]

    assert "".join(pieces) == "Use the approved guide [S1]. Unicode: ✓ [S2]."
    assert extractor.answer_finished is True
    assert extractor.malformed is False


def test_sentence_gate_releases_only_complete_known_source_sentences() -> None:
    gate = CitationBoundedSentenceGate(frozenset({"S1", "S2"}))

    assert gate.feed("First statement [S1]") == []
    assert gate.feed(". Second statement [S2].") == [
        "First statement [S1].",
        " Second statement [S2].",
    ]
    assert gate.released_text == "First statement [S1]. Second statement [S2]."
    assert gate.source_ids == ["S1", "S2"]


@pytest.mark.parametrize(
    "sentence",
    [
        "An uncited claim.",
        "A made-up source [S9].",
        "A citation after punctuation. [S1]",
    ],
)
def test_sentence_gate_holds_uncited_or_unknown_output(sentence: str) -> None:
    gate = CitationBoundedSentenceGate(frozenset({"S1"}))

    assert gate.feed(sentence) == []
    assert gate.blocked is True
    assert gate.released_text == ""


def test_inline_citation_coverage_requires_displayed_and_structured_citations_to_agree() -> None:
    candidates = assign_source_ids([_chunk("chunk-1"), _chunk("chunk-2")])
    answer = GroundedAnswer(
        answer="Approved information [S1]. More approved information [S2].",
        citations=["S2", "S1"],
    )

    assert validate_inline_citation_coverage(answer, candidates) == ["S1", "S2"]
    with pytest.raises(CitationValidationError):
        validate_inline_citation_coverage(
            GroundedAnswer(answer="Approved information [S1].", citations=["S2"]), candidates
        )


@dataclass
class _GenerationProfile:
    provider_model_id: str = "test-model"
    settings_json: dict[str, object] | None = None

    def __post_init__(self) -> None:
        self.settings_json = self.settings_json or {}


class _DelayedAdapter:
    def __init__(self, release: asyncio.Event) -> None:
        self.release = release

    async def stream_chat(self, **_: object):  # type: ignore[no-untyped-def]
        yield GenerationEvent(GenerationEventType.TOKEN_DELTA, delta='{"answer":"First [S1].')
        await self.release.wait()
        yield GenerationEvent(GenerationEventType.TOKEN_DELTA, delta='","citations":["S1"]}')
        yield GenerationEvent(GenerationEventType.COMPLETED, actual_model="test-model")


class _PlannerAdapter:
    async def stream_chat(self, **_: object):  # type: ignore[no-untyped-def]
        yield GenerationEvent(
            GenerationEventType.TOKEN_DELTA,
            delta='{"queries":["diabetes symptoms","diabetes diagnostic thresholds"]}',
        )
        yield GenerationEvent(GenerationEventType.COMPLETED, actual_model="test-model")


class _UnavailablePlannerAdapter:
    async def stream_chat(self, **_: object):  # type: ignore[no-untyped-def]
        raise ProviderError(ProviderErrorCode.PROVIDER_UNAVAILABLE, "unavailable")
        yield GenerationEvent(GenerationEventType.COMPLETED)  # pragma: no cover


@pytest.mark.asyncio()
async def test_query_decomposition_returns_bounded_queries_and_fallbacks_safely() -> None:
    planned = await _decompose_retrieval_queries(
        adapter=_PlannerAdapter(),
        profile=_GenerationProfile(),  # type: ignore[arg-type]
        provider="test",
        original_user_content="Tell me about diabetes",
        retrieval_query="Tell me about diabetes",
        recent_context=[],
    )
    assert planned == [
        "diabetes symptoms",
        "diabetes diagnostic thresholds",
        "Tell me about diabetes",
    ]

    fallback = await _decompose_retrieval_queries(
        adapter=_UnavailablePlannerAdapter(),
        profile=_GenerationProfile(),  # type: ignore[arg-type]
        provider="test",
        original_user_content="Tell me about diabetes",
        retrieval_query="diabetes overview",
        recent_context=[],
    )
    assert fallback == ["diabetes overview"]


@pytest.mark.asyncio()
async def test_generation_delta_queue_becomes_available_before_provider_completion() -> None:
    release = asyncio.Event()
    queue: asyncio.Queue[str | None] = asyncio.Queue()
    task = asyncio.create_task(
        _collect_generation(
            adapter=_DelayedAdapter(release),
            profile=_GenerationProfile(),  # type: ignore[arg-type]
            provider="test",
            messages=[],
            cancel_event=threading.Event(),
            delta_queue=queue,
        )
    )

    assert await asyncio.wait_for(queue.get(), timeout=0.2) == '{"answer":"First [S1].'
    assert task.done() is False
    release.set()
    assert await asyncio.wait_for(queue.get(), timeout=0.2) == '","citations":["S1"]}'
    assert await asyncio.wait_for(queue.get(), timeout=0.2) is None
    raw, actual_model = await task
    assert raw == '{"answer":"First [S1].","citations":["S1"]}'
    assert actual_model == "test-model"
