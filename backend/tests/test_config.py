from __future__ import annotations

import pytest
from app.core.config import Settings
from pydantic import SecretStr, ValidationError


def test_non_development_requires_a_jwt_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="production")


def test_short_jwt_secret_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(jwt_secret_key=SecretStr("too-short"))


def test_demo_seed_is_rejected_outside_development() -> None:
    with pytest.raises(ValidationError):
        Settings(
            environment="staging",
            jwt_secret_key=SecretStr("a" * 32),
            seed_demo_users=True,
        )


def test_langfuse_requires_explicit_private_destination_and_credentials() -> None:
    with pytest.raises(ValidationError):
        Settings(langfuse_enabled=True)

    settings = Settings(
        langfuse_enabled=True,
        langfuse_host="https://langfuse.private.example",
        langfuse_public_key=SecretStr("pk-lf-private"),
        langfuse_secret_key=SecretStr("sk-lf-private"),
    )

    assert settings.langfuse_enabled is True


def test_langfuse_requires_https_outside_development() -> None:
    with pytest.raises(ValidationError):
        Settings(
            environment="staging",
            jwt_secret_key=SecretStr("a" * 32),
            credential_encryption_key=SecretStr("development-only-placeholder"),
            langfuse_enabled=True,
            langfuse_host="http://langfuse.internal",
            langfuse_public_key=SecretStr("pk-lf-private"),
            langfuse_secret_key=SecretStr("sk-lf-private"),
        )


def test_local_runtime_allowlist_is_normalized_and_rejects_unknown_values() -> None:
    settings = Settings(local_runtime_allowlist=" ollama, INFINITY,ollama ")

    assert settings.parsed_local_runtime_allowlist == frozenset({"ollama", "infinity"})

    with pytest.raises(ValidationError):
        Settings(local_runtime_allowlist="ollama,unexpected_runtime")
