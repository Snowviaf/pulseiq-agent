"""The evidence run fails, and names what is missing, when a setting is missing.

Runs ``pytest evidence`` in a separate process with the setting removed, so the evidence run can
never quietly turn back into skips. Needs no database: a missing setting fails before any
connection is attempted.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).parent.parent
SETTINGS = ("PULSEIQ_TEST_POSTGRES", "PULSEIQ_TEST_MARIADB", "PULSEIQ_TEST_MSSQL")


def _evidence_run(items: str) -> subprocess.CompletedProcess[str]:
    environment = {key: value for key, value in os.environ.items() if key not in SETTINGS}
    return subprocess.run(  # noqa: S603 - fixed arguments, no shell
        [sys.executable, "-m", "pytest", "evidence", "--items", items, "-p", "no:cacheprovider"],
        cwd=REPOSITORY,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


@pytest.mark.parametrize(
    ("item", "missing", "summary"),
    [
        ("postgres", "PULSEIQ_TEST_POSTGRES", "postgres  FAILED: missing PULSEIQ_TEST_POSTGRES"),
        ("mariadb", "PULSEIQ_TEST_MARIADB", "mariadb   FAILED: missing PULSEIQ_TEST_MARIADB"),
        ("mssql", "PULSEIQ_TEST_MSSQL", "mssql     FAILED: missing PULSEIQ_TEST_MSSQL"),
    ],
)
def test_a_missing_database_setting_fails_the_evidence_run_and_names_it(
    item: str, missing: str, summary: str
) -> None:
    result = _evidence_run(item)

    assert result.returncode == 1, result.stdout
    assert f"MISSING: {missing} is not set" in result.stdout
    assert summary in result.stdout
    assert "4 failed" in result.stdout  # 2 for the run table, 2 for the summary table
    assert "skipped" not in result.stdout


def test_a_missing_cipher_sample_fails_the_evidence_run_and_names_it() -> None:
    if (REPOSITORY / "evidence" / "fixtures" / "nova_cipher_sample.json").exists():
        pytest.fail("the nova-cipher sample now exists: drop this test, the evidence run passes")

    result = _evidence_run("cipher")

    assert result.returncode == 1, result.stdout
    assert "MISSING: evidence/fixtures/nova_cipher_sample.json is not set" in result.stdout
    assert "cipher    FAILED: missing evidence/fixtures/nova_cipher_sample.json" in result.stdout
    assert "skipped" not in result.stdout


def test_the_unit_run_does_not_collect_the_evidence_folder() -> None:
    import tomllib

    config = tomllib.loads((REPOSITORY / "pyproject.toml").read_text(encoding="utf-8"))

    assert config["tool"]["pytest"]["ini_options"]["testpaths"] == ["tests"]
