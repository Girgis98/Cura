from __future__ import annotations

from collections import defaultdict
from dataclasses import replace

from rapidfuzz.fuzz import ratio

from app.rag.types import RetrievedChunk


def reciprocal_rank_fusion(
    dense: list[RetrievedChunk],
    lexical: list[RetrievedChunk],
    *,
    k: int = 60,
) -> list[RetrievedChunk]:
    """Fuse incomparable rank lists without pretending their scores align."""

    if k < 1:
        raise ValueError("RRF k must be positive")
    candidates: dict[str, RetrievedChunk] = {}
    scores: defaultdict[str, float] = defaultdict(float)
    for rank, chunk in enumerate(dense, start=1):
        candidates[chunk.chunk_id] = replace(chunk, dense_rank=rank)
        scores[chunk.chunk_id] += 1 / (k + rank)
    for rank, chunk in enumerate(lexical, start=1):
        existing = candidates.get(chunk.chunk_id)
        candidates[chunk.chunk_id] = replace(
            existing or chunk,
            lexical_rank=rank,
            lexical_score=chunk.lexical_score,
        )
        scores[chunk.chunk_id] += 1 / (k + rank)
    return sorted(
        (replace(chunk, rrf_score=scores[chunk_id]) for chunk_id, chunk in candidates.items()),
        key=lambda chunk: (-chunk.rrf_score, chunk.chunk_id),
    )


def deduplicate_candidates(
    candidates: list[RetrievedChunk],
    *,
    limit: int = 15,
    near_duplicate_threshold: int = 94,
    max_per_section: int = 2,
) -> list[RetrievedChunk]:
    """Retain diverse supporting evidence after RRF.

    Checksums catch exact duplicates. The lightweight fuzzy pass is intentionally
    bounded to the small RRF set, avoiding expensive all-corpus comparisons.
    """

    if limit < 1:
        return []
    selected: list[RetrievedChunk] = []
    seen_checksums: set[str] = set()
    section_counts: defaultdict[tuple[str, str], int] = defaultdict(int)
    for candidate in candidates:
        if candidate.content_checksum in seen_checksums:
            continue
        section_key = (candidate.document_id, candidate.section_title or "")
        if section_counts[section_key] >= max_per_section:
            continue
        if any(
            ratio(candidate.content, previous.content) >= near_duplicate_threshold
            for previous in selected
        ):
            continue
        selected.append(candidate)
        seen_checksums.add(candidate.content_checksum)
        section_counts[section_key] += 1
        if len(selected) >= limit:
            break
    return selected
