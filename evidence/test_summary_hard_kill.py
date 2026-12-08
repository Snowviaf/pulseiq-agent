"""A hard kill in the middle of a summary, on a real database (technical notes v0.4, 11.2;
expert ruling X71, proof 2).

A child process claims a transcript and starts summarising it; once it has said so, it is killed
outright (``Popen.kill``: TerminateProcess on Windows, SIGKILL elsewhere), so nothing of the
service's own shutdown runs. The row must be left ``summarising`` at attempt 1; it must not be
claimable within the claim timeout, and must be claimable once past it (attempt 2). The claim
timeout here is the configured default, 10 minutes, applied by moving "now" forward.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest

from evidence.items import setting_for
from evidence.test_database import DIALECT_CASES, _require_service_login_on_mssql, _store
from evidence.test_summary_table import TEST_TENANT, _claim, _remove_test_rows
from pulseiq_agents.platform.config import DbType
from pulseiq_agents.platform.db.interface import ClaimResult
from pulseiq_agents.platform.ids import new_id

REPOSITORY = Path(__file__).parent.parent


@pytest.mark.parametrize(("db_type", "item"), DIALECT_CASES)
def test_a_hard_kill_mid_summary_leaves_the_claim_to_time_out(
    db_type: DbType, item: str, record_property: Callable[[str, object], None]
) -> None:
    store = _store(db_type, setting_for(item))
    _require_service_login_on_mssql(db_type, store)
    _remove_test_rows(store)
    transcript_id = new_id()
    child = subprocess.Popen(  # noqa: S603 - fixed arguments, this interpreter, no shell
        [sys.executable, "-m", "evidence.hard_kill_child", db_type, item, str(transcript_id)],
        cwd=REPOSITORY,
        env=os.environ.copy(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        line = child.stdout.readline().strip()
        assert line == "CLAIMED", (line, child.stderr.read() if child.poll() is not None else "")
        child.kill()
        child.wait(timeout=30)

        row = store.get_summary(TEST_TENANT, transcript_id)
        assert row is not None
        assert (row.status_code, row.attempt_count, row.summary_json) == ("summarising", 1, None)
        assert (
            store.claim_summary(_claim(transcript_id, row.claimed_on + timedelta(minutes=9)))
            is None
        )
        past = row.claimed_on + timedelta(minutes=10, seconds=1)
        assert store.claim_summary(_claim(transcript_id, past)) == ClaimResult(
            lock_ver=1, attempt_count=2
        )
        record_property("evidence_note", "hard kill mid-summary leaves the claim to time out")
    finally:
        if child.poll() is None:
            child.kill()
        _remove_test_rows(store)
