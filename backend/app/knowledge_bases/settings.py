"""Bounded configuration access for persisted knowledge-base settings."""

from __future__ import annotations

from app.models.domain import KnowledgeBase
from app.schemas.knowledge_bases import SpaceIngestionSettings, SpaceRetrievalSettings


def ingestion_settings(space: KnowledgeBase | None) -> SpaceIngestionSettings:
    """Return validated chunking settings without importing the workflow service."""

    return SpaceIngestionSettings.model_validate(space.ingestion_settings_json if space else {})


def retrieval_settings(space: KnowledgeBase) -> SpaceRetrievalSettings:
    """Return validated retrieval settings for one authorized knowledge base."""

    return SpaceRetrievalSettings.model_validate(space.retrieval_settings_json)
