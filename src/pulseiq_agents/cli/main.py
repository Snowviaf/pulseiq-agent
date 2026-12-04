"""The ``pulseiq-agents`` command.

    pulseiq-agents serve                 run the API (what the Windows service runs)

Every command takes ``--settings PATH`` (default: ``appsettings.json`` in the current folder).
Exit codes: 0 success, 1 the work failed, 2 the command could not start (configuration, secrets,
database).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import uvicorn

from pulseiq_agents.api.app import create_app
from pulseiq_agents.platform.errors import StartupError
from pulseiq_agents.platform.startup import build_services

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_CANNOT_START = 2


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point of the ``pulseiq-agents`` script."""
    arguments = _parser().parse_args(argv)
    try:
        return int(arguments.handler(arguments))
    except StartupError as error:
        print(f"pulseiq-agents cannot start: {error}", file=sys.stderr)
        return EXIT_CANNOT_START


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pulseiq-agents")
    parser.add_argument("--settings", type=Path, default=None, help="path to appsettings.json")
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="run the API")
    serve.set_defaults(handler=_serve)
    return parser


def _serve(arguments: argparse.Namespace) -> int:
    services = build_services(arguments.settings)
    server = services.settings.server
    try:
        uvicorn.run(
            create_app(services),
            host=server.host,
            port=server.http_port,
            log_config=None,  # our own logging; uvicorn must not replace it
            access_log=False,  # the request envelope writes the request line, without query strings
            server_header=False,
        )
    finally:
        services.telemetry.shutdown()
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
