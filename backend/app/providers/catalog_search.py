"""Remote model-catalog search for administrator discovery.

Local runtime discovery answers "what is loaded right now?".  This module
answers the different question "what could this selected framework load?".
Only fixed, public catalogs are contacted; administrator-supplied provider
URLs are never used for catalog searches.
"""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from app.providers.base import (
    CapabilitySource,
    ModelCapabilities,
    ProviderModel,
    ProviderRole,
    ProviderType,
)

CatalogFramework = Literal["huggingface", "vllm", "ollama", "infinity"]

_HUGGING_FACE_API = "https://huggingface.co/api/models"
_OLLAMA_SEARCH = "https://ollama.com/search"
_FRAMEWORK_PROVIDER: dict[CatalogFramework, ProviderType] = {
    "huggingface": ProviderType.HUGGING_FACE_LOCAL,
    "vllm": ProviderType.VLLM,
    "ollama": ProviderType.OLLAMA,
    "infinity": ProviderType.INFINITY,
}
# Embeddings models are published under more than one Hub pipeline tag.
# feature-extraction covers classic TEI-style encoders; sentence-similarity
# covers Sentence Transformers models such as Alibaba-NLP/gte-*.
_HUGGING_FACE_PIPELINE_TAGS: dict[ProviderRole, tuple[str, ...]] = {
    ProviderRole.GENERATION: ("text-generation",),
    ProviderRole.EMBEDDINGS: ("feature-extraction", "sentence-similarity"),
    # Cross-encoders are generally published with this Transformers task.
    ProviderRole.RERANKING: ("text-classification",),
}
_MODEL_LINK = re.compile(r"^/library/([^/?#]+)$")


def provider_for_framework(framework: CatalogFramework) -> ProviderType:
    return _FRAMEWORK_PROVIDER[framework]


def _capabilities_for_role(role: ProviderRole) -> ModelCapabilities:
    if role is ProviderRole.GENERATION:
        return ModelCapabilities(
            chat=True, streaming=True, capability_source=CapabilitySource.PROVIDER_METADATA
        )
    if role is ProviderRole.EMBEDDINGS:
        return ModelCapabilities(
            embeddings=True, capability_source=CapabilitySource.PROVIDER_METADATA
        )
    return ModelCapabilities(reranking=True, capability_source=CapabilitySource.PROVIDER_METADATA)


def _model_from_hub_item(item: object, *, role: ProviderRole) -> ProviderModel | None:
    if not isinstance(item, dict):
        return None
    model_id = item.get("id") or item.get("modelId")
    if not isinstance(model_id, str) or not model_id.strip():
        return None
    model_id = model_id.strip()
    tags = item.get("tags", [])
    tag_text = ", ".join(str(tag) for tag in tags if isinstance(tag, str))
    description = f"Hugging Face Hub model{f' · {tag_text}' if tag_text else ''}"
    return ProviderModel(
        model_id=model_id,
        display_name=model_id,
        capabilities=_capabilities_for_role(role),
        description=description,
        metadata={
            "catalog": "huggingface",
            "pipeline_tag": str(item.get("pipeline_tag", "")),
            "downloads": str(item.get("downloads", "")),
        },
    )


async def search_huggingface(
    *,
    role: ProviderRole,
    query: str,
    limit: int = 25,
) -> list[ProviderModel]:
    """Search public Hugging Face model metadata for HF, vLLM, or Infinity."""

    capped = min(max(limit, 1), 50)
    pipeline_tags = _HUGGING_FACE_PIPELINE_TAGS[role]
    # Pull a full page from each pipeline tag, then merge. Otherwise the first
    # tag can consume the entire limit and hide models published only under a
    # later tag (for example sentence-similarity embeddings such as gte-*).
    per_tag_limit = capped
    ranked: list[tuple[int, ProviderModel]] = []
    seen: set[str] = set()
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=False) as client:
            for pipeline_tag in pipeline_tags:
                params: dict[str, str | int] = {
                    "limit": per_tag_limit,
                    "sort": "downloads",
                    "direction": "-1",
                    "pipeline_tag": pipeline_tag,
                }
                if query:
                    params["search"] = query
                response = await client.get(f"{_HUGGING_FACE_API}?{urlencode(params)}")
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, list):
                    raise RuntimeError("The Hugging Face model catalog returned invalid metadata")
                for item in payload:
                    model = _model_from_hub_item(item, role=role)
                    if model is None or model.model_id in seen:
                        continue
                    seen.add(model.model_id)
                    downloads_raw = model.metadata.get("downloads", "0") if model.metadata else "0"
                    try:
                        downloads = int(downloads_raw)
                    except ValueError:
                        downloads = 0
                    ranked.append((downloads, model))
    except (httpx.HTTPError, ValueError) as error:
        raise RuntimeError("The Hugging Face model catalog is unavailable") from error
    ranked.sort(key=lambda entry: entry[0], reverse=True)
    return [model for _, model in ranked[:capped]]


def _ollama_models_from_html(html: str, *, role: ProviderRole) -> list[ProviderModel]:
    soup = BeautifulSoup(html, "html.parser")
    models: list[ProviderModel] = []
    seen: set[str] = set()
    for link in soup.find_all("a", href=_MODEL_LINK):
        match = _MODEL_LINK.match(str(link.get("href", "")))
        if match is None:
            continue
        model_id = match.group(1)
        if model_id in seen:
            continue
        seen.add(model_id)
        models.append(
            ProviderModel(
                model_id=model_id,
                display_name=model_id,
                capabilities=_capabilities_for_role(role),
                description="Ollama public model library candidate",
                metadata={"catalog": "ollama"},
            )
        )
    return models


async def search_ollama(
    *,
    role: ProviderRole,
    query: str,
    limit: int = 25,
) -> list[ProviderModel]:
    """Search the public Ollama library.

    Ollama exposes installed-model JSON through the local API but publishes
    its remote library as a searchable web catalog.  Parsing only canonical
    ``/library/<name>`` links keeps results bounded and avoids accepting links
    to arbitrary hosts.
    """

    if role is ProviderRole.RERANKING:
        return []
    params = {"q": query} if query else {}
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=False) as client:
            response = await client.get(f"{_OLLAMA_SEARCH}?{urlencode(params)}")
            response.raise_for_status()
    except httpx.HTTPError as error:
        raise RuntimeError("The Ollama model catalog is unavailable") from error
    return _ollama_models_from_html(response.text, role=role)[: min(max(limit, 1), 50)]


async def search_catalog(
    *,
    framework: CatalogFramework,
    role: ProviderRole,
    query: str,
) -> tuple[ProviderType, list[ProviderModel]]:
    if framework == "ollama":
        return provider_for_framework(framework), await search_ollama(role=role, query=query)
    return provider_for_framework(framework), await search_huggingface(role=role, query=query)


def catalog_frameworks(value: str) -> tuple[CatalogFramework, ...]:
    if value == "all":
        return tuple(_FRAMEWORK_PROVIDER)
    if value not in _FRAMEWORK_PROVIDER:
        raise ValueError("Unsupported local catalog framework")
    assert value in _FRAMEWORK_PROVIDER
    return (value,)


def provider_display_name(provider_type: ProviderType, role: ProviderRole) -> str:
    names = {
        ProviderType.HUGGING_FACE_LOCAL: "Hugging Face Transformers · local",
        ProviderType.VLLM: f"vLLM · {role.value} catalog",
        ProviderType.OLLAMA: "Ollama · public library",
        ProviderType.INFINITY: "Infinity · Hugging Face catalog",
    }
    return names[provider_type]
