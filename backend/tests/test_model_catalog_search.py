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


@pytest.mark.asyncio()
@respx.mock
async def test_hugging_face_embedding_catalog_includes_sentence_similarity() -> None:
    feature_route = respx.get("https://huggingface.co/api/models").mock(
        side_effect=[
            Response(
                200,
                json=[
                    {
                        "id": "BAAI/bge-small-en-v1.5",
                        "pipeline_tag": "feature-extraction",
                        "downloads": 10,
                        "tags": ["sentence-transformers"],
                    }
                ],
            ),
            Response(
                200,
                json=[
                    {
                        "id": "Alibaba-NLP/gte-Qwen2-1.5B-instruct",
                        "pipeline_tag": "sentence-similarity",
                        "downloads": 20,
                        "tags": ["sentence-transformers"],
                    },
                    {
                        "id": "BAAI/bge-small-en-v1.5",
                        "pipeline_tag": "sentence-similarity",
                        "downloads": 5,
                        "tags": ["sentence-transformers"],
                    },
                ],
            ),
        ]
    )

    models = await search_huggingface(
        role=ProviderRole.EMBEDDINGS,
        query="gte-Qwen2",
    )

    assert feature_route.call_count == 2
    assert [model.model_id for model in models] == [
        "Alibaba-NLP/gte-Qwen2-1.5B-instruct",
        "BAAI/bge-small-en-v1.5",
    ]
    assert models[0].capabilities.embeddings is True


@pytest.mark.asyncio()
@respx.mock
async def test_hugging_face_embedding_catalog_merges_tags_before_applying_limit() -> None:
    """feature-extraction alone must not crowd out sentence-similarity models."""

    feature_models = [
        {
            "id": f"org/feature-model-{index}",
            "pipeline_tag": "feature-extraction",
            "downloads": 1_000 - index,
            "tags": ["sentence-transformers"],
        }
        for index in range(25)
    ]
    respx.get("https://huggingface.co/api/models").mock(
        side_effect=[
            Response(200, json=feature_models),
            Response(
                200,
                json=[
                    {
                        "id": "Alibaba-NLP/gte-Qwen2-1.5B-instruct",
                        "pipeline_tag": "sentence-similarity",
                        "downloads": 50_000,
                        "tags": ["sentence-transformers"],
                    }
                ],
            ),
        ]
    )

    models = await search_huggingface(role=ProviderRole.EMBEDDINGS, query="")

    assert models[0].model_id == "Alibaba-NLP/gte-Qwen2-1.5B-instruct"
    assert len(models) == 25


def test_ollama_catalog_parser_keeps_only_canonical_library_models() -> None:
    models = _ollama_models_from_html(
        '<a href="/library/qwen3">Qwen</a>'
        '<a href="/library/qwen3">Duplicate</a>'
        '<a href="https://example.test/library/nope">External</a>',
        role=ProviderRole.GENERATION,
    )

    assert [model.model_id for model in models] == ["qwen3"]
    assert models[0].capabilities.chat is True
