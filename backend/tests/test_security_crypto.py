from __future__ import annotations

import pytest
from app.security.crypto import (
    CredentialCipher,
    CredentialDecryptionError,
    CredentialEncryptionError,
    decrypt_secret,
    encrypt_secret,
    mask_secret,
)


def test_credential_cipher_round_trip_and_helper_functions() -> None:
    key = CredentialCipher.generate_key()
    cipher = CredentialCipher(key)

    encrypted = cipher.encrypt("provider-api-key-9X2Q")

    assert encrypted != "provider-api-key-9X2Q"
    assert cipher.decrypt(encrypted) == "provider-api-key-9X2Q"
    assert decrypt_secret(encrypt_secret("secret", key=key), key=key) == "secret"


def test_decryption_failure_has_no_token_or_secret_in_its_message() -> None:
    first_cipher = CredentialCipher(CredentialCipher.generate_key())
    second_cipher = CredentialCipher(CredentialCipher.generate_key())
    encrypted = first_cipher.encrypt("private-provider-token")

    with pytest.raises(CredentialDecryptionError) as error:
        second_cipher.decrypt(encrypted)

    assert encrypted not in str(error.value)
    assert "private-provider-token" not in str(error.value)


def test_invalid_key_is_rejected_without_echoing_it() -> None:
    with pytest.raises(CredentialEncryptionError) as error:
        CredentialCipher("not-a-fernet-key")

    assert "not-a-fernet-key" not in str(error.value)


def test_mask_secret_hides_length_and_does_not_reveal_short_values() -> None:
    assert mask_secret("provider-api-key-9X2Q") == "••••••••9X2Q"
    assert mask_secret("abc") == "••••••••"
    assert mask_secret("a") == "••••••••"
    assert mask_secret(None) == ""


def test_mask_secret_argument_validation() -> None:
    with pytest.raises(ValueError):
        mask_secret("secret", visible_suffix_characters=-1)
    with pytest.raises(ValueError):
        mask_secret("secret", minimum_mask_characters=0)
    with pytest.raises(ValueError):
        mask_secret("secret", mask_character="xx")
