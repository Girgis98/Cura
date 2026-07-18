from __future__ import annotations

import pytest
import respx
from app.providers.base import ProviderRole
from app.providers.catalog_search import _ollama_models_from_html, search_huggingface
from httpx import Response


@pytest.mark.asyncio()
@respx.mock
async def test_hugging_face_catalog_search_maps_role_capabilities() -> None:
    route = respx.get("https://huggingface.co/api/models").mock(
        return_value=Response(
            200,
            json=[
                {
                    "id": "Qwen/Qwen2.5-1.5B-Instruct",
                    "pipeline_tag": "text-generation",
                    "downloads": 123,
                    "tags": ["transformers"],
                }
            ],
        )
    )

    models = await search_huggingface(
        role=ProviderRole.GENERATION,
        query="Qwen",
    )

    assert route.called
    assert models[0].model_id == "Qwen/Qwen2.5-1.5B-Instruct"
    assert models[0].capabilities.chat is True
    assert models[0].capabilities.embeddings is None


def test_ollama_catalog_parser_keeps_only_canonical_library_models() -> None:
    models = _ollama_models_from_html(
        '<a href="/library/qwen3">Qwen</a>'
        '<a href="/library/qwen3">Duplicate</a>'
        '<a href="https://example.test/library/nope">External</a>',
        role=ProviderRole.GENERATION,
    )

    assert [model.model_id for model in models] == ["qwen3"]
    assert models[0].capabilities.chat is True
