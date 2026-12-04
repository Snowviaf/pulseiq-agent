"""Start-up refuses to start on a bad secret; the command reports it and exits 2."""

from __future__ import annotations

from pathlib import Path

import pytest

from pulseiq_agents.cli.main import EXIT_CANNOT_START, main
from pulseiq_agents.platform.errors import SecretDecryptionError
from pulseiq_agents.platform.startup import build_services
from tests.cipher_helpers import encrypt_for_test
from tests.conftest import settings_document, write_settings

KEY = "start-up-test-key"


def _settings_file(tmp_path: Path) -> Path:
    document = settings_document(
        Database={"ConnectionString": encrypt_for_test("host=db.test dbname=nova", KEY)},
        Model={"ApiKey": encrypt_for_test("model-key", KEY)},
        Logging={"Directory": str(tmp_path / "logs")},
    )
    return write_settings(tmp_path, document)


def test_wrong_encryption_key_stops_the_service_starting(tmp_path: Path) -> None:
    with pytest.raises(SecretDecryptionError):
        build_services(
            _settings_file(tmp_path), {"ENCRYPTION_KEY": "not-the-key"}, log_to_file=False
        )


def test_missing_encryption_key_stops_the_service_starting(tmp_path: Path) -> None:
    with pytest.raises(SecretDecryptionError):
        build_services(_settings_file(tmp_path), {}, log_to_file=False)


def test_serve_exits_2_with_a_clear_message_on_a_wrong_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ENCRYPTION_KEY", "not-the-key")

    exit_code = main(["--settings", str(_settings_file(tmp_path)), "serve"])

    assert exit_code == EXIT_CANNOT_START
    error_output = capsys.readouterr().err
    assert "cannot start" in error_output
    assert "Database:ConnectionString could not be decrypted" in error_output
