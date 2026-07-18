"""Small, non-logging helpers for encrypted provider credentials.

The application configuration layer is responsible for supplying a Fernet key.
Keeping that concern out of this module lets callers use the same primitive for
database-backed secrets, test fixtures, or a future external secret store.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken


class CredentialEncryptionError(ValueError):
    """Raised when a credential cannot be encrypted with the supplied key."""


class CredentialDecryptionError(ValueError):
    """Raised when an encrypted credential cannot be decrypted safely."""


class CredentialCipher:
    """Fernet-backed credential encryption without exposing values in errors.

    Instances are deliberately created from a caller-provided key.  This avoids
    module-level configuration and makes accidental key generation on process
    restart impossible.
    """

    def __init__(self, key: str | bytes) -> None:
        try:
            self._fernet = Fernet(key.encode("utf-8") if isinstance(key, str) else key)
        except (TypeError, ValueError) as error:
            raise CredentialEncryptionError("Credential encryption key is invalid") from error

    @staticmethod
    def generate_key() -> str:
        """Generate a URL-safe Fernet key suitable for an external secret setting."""

        return Fernet.generate_key().decode("ascii")

    def encrypt(self, plaintext: str) -> str:
        """Encrypt plaintext and return an ASCII-safe token for persistent storage."""

        if not isinstance(plaintext, str):
            raise CredentialEncryptionError("Credential plaintext must be a string")
        try:
            return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")
        except (TypeError, UnicodeError, ValueError) as error:
            raise CredentialEncryptionError("Credential could not be encrypted") from error

    def decrypt(self, token: str) -> str:
        """Decrypt a stored token without returning token details in failure messages."""

        if not isinstance(token, str):
            raise CredentialDecryptionError("Encrypted credential is invalid")
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeError, ValueError, TypeError) as error:
            raise CredentialDecryptionError(
                "Encrypted credential is invalid or cannot be decrypted"
            ) from error


def encrypt_secret(plaintext: str, *, key: str | bytes) -> str:
    """Encrypt one credential with a caller-owned Fernet key."""

    return CredentialCipher(key).encrypt(plaintext)


def decrypt_secret(token: str, *, key: str | bytes) -> str:
    """Decrypt one credential with a caller-owned Fernet key."""

    return CredentialCipher(key).decrypt(token)


def mask_secret(
    value: str | None,
    *,
    visible_suffix_characters: int = 4,
    minimum_mask_characters: int = 8,
    mask_character: str = "•",
) -> str:
    """Return a fixed-width hint without revealing a short secret in full.

    The returned value intentionally does not reveal the original secret length.
    For short values, no suffix is shown at all.  The function is presentation
    only; encrypted values must still never be returned to API callers.
    """

    if visible_suffix_characters < 0:
        raise ValueError("visible_suffix_characters must not be negative")
    if minimum_mask_characters < 1:
        raise ValueError("minimum_mask_characters must be at least one")
    if len(mask_character) != 1:
        raise ValueError("mask_character must contain exactly one character")
    if not value:
        return ""

    # Do not disclose most (or all) of a short credential merely to provide a
    # convenient UI hint.  Real provider credentials are longer than the
    # suffix size; shorter test/malformed values receive no suffix.
    suffix_length = visible_suffix_characters if len(value) > visible_suffix_characters else 0
    suffix = value[-suffix_length:] if suffix_length else ""
    return f"{mask_character * minimum_mask_characters}{suffix}"
