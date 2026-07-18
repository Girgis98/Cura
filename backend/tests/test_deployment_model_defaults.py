from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_compose_defaults_use_the_requested_vllm_models() -> None:
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")

    assert 'profiles: ["local-vllm"]' in compose
    assert "${VLLM_CHAT_MODEL:-Qwen/Qwen3.5-0.8B}" in compose
    assert "${VLLM_CHAT_GPU_MEMORY_UTILIZATION:-0.24}" in compose
    assert '"--enforce-eager"' in compose
    assert "${VLLM_EMBEDDING_MODEL:-Alibaba-NLP/gte-Qwen2-1.5B-instruct}" in compose
    assert "${VLLM_EMBEDDING_MAX_MODEL_LEN:-8192}" in compose
    assert "HF_HOME: /opt/infinity-cache/huggingface" in compose
    assert "HF_HUB_CACHE: /opt/infinity-cache/huggingface/hub" in compose
    assert "infinity_model_cache:/opt/infinity-cache" in compose
    assert "infinity:" in compose
    assert 'profiles: ["local-embeddings"]' in compose
    assert "condition: service_healthy" in compose
    assert "infinity:\n        condition: service_healthy" not in compose


def test_ollama_default_is_initialized_by_compose() -> None:
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    example = (ROOT / ".env.example").read_text(encoding="utf-8")

    assert (
        "OLLAMA_DEFAULT_MODEL: ${OLLAMA_DEFAULT_MODEL:-hf.co/unsloth/Qwen3.5-0.8B-GGUF:Q4_K_M}"
        in compose
    )
    assert "OLLAMA_KEEP_ALIVE: ${OLLAMA_KEEP_ALIVE:-0}" in compose
    assert "OLLAMA_MAX_LOADED_MODELS: ${OLLAMA_MAX_LOADED_MODELS:-1}" in compose
    assert 'entrypoint: ["/bin/sh", "-c"]' in compose
    assert 'ollama pull \\"$${OLLAMA_DEFAULT_MODEL}\\"' in compose
    assert "# OLLAMA_DEFAULT_MODEL=hf.co/unsloth/Qwen3.5-0.8B-GGUF:Q4_K_M" in example
    assert "# COMPOSE_PROFILES=ollama,local-vllm" in example
