"""The ``pulseiq-agents`` command.

    pulseiq-agents serve                 run the API (what the Windows service runs)
    pulseiq-agents migrate               apply this service's scripts (Postgres and MariaDB only)

Every command takes ``--settings PATH`` (default: ``appsettings.json`` in the current folder).
Exit codes: 0 success, 1 the work failed, 2 the command could not start (configuration, secrets,
database).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import uvicorn

from pulseiq_agents.api.app import create_app
from pulseiq_agents.platform.config import SETTINGS_FILE_NAME, load_settings
from pulseiq_agents.platform.db.migrate import migration_runner, run_migrations
from pulseiq_agents.platform.errors import StartupError
from pulseiq_agents.platform.logs import configure_logging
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

    migrate = commands.add_parser(
        "migrate",
        help="apply migration scripts on Postgres or MariaDB (refused on MSSQL); needs "
        "PULSEIQ_AGENTS_ADMIN_CONNECTION_STRING",
    )
    migrate.set_defaults(handler=_migrate)
    return parser


def _serve(arguments: argparse.Namespace) -> int:
    services = build_services(arguments.settings)
    server = services.settings.server
    uvicorn.run(  # the application's lifespan closes connections and flushes traces on stop
        create_app(services),
        host=server.host,
        port=server.http_port,
        log_config=None,  # our own logging; uvicorn must not replace it
        access_log=False,  # the request envelope writes the request line, without query strings
        server_header=False,
    )
    return EXIT_OK


def _migrate(arguments: argparse.Namespace) -> int:
    settings = load_settings(arguments.settings or Path.cwd() / SETTINGS_FILE_NAME, os.environ)
    configure_logging(settings.logging, to_file=False)
    db_type = settings.database.db_type
    runner = migration_runner(db_type, os.environ)
    try:
        applied = run_migrations(db_type, runner)
    except Exception as error:  # noqa: BLE001 - report any driver failure plainly, then exit 1
        print(f"Migration failed: {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_FAILED
    if applied:
        for name in applied:
            print(f"applied: {name}")
    else:
        print("nothing to apply: every script is already in the journal")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
