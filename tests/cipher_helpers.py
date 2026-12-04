"""Test-only: the ENCRYPT half of the Nova cipher, to make values for tests.

The service holds only the decrypt half. This repeats ``EncryptWithKey`` in ``cipher.cs`` (lines
105-124) so tests can make inputs. Agreement with real .NET output is shown separately, by the
fixtures in ``tests/fixtures/cipher``, never by this helper.
"""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from pulseiq_agents.platform.secrets import key_from_text


def encrypt_for_test(plain_text: str, key_text: str, *, byte_order_mark: bool = False) -> str:
    key = key_from_text(key_text)
    iv = os.urandom(16)
    data = plain_text.encode("utf-8-sig" if byte_order_mark else "utf-8")
    padder = padding.PKCS7(128).padder()
    padded = padder.update(data) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return base64.b64encode(iv + encryptor.update(padded) + encryptor.finalize()).decode("ascii")
