"""Evidence item ``cipher``: parity with the Nova cipher as nova-cipher itself encrypts.

Needs ``evidence/fixtures/nova_cipher_sample.json``, made by ``nova-cipher encrypt`` with a
throwaway key (owed by RJ or DevOps, Q28)::

    {"key_text": "...", "samples": [{"encrypted": "...", "plain_text": "..."}, ...]}

Without it the test FAILS and says so; it never skips. The cross-check against .NET Framework's own
AES needs nothing from outside and stays in the unit run (``tests/test_secrets.py``).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evidence.items import setting_for
from pulseiq_agents.platform.secrets import decrypt, key_from_text


@pytest.mark.evidence("cipher")
def test_parity_with_nova_cipher() -> None:
    sample = json.loads(Path(setting_for("cipher")).read_text(encoding="utf-8"))
    key = key_from_text(sample["key_text"])

    assert sample["samples"], "the sample file holds no samples"
    for item in sample["samples"]:
        assert decrypt(item["encrypted"], key) == item["plain_text"]
