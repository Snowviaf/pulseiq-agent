"""The ``pulseiq-agents`` command.

    pulseiq-agents serve                 run the API (what the Windows service runs)
    pulseiq-agents run diagnostics       one model check as a scheduled program (caller "job")
    pulseiq-agents run call-summary      summarise one transcript read from standard input (the
                                         pipeline's step 3; exit codes in cli/call_summary.py)
    pulseiq-agents golden-set            score the call summary agent on the golden set (STUK)
    pulseiq-agents purge                 delete run rows older than Retention:RunDays now
    pulseiq-agents migrate               apply this service's scripts (Postgres and MariaDB only)

Every command takes ``--settings PATH`` (default: ``appsettings.json`` in the current folder).
Exit codes: 0 success, 1 the work failed, 2 the command could not start (configuration, secrets,
database).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import uvicorn

from pulseiq_agents.agents import diagnostics
from pulseiq_agents.api.app import create_app
from pulseiq_agents.cli import golden_set
from pulseiq_agents.cli.call_summary import run_call_summary
from pulseiq_agents.platform.config import SERVICE_NAME, SETTINGS_FILE_NAME, load_settings
from pulseiq_agents.platform.db.migrate import migration_runner, run_migrations
from pulseiq_agents.platform.errors import ModelCallError, StartupError
from pulseiq_agents.platform.ids import new_correlation_id
from pulseiq_agents.platform.logs import CORRELATION_ID, configure_logging
from pulseiq_agents.platform.run_context import JOB_USER_CODE, RunContext
from pulseiq_agents.platform.services import Services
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

    run = commands.add_parser("run", help="run an agent as a scheduled program (no signed-in user)")
    run.add_argument(
        "agent",
        choices=["diagnostics", "call-summary"],
        help="the agent to run; call-summary reads its transcript as JSON on standard input",
    )
    run.set_defaults(handler=_run_agent)

    golden = commands.add_parser(
        "golden-set", help="run the call summary agent over the golden set and report the scores"
    )
    golden.add_argument(
        "--folder", type=Path, default=None, help="default: CallSummary:GoldenSetFolder"
    )
    golden.add_argument("--report", type=Path, default=None, help="also write the report as JSON")
    golden.set_defaults(handler=_golden_set)

    purge = commands.add_parser("purge", help="delete run rows older than Retention:RunDays now")
    purge.set_defaults(handler=_purge)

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


def _run_agent(arguments: argparse.Namespace) -> int:
    """Run an agent with no signed-in user: tenant context from ``ServiceIdentity``, user
    ``AICALLPIPE``, the service name in ``updated_at``. Calls no NovaDhruv API."""
    services = build_services(arguments.settings)
    try:
        if arguments.agent == "call-summary":
            return asyncio.run(_run_call_summary(services))
        return asyncio.run(_run_diagnostics(services))
    finally:
        services.purger.wait(timeout_seconds=300)  # let a started purge finish before exiting


async def _run_diagnostics(services: Services) -> int:
    identity = services.settings.service_identity
    correlation_id = new_correlation_id()
    CORRELATION_ID.set(correlation_id)
    context = RunContext(
        tenant_id=identity.tenant_id,
        company_code=identity.company_code,
        branch_code=identity.branch_code,
        acting_user=JOB_USER_CODE,
        caller_code="job",
        correlation_id=correlation_id,
        origin=SERVICE_NAME,
        gateway=services.gateway,
    )
    try:
        output = await diagnostics.run(diagnostics.DiagnosticsInput(), context)
    except ModelCallError as error:
        print(f"{error.title}: {error.detail}", file=sys.stderr)
        print(f"failure_class_code: {error.failure_class}", file=sys.stderr)
        print(f"correlation_id: {correlation_id}", file=sys.stderr)
        return EXIT_FAILED
    finally:
        await services.close()
    print(f"model_name: {output.model_name}")
    print(f"duration_ms: {output.duration_ms}")
    print(f"input_token_count: {output.input_token_count}")
    print(f"output_token_count: {output.output_token_count}")
    print(f"model_cost_amount: {output.model_cost_amount} {output.model_cost_currency_code}")
    print(f"correlation_id: {correlation_id}")
    return EXIT_OK


async def _run_call_summary(services: Services) -> int:
    try:
        return await run_call_summary(services, sys.stdin.buffer)
    finally:
        await services.close()


def _golden_set(arguments: argparse.Namespace) -> int:
    services = build_services(arguments.settings)
    configured = services.settings.call_summary.golden_set_folder
    folder = arguments.folder or (Path(configured) if configured else None)
    try:
        if folder is None or not folder.is_dir() or not golden_set.golden_files(folder):
            print(
                "No golden set: set CallSummary:GoldenSetFolder or --folder to a folder of "
                "JSON files.",
                file=sys.stderr,
            )
            return EXIT_FAILED
        report = asyncio.run(golden_set.run_golden_set(services, folder))
    finally:
        asyncio.run(services.close())
        services.purger.wait(timeout_seconds=300)
    golden_set.print_report(report)
    if arguments.report is not None:
        golden_set.write_report(report, arguments.report)
    return EXIT_OK if report.summarised else EXIT_FAILED


def _purge(arguments: argparse.Namespace) -> int:
    services = build_services(arguments.settings)
    try:
        deleted = services.purger.run_now()
    except Exception as error:  # noqa: BLE001 - report any driver failure plainly, then exit 1
        print(f"Purge failed: {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_FAILED
    finally:
        asyncio.run(services.close())
    print(f"rows deleted: {deleted}")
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
