"""The Windows service host (install/windows): the clean stop, and what happens on any other ending.

The service manager itself is not in the unit run (installing a service needs an elevated prompt);
``install/windows/check-service.ps1`` gives that evidence on the box. Here the runner is driven
directly, on a thread, as pythonservice.exe drives it.
"""

from __future__ import annotations

import logging
import socket
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from pulseiq_agents.platform.config import Settings, load_settings
from pulseiq_agents.platform.services import Services
from tests.conftest import settings_document, write_settings
from tests.support import make_services

WINDOWS_HOST = Path(__file__).parent.parent / "install" / "windows"
sys.path.insert(0, str(WINDOWS_HOST))

from service_runner import ServiceEndedError, ServiceRunner  # noqa: E402


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
def local_settings(tmp_path: Path) -> Settings:
    document = settings_document(Server={"Host": "127.0.0.1", "HttpPort": _free_port()})
    return load_settings(write_settings(tmp_path, document), {})


class Started:
    def __init__(self, runner: ServiceRunner, services: Services) -> None:
        self.runner, self.services = runner, services
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, name="service-thread", daemon=True)

    def _run(self) -> None:
        try:
            self.runner.run()
        except BaseException as error:  # noqa: BLE001 - kept for the test to inspect
            self.error = error

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.services.settings.server.http_port}"


@pytest.fixture
def started(local_settings: Settings) -> Iterator[Started]:
    services = make_services(local_settings)
    run = Started(ServiceRunner(lambda: services, graceful_seconds=2), services)
    run.thread.start()
    _wait_for_health(run.url)
    yield run
    run.runner.stop()
    run.thread.join(timeout=15)


def _wait_for_health(url: str) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{url}/health", timeout=1).status_code == 200:
                return
        except httpx.TransportError:
            time.sleep(0.1)
    raise AssertionError("the API did not answer within 15 s")


def test_a_stop_request_shuts_the_api_down_cleanly(started: Started) -> None:
    assert started.services.http_client.is_closed is False

    started.runner.stop()  # what SvcStop calls, from the service manager's thread
    started.thread.join(timeout=15)

    assert not started.thread.is_alive(), "run() did not return after the stop request"
    assert started.error is None  # a requested stop is not a failure
    assert started.services.http_client.is_closed  # the application's shutdown ran
    with pytest.raises(httpx.TransportError):
        httpx.get(f"{started.url}/health", timeout=1)  # and the port is closed


def test_a_stop_request_before_the_api_starts_means_it_never_listens(
    local_settings: Settings,
) -> None:
    services = make_services(local_settings)
    run = Started(ServiceRunner(lambda: services), services)
    run.runner.stop()

    run.thread.start()
    run.thread.join(timeout=10)

    assert not run.thread.is_alive(), "run() served although the stop came first"
    assert run.error is None
    with pytest.raises(httpx.TransportError):
        httpx.get(f"http://127.0.0.1:{local_settings.server.http_port}/health", timeout=1)


def test_the_api_ending_without_a_stop_request_is_a_failure(started: Started) -> None:
    server = started.runner._server  # simulate uvicorn ending on its own
    assert server is not None
    server.should_exit = True
    started.thread.join(timeout=15)

    assert isinstance(started.error, ServiceEndedError)


def test_a_port_in_use_is_a_failure(local_settings: Settings) -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", local_settings.server.http_port))
        taken.listen()
        runner = ServiceRunner(lambda: make_services(local_settings))

        with pytest.raises(ServiceEndedError):
            runner.run()


# --- the service class: a failure is recorded by type and place, then the process ends ---------


def test_a_failure_is_recorded_by_type_and_place_only_then_the_process_ends(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import pulseiq_agents_service as host

    event_log: list[str] = []
    exits: list[int] = []
    monkeypatch.setattr(host.servicemanager, "LogErrorMsg", event_log.append)
    monkeypatch.setattr(host.logging, "shutdown", lambda: None)
    monkeypatch.setattr(host.os, "_exit", exits.append)
    secret = "a prompt the model was given"

    def fail() -> None:
        raise ValueError(secret)

    try:
        fail()
    except ValueError as error:
        with caplog.at_level(logging.ERROR, logger="pulseiq_agents.service"):
            host.end_process_after_failure(error)

    assert exits == [1]
    assert len(event_log) == 1
    assert "builtins.ValueError" in event_log[0]
    assert "test_windows_service.py" in event_log[0]  # the place: file, line, function
    records: list[Any] = caplog.records
    assert [record.error_type for record in records] == ["builtins.ValueError"]
    everything = event_log[0] + caplog.text + repr([vars(record) for record in records])
    assert secret not in everything
    assert "Traceback" not in everything


def test_registration_is_automatic_with_restarts_inside_a_minute() -> None:
    import pulseiq_agents_service as host

    assert host.SERVICE_NAME == "pulseiq-agents"
    # X54: Windows uses the last action for every failure after the listed ones, so every delay,
    # the last included, is 10 s: check 3 holds however often the process already ended that day.
    assert len(host.RESTART_DELAYS_MS) == 3
    assert all(delay == 10_000 for delay in host.RESTART_DELAYS_MS)
    assert Path(__file__).parent.parent == host.ROOT  # appsettings.json and logs/ live here
