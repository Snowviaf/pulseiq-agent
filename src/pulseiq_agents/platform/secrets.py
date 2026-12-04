"""The decrypt half of the Nova cipher, and the start-up step that decrypts every secret.

The algorithm is ``DecryptWithKey`` in ``Nova.Shared/Security/cipher.cs`` (lines 126-154):

* key: SHA-256 of the UTF-8 bytes of the ``ENCRYPTION_KEY`` environment variable (that name, as
  ``CipherService.cs`` line 11 uses; not the class's older default ``DB_ENCRYPTION_KEY``);
* stored value: base64; after decoding, the first 16 bytes are the IV, the rest the cipher text;
* AES-256 in CBC mode with PKCS7 padding (``Aes.Create()`` defaults, confirmed by the .NET sample in
  ``tests/fixtures/cipher``);
* plain text: UTF-8. .NET's ``StreamReader`` drops a leading byte order mark, so this does too.

This cipher has no integrity check: a wrong key usually fails on the padding, but can produce
garbage instead. Start-up therefore also opens the database connection with the decrypted string,
so a wrong key stops the service either way.

A secret's value is never logged or put in an error message; only the setting's name is.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from pulseiq_agents.platform.config import Settings
from pulseiq_agents.platform.errors import SecretDecryptionError

ENCRYPTION_KEY_VARIABLE = "ENCRYPTION_KEY"
ADMIN_CONNECTION_STRING_VARIABLE = "PULSEIQ_AGENTS_ADMIN_CONNECTION_STRING"
"""Encrypted connection string for ``pulseiq-agents migrate`` only. Never in the settings file."""

_IV_LENGTH = 16
_BLOCK_BITS = 128
_BYTE_ORDER_MARK = "﻿"


class CipherError(ValueError):
    """A value could not be decrypted. Says why, never what the value was."""


def key_from_text(key_text: str) -> bytes:
    """The 32-byte AES key: SHA-256 of the UTF-8 bytes of the key text (``cipher.cs`` line 102)."""
    if not key_text:
        raise CipherError("the encryption key is empty")
    return hashlib.sha256(key_text.encode("utf-8")).digest()


def decrypt(encrypted: str, key: bytes) -> str:
    """Decrypt one Nova-cipher value."""
    compact = "".join(encrypted.split())  # .NET's FromBase64String ignores white space too
    try:
        data = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as error:
        raise CipherError("the value is not valid base64") from error
    cipher_text = data[_IV_LENGTH:]
    if len(data) <= _IV_LENGTH or len(cipher_text) % (_BLOCK_BITS // 8) != 0:
        raise CipherError("the value is too short or not a whole number of AES blocks")
    decryptor = Cipher(algorithms.AES(key), modes.CBC(data[:_IV_LENGTH])).decryptor()
    padded = decryptor.update(cipher_text) + decryptor.finalize()
    unpadder = padding.PKCS7(_BLOCK_BITS).unpadder()
    try:
        plain = unpadder.update(padded) + unpadder.finalize()
    except ValueError as error:
        raise CipherError("the padding is wrong, which usually means the wrong key") from error
    try:
        text = plain.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CipherError(
            "the result is not UTF-8 text, which usually means the wrong key"
        ) from error
    return text.removeprefix(_BYTE_ORDER_MARK)


@dataclass(frozen=True)
class Secrets:
    """Decrypted secrets. ``repr`` never shows them."""

    database_connection_string: str = field(repr=False)
    model_api_key: str = field(repr=False)


def decrypt_secrets(settings: Settings, environment: Mapping[str, str]) -> Secrets:
    """Decrypt every secret the service holds. Any failure stops start-up."""
    key = encryption_key(environment)
    return Secrets(
        database_connection_string=decrypt_setting(
            settings.database.connection_string, key, "Database:ConnectionString"
        ),
        model_api_key=decrypt_setting(settings.model.api_key, key, "Model:ApiKey"),
    )


def encryption_key(environment: Mapping[str, str]) -> bytes:
    """The AES key from ``ENCRYPTION_KEY``, or a start-up error if it is not set."""
    key_text = environment.get(ENCRYPTION_KEY_VARIABLE, "")
    if not key_text:
        raise SecretDecryptionError(
            f"The {ENCRYPTION_KEY_VARIABLE} environment variable is not set. "
            "Set it machine-wide (setx /M) and restart the service."
        )
    return key_from_text(key_text)


def decrypt_setting(encrypted: str, key: bytes, setting_name: str) -> str:
    """Decrypt one setting; the error names the setting, never its value."""
    try:
        value = decrypt(encrypted, key)
    except CipherError as error:
        raise SecretDecryptionError(
            f"{setting_name} could not be decrypted with {ENCRYPTION_KEY_VARIABLE}: {error}. "
            "Check that ENCRYPTION_KEY is the key nova-cipher used for this value."
        ) from error
    if not value.strip():
        raise SecretDecryptionError(f"{setting_name} decrypted to an empty value.")
    return value
