from __future__ import annotations

import json
from pathlib import Path

import pytest

from pulseiq_agents.platform.config import Settings
from pulseiq_agents.platform.errors import SecretDecryptionError
from pulseiq_agents.platform.secrets import (
    CipherError,
    decrypt,
    decrypt_secrets,
    key_from_text,
)
from tests.cipher_helpers import encrypt_for_test

FIXTURES = Path(__file__).parent / "fixtures" / "cipher"
TEST_KEY = "unit-test-key"


def test_decrypts_what_the_cipher_algorithm_encrypts() -> None:
    encrypted = encrypt_for_test("Server=x;Pwd=y", TEST_KEY)

    assert decrypt(encrypted, key_from_text(TEST_KEY)) == "Server=x;Pwd=y"


def test_non_ascii_text_survives() -> None:
    encrypted = encrypt_for_test("Ærø £ ü", TEST_KEY)

    assert decrypt(encrypted, key_from_text(TEST_KEY)) == "Ærø £ ü"


def test_a_leading_byte_order_mark_is_dropped_as_dotnet_does() -> None:
    encrypted = encrypt_for_test("value", TEST_KEY, byte_order_mark=True)

    assert decrypt(encrypted, key_from_text(TEST_KEY)) == "value"


def test_white_space_inside_the_base64_is_ignored() -> None:
    encrypted = encrypt_for_test("value", TEST_KEY)
    wrapped = encrypted[:10] + "\r\n " + encrypted[10:]

    assert decrypt(wrapped, key_from_text(TEST_KEY)) == "value"


def test_wrong_key_is_refused() -> None:
    sample = json.loads((FIXTURES / "dotnet_framework_sample.json").read_text(encoding="utf-8"))

    for item in sample["samples"]:
        with pytest.raises(CipherError):
            decrypt(item["encrypted"], key_from_text("not-the-key"))


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("not base64 !!", "not valid base64"),
        ("AAAA", "too short"),
        ("A" * 44, "too short"),  # 33 bytes: an IV and part of a block
        ("A" * 64, "padding is wrong|not UTF-8"),  # 48 bytes: whole blocks, nonsense
    ],
)
def test_malformed_values_are_refused(value: str, reason: str) -> None:
    with pytest.raises(CipherError, match=reason):
        decrypt(value, key_from_text(TEST_KEY))


def test_empty_key_is_refused() -> None:
    with pytest.raises(CipherError, match="empty"):
        key_from_text("")


def test_matches_dotnet_aes_output() -> None:
    """Values encrypted by .NET Framework's own AES, repeating cipher.cs EncryptWithKey step by step
    in Windows PowerShell 5.1. A cross-check with a real .NET implementation; the parity test below,
    against nova-cipher itself, is separate."""
    sample = json.loads((FIXTURES / "dotnet_framework_sample.json").read_text(encoding="utf-8"))
    key = key_from_text(sample["key_text"])

    assert len(sample["samples"]) == 3
    for item in sample["samples"]:
        assert item["mode"] == "CBC"
        assert item["padding"] == "PKCS7"
        assert decrypt(item["encrypted"], key) == item["plain_text"]


NOVA_CIPHER_SAMPLE = FIXTURES / "nova_cipher_sample.json"


@pytest.mark.skipif(
    not NOVA_CIPHER_SAMPLE.exists(),
    reason="not run: the nova-cipher sample is owed by RJ or DevOps (Q28)",
)
def test_parity_with_nova_cipher() -> None:
    """Expects {"key_text": ..., "samples": [{"encrypted": ..., "plain_text": ...}, ...]},
    each made by `nova-cipher encrypt` with a throwaway key."""
    sample = json.loads(NOVA_CIPHER_SAMPLE.read_text(encoding="utf-8"))
    key = key_from_text(sample["key_text"])

    assert sample["samples"]
    for item in sample["samples"]:
        assert decrypt(item["encrypted"], key) == item["plain_text"]


def _settings_with(settings: Settings, connection: str, api_key: str) -> Settings:
    return settings.model_copy(
        update={
            "database": settings.database.model_copy(update={"connection_string": connection}),
            "model": settings.model.model_copy(update={"api_key": api_key}),
        }
    )


def test_decrypt_secrets_decrypts_both(settings: Settings) -> None:
    configured = _settings_with(
        settings,
        encrypt_for_test("host=db dbname=x", TEST_KEY),
        encrypt_for_test("model-key-value", TEST_KEY),
    )

    secrets = decrypt_secrets(configured, {"ENCRYPTION_KEY": TEST_KEY})

    assert secrets.database_connection_string == "host=db dbname=x"
    assert secrets.model_api_key == "model-key-value"
    assert "model-key-value" not in repr(secrets)


def test_missing_encryption_key_stops_start_up(settings: Settings) -> None:
    with pytest.raises(
        SecretDecryptionError, match="ENCRYPTION_KEY environment variable is not set"
    ):
        decrypt_secrets(settings, {})


def test_wrong_encryption_key_stops_start_up_and_names_the_setting(settings: Settings) -> None:
    configured = _settings_with(
        settings,
        encrypt_for_test("host=db dbname=x", TEST_KEY),
        encrypt_for_test("model-key-value", TEST_KEY),
    )

    with pytest.raises(SecretDecryptionError, match="Database:ConnectionString") as caught:
        decrypt_secrets(configured, {"ENCRYPTION_KEY": "wrong-key"})

    assert "host=db" not in str(caught.value)
