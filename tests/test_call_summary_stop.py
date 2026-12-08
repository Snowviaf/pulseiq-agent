"""A stop in the middle of a summary (technical notes v0.4, 11.2; expert ruling X71, proof 1).

The real uvicorn, through the Windows service's own ``ServiceRunner``, with a model that never
answers. Summarise now gives 202; then the service is asked to stop, as the service manager asks.

* The stop is not held up by the summary: ``run()`` returns within the grace period.
* Nothing is written for the cancelled attempt: the row stays ``summarising`` with attempt 1, and
  there is no run row (the known gap X71 accepts).
* Within the claim timeout the call cannot be started; past it, ``can_summarise_ind`` is true and
  a new Summarise now (a new service, the same table) claims it as attempt 2 and finishes.
"""

from __future__ import annotations

import socket
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx

from pulseiq_agents.agents.call_summary import workflow
from pulseiq_agents.platform.config import Settings, load_settings
from pulseiq_agents.platform.services import Services
from tests.conftest import settings_document, write_settings
from tests.fakes import InMemoryRunStore, InMemorySummaryStore
from tests.models import ScriptedModel
from tests.support import SettableClock, make_services, make_token
from tests.test_call_summary_api import LONG, REPLY, USER, _fake_crm

sys.path.insert(0, str(Path(__file__).parent.parent / "install" / "windows"))
from service_runner import ServiceRunner

GRACE_SECONDS = 2
BODY: dict[str, Any] = {
    "tenant_id": "STUK",
    "company_code": "STUK",
    "branch_code": "UK",
    "user_id": USER,
    "browser_locale": "en-GB",
    "browser_timezone": "Europe/London",
    "ip_address": "203.0.113.42",
    "transcript_id": LONG,
}


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _settings(tmp_path: Path) -> Settings:
    tmp_path.mkdir(parents=True, exist_ok=True)
    document = settings_document(
        Server={"Host": "127.0.0.1", "HttpPort": _free_port()},
        CallSummary={"SummariesEnabled": True},
        CrmService={"Mode": "Fake"},
    )
    return load_settings(write_settings(tmp_path, document), {})


class Served:
    """The service running on a thread, as pythonservice.exe runs it."""

    def __init__(self, services: Services) -> None:
        self.services = services
        self.runner = ServiceRunner(lambda: services, graceful_seconds=GRACE_SECONDS)
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self._wait_for_health()

    def _run(self) -> None:
        try:
            self.runner.run()
        except BaseException as error:  # noqa: BLE001 - kept for the test to inspect
            self.error = error

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.services.settings.server.http_port}"

    def _wait_for_health(self) -> None:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{self.url}/health", timeout=1).status_code == 200:
                    return
            except httpx.TransportError:
                time.sleep(0.05)
        raise AssertionError("the API did not answer within 15 s")

    def summarise(self) -> httpx.Response:
        return httpx.post(
            f"{self.url}/api/v1/call-summary/calls/summarise",
            json=BODY,
            headers={"Authorization": f"Bearer {make_token(sub=USER)}"},
            timeout=10,
        )

    def stop(self) -> float:
        """Ask for a stop; return how long ``run()`` took to return."""
        started = time.monotonic()
        self.runner.stop()
        self.thread.join(timeout=30)
        return time.monotonic() - started


def _wait(condition: Any, seconds: float = 10) -> None:
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert condition(), "condition not met in time"


def test_a_stop_mid_summary_leaves_the_claim_to_time_out_then_it_can_be_summarised_again(
    tmp_path: Path,
) -> None:
    summaries, runs, clock = InMemorySummaryStore(), InMemoryRunStore(), SettableClock()
    never_answers = ScriptedModel(reply=REPLY, delay_seconds=3600)
    first = Served(
        make_services(
            _settings(tmp_path / "a"),
            clock=clock,
            store=runs,
            model=never_answers,
            summary_store=summaries,
            crm=_fake_crm(),
        )
    )
    assert first.summarise().status_code == 202
    _wait(lambda: never_answers.calls == 1)  # the model call is in progress

    took = first.stop()

    assert not first.thread.is_alive(), "the stop was held up by the summary"
    assert took < GRACE_SECONDS + 3, f"the stop took {took:.1f} s"
    assert first.error is None
    row = summaries.get_summary("STUK", UUID(LONG))
    assert row is not None
    assert (row.status_code, row.attempt_count, row.summary_json) == ("summarising", 1, None)
    assert runs.rows == []  # the cut-off call wrote no run row (the known gap, X71)
    timeout = timedelta(minutes=10)
    assert workflow.wire_status(row, clock.now + timedelta(minutes=9), timeout) == (
        "summarising",
        False,
    )
    assert workflow.wire_status(row, clock.now + timedelta(minutes=11), timeout) == (
        "summarising",
        True,
    )

    # A restarted service, eleven minutes later, with the same table.
    clock.advance(timedelta(minutes=11))
    answers = ScriptedModel(reply=REPLY)
    second = Served(
        make_services(
            _settings(tmp_path / "b"),
            clock=clock,
            store=runs,
            model=answers,
            summary_store=summaries,
            crm=_fake_crm(),
        )
    )
    try:
        assert second.summarise().status_code == 202
        _wait(lambda: summaries.get_summary("STUK", UUID(LONG)).status_code == "ready")  # type: ignore[union-attr]
    finally:
        second.stop()
    row = summaries.get_summary("STUK", UUID(LONG))
    assert row is not None
    assert (row.status_code, row.attempt_count) == ("ready", 2)
    assert len(runs.rows) == 1
