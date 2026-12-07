"""Runs the pulseiq-agents API until asked to stop: the part of the Windows service that does work.

Kept apart from the pywin32 service class (``pulseiq_agents_service.py``) so that the unit run can
start and stop it without Windows' service manager.

* ``run()`` builds the services exactly as ``pulseiq-agents serve`` does, then runs uvicorn on the
  calling thread until ``stop()`` is called. It blocks.
* ``stop()`` may be called from any thread (the service manager calls it on its own). It sets
  uvicorn's ``should_exit``: uvicorn stops accepting connections, lets requests in flight finish
  (at most ``graceful_seconds``), then runs the application's shutdown (connections closed, traces
  flushed). That is a clean stop.
* ``run()`` raises :class:`ServiceEndedError` if the API ends without a stop request, or cannot
  start: the service host then ends the process, so Windows' recovery actions restart it.

uvicorn installs signal handlers only on Python's main thread (``uvicorn/server.py``
``capture_signals``); under ``pythonservice.exe`` this code runs on the service's own thread, so
the service manager's stop request is the only way in, as intended.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

import uvicorn

from pulseiq_agents.api.app import create_app
from pulseiq_agents.platform.config import SETTINGS_FILE_NAME
from pulseiq_agents.platform.services import Services
from pulseiq_agents.platform.startup import build_services

GRACEFUL_SECONDS = 10
"""How long requests in flight may take to finish after a stop request."""


class ServiceEndedError(RuntimeError):
    """The API ended, or could not start, without a stop request."""


def services_from_folder(root: Path) -> Callable[[], Services]:
    """The real services: ``appsettings.json`` in the service's folder, as ``serve`` reads it."""
    return lambda: build_services(root / SETTINGS_FILE_NAME)


class ServiceRunner:
    def __init__(
        self, build: Callable[[], Services], *, graceful_seconds: int = GRACEFUL_SECONDS
    ) -> None:
        self._build = build
        self._graceful_seconds = graceful_seconds
        self._lock = threading.Lock()
        self._stop_requested = threading.Event()
        self._server: uvicorn.Server | None = None

    @property
    def stop_requested(self) -> bool:
        return self._stop_requested.is_set()

    def run(self) -> None:
        """Serve until :meth:`stop`. Raises :class:`ServiceEndedError` on any other ending."""
        services = self._build()
        settings = services.settings.server
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(services),
                host=settings.host,
                port=settings.http_port,
                log_config=None,  # our own logging; uvicorn must not replace it
                access_log=False,  # the request envelope writes the request line
                server_header=False,
                timeout_graceful_shutdown=self._graceful_seconds,
            )
        )
        with self._lock:
            if self._stop_requested.is_set():
                return  # asked to stop while the services were being built
            self._server = server
        try:
            server.run()
        except SystemExit as error:  # uvicorn exits this way when it cannot start (port in use)
            raise ServiceEndedError("the API could not start") from error
        if not self._stop_requested.is_set():
            raise ServiceEndedError("the API ended without a stop request")

    def stop(self) -> None:
        """Ask the API to stop cleanly. Returns at once; :meth:`run` returns when it has stopped."""
        with self._lock:
            self._stop_requested.set()
            if self._server is not None:
                self._server.should_exit = True
